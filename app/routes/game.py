import logging
import os
import random
import chess
from flask import Blueprint, jsonify, request, render_template, Response, current_app
from app.services.game_state import get_session, GameSession
from app.services.engine import StockfishService
from app.services.ollama_client import OllamaService
from app.services.prompts import get_prompts
from app.config import Config
from app.extensions import db
from app.models import SavedGame
from app.services.chess_utils import (
    get_san_history,
    get_captured_pieces,
    apply_cheat_move,
    generate_pgn,
    restore_session_from_pgn,
)

logger = logging.getLogger(__name__)

bp = Blueprint("game", __name__)
engine = StockfishService(Config.STOCKFISH_PATH)
ollama_svc = OllamaService(Config.OLLAMA_HOST, Config.OLLAMA_MODEL, Config.OLLAMA_TIMEOUT)


def _last_move_highlight(board: chess.Board) -> dict | None:
    if not board.move_stack:
        return None
    last = board.peek()
    return {
        "from": chess.square_name(last.from_square),
        "to": chess.square_name(last.to_square),
    }


def _history_to_plain_text(history_rows: list[dict]) -> str:
    lines = []
    for row in history_rows:
        w = row["white"]["text"]
        b = row["black"]["text"] if row["black"] else ""
        lines.append(f"{row['num']}. {w} {b}".strip())
    return "\n".join(lines)


def _check_missing_king_response(s: GameSession, classification: str, cpl: float):
    if s.board.king(chess.WHITE) and s.board.king(chess.BLACK):
        return None

    result = "1-0" if not s.board.king(chess.BLACK) else "0-1"
    msg = "Король съеден! Победа белых." if result == "1-0" else "Король съеден! Победа чёрных."
    review = _generate_review(s, msg)
    return jsonify({
        "status": "game_over",
        "game_over": True,
        "fen": s.board.fen(),
        "result": result,
        "history": get_san_history(s.custom_history, s.initial_fen),
        "highlight": _last_move_highlight(s.board),
        "captured": get_captured_pieces(s.custom_history, s.initial_fen),
        "review": review,
        "classification": classification,
        "cpl": round(cpl, 1),
        "eval": s.last_eval,
    })


@bp.route("/")
def index():
    s = get_session()

    pieces_dir = os.path.join(current_app.static_folder, "vendor", "pieces")
    themes = []
    if os.path.exists(pieces_dir):
        for entry in sorted(os.listdir(pieces_dir)):
            theme_path = os.path.join(pieces_dir, entry)
            if os.path.isdir(theme_path):
                ext = "svg" if os.path.exists(os.path.join(theme_path, "wK.svg")) else "png"
                themes.append({"name": entry, "ext": ext})

    if not themes:
        themes = [{"name": "wikipedia", "ext": "png"}]

    initial_state = {
        "fen": s.board.fen(),
        "player_color": s.player_color,
        "current_role": s.current_role,
        "stockfish_level": s.stockfish_level,
        "player_cheat_mode": s.player_cheat_mode,
        "eval": s.last_eval,
        "history": get_san_history(s.custom_history, s.initial_fen),
        "captured": get_captured_pieces(s.custom_history, s.initial_fen),
        "highlight": _last_move_highlight(s.board),
        "game_over": s.board.is_game_over() or not s.board.king(chess.WHITE) or not s.board.king(chess.BLACK),
    }

    return render_template(
        "index.html",
        player_name=s.player_name,
        ai_name=s.ai_name,
        themes=themes,
        initial_state=initial_state,
    )


@bp.get("/export_pgn")
def export_pgn():
    s = get_session()
    pgn_string = generate_pgn(
        s.board, s.custom_history, s.player_name, s.ai_name, s.player_color, s.initial_fen
    )
    return Response(
        pgn_string,
        mimetype="application/x-chess-pgn",
        headers={"Content-Disposition": "attachment; filename=game.pgn"},
    )


@bp.post("/legal_moves")
def legal_moves():
    s = get_session()
    data = request.get_json(silent=True) or {}
    square = data.get("square", "")
    if not isinstance(square, str) or len(square) != 2:
        return jsonify({"moves": []})
    moves = [m.uci() for m in s.board.legal_moves if chess.square_name(m.from_square) == square]
    return jsonify({"moves": moves})


@bp.post("/eval")
def get_eval():
    s = get_session()
    return jsonify({"eval": s.last_eval, "source": "memory"})


@bp.post("/set_names")
def set_names():
    s = get_session()
    data = request.get_json(silent=True) or {}
    new_player = str(data.get("player_name", "")).strip() or "Игрок"
    new_ai = str(data.get("ai_name", "")).strip() or "Gemma 4"
    if new_player != s.player_name or new_ai != s.ai_name:
        s.chat_history.clear()
    s.player_name = new_player
    s.ai_name = new_ai
    return jsonify({"status": "success", "player_name": s.player_name, "ai_name": s.ai_name})


@bp.post("/set_color")
def set_color():
    s = get_session()
    data = request.get_json(silent=True) or {}
    color = data.get("color", "white")
    if color not in ("white", "black"):
        return jsonify({"error": "Неверный цвет"}), 400
    s.player_color = color
    return jsonify({"status": "success", "color": color})


@bp.post("/toggle_player_cheat")
def toggle_player_cheat():
    s = get_session()
    data = request.get_json(silent=True) or {}
    s.player_cheat_mode = bool(data.get("enabled", False))
    return jsonify({"status": "success", "enabled": s.player_cheat_mode})


@bp.post("/set_role")
def set_role():
    s = get_session()
    data = request.get_json(silent=True) or {}
    role = data.get("role")
    if role not in get_prompts("", ""):
        return jsonify({"error": "Неверная роль"}), 400
    s.current_role = role
    return jsonify({"status": "success", "role": role})


@bp.post("/set_difficulty")
def set_difficulty():
    s = get_session()
    data = request.get_json(silent=True) or {}
    level = data.get("level", 20)
    if not isinstance(level, int) or not (1 <= level <= 20):
        return jsonify({"error": "Неверный уровень"}), 400
    s.stockfish_level = level
    return jsonify({"status": "success", "level": level})


@bp.post("/move")
def make_move():
    s = get_session()
    data = request.get_json(silent=True) or {}
    user_move = data.get("move")
    if not user_move or not isinstance(user_move, str):
        return jsonify({"error": "Пустой ход"}), 400

    is_cheat = False
    player_chess_color = chess.WHITE if s.player_color == "white" else chess.BLACK

    if s.player_cheat_mode:
        try:
            from_sq = chess.parse_square(user_move[:2])
            to_sq = chess.parse_square(user_move[2:4])
            fake = apply_cheat_move(s.board, from_sq, to_sq, player_chess_color)
            if not fake:
                return jsonify({"error": "Не удалось считерить. Выбери свою фигуру и свободную/вражескую клетку."}), 400

            s.custom_history.append(fake)
            s.custom_fens.append(s.board.fen())
            is_cheat = True
        except Exception:
            return jsonify({"error": "Ошибка формата хода"}), 400
    else:
        try:
            move = chess.Move.from_uci(user_move)
            if move not in s.board.legal_moves:
                return jsonify({"error": "Нелегальный ход", "fen": s.board.fen()}), 400
            s.board.push(move)
            s.custom_history.append(move)
            s.custom_fens.append(s.board.fen())
        except Exception:
            return jsonify({"error": "Неверный формат хода", "fen": s.board.fen()}), 400

    # Проверка: не съел ли игрок короля ИИ
    king_check = _check_missing_king_response(s, "Чит 😈" if is_cheat else "Мат", 0.0)
    if king_check:
        return king_check

    # Оценка точности хода игрока (Centipawn Loss)
    eval_before = s.last_eval
    eval_after_player = engine.analyse(s.board, time_limit=0.15)
    if eval_after_player is None:
        eval_after_player = eval_before

    cpl = 0.0
    if not is_cheat:
        if s.player_color == "white":
            cpl = max(0.0, (eval_before - eval_after_player) * 100)
        else:
            cpl = max(0.0, (eval_after_player - eval_before) * 100)

    classification = "Отлично"
    if is_cheat:
        classification = "Чит 😈"
    elif cpl > 300:
        classification = "Зевок 😱"
    elif cpl > 100:
        classification = "Ошибка 😬"
    elif cpl > 50:
        classification = "Неточность 🤔"
    elif cpl == 0:
        classification = "Лучший ход ⭐"

    if s.board.is_game_over():
        return _game_over_response(s, classification=classification, cpl=cpl)

    # Ход ИИ
    ai_move, ai_cheated = _make_ai_move(s)
    if ai_move:
        if not ai_cheated:
            s.board.push(ai_move)
        s.custom_history.append(ai_move)
        s.custom_fens.append(s.board.fen())

        # Проверка: не съел ли ИИ короля игрока своим читом
        king_check = _check_missing_king_response(s, classification, cpl)
        if king_check:
            return king_check

        new_eval = engine.analyse(s.board, time_limit=0.1)
        s.last_eval = new_eval if new_eval is not None else eval_after_player
    else:
        s.last_eval = eval_after_player

    if s.board.is_game_over():
        return _game_over_response(s, classification=classification, cpl=cpl)

    return jsonify({
        "status": "success",
        "fen": s.board.fen(),
        "game_over": False,
        "history": get_san_history(s.custom_history, s.initial_fen),
        "highlight": _last_move_highlight(s.board),
        "captured": get_captured_pieces(s.custom_history, s.initial_fen),
        "classification": classification,
        "cpl": round(cpl, 1),
        "eval": s.last_eval,
    })


def _make_ai_move(s: GameSession) -> tuple[chess.Move | None, bool]:
    if not s.board.king(chess.WHITE) or not s.board.king(chess.BLACK):
        return None, False

    if s.current_role == "ayanokoji":
        move = engine.best_move(s.board, level=s.stockfish_level)
        if move:
            return move, False

    legal_list = [m.uci() for m in s.board.legal_moves]
    ai_color_ru = "чёрными" if s.player_color == "white" else "белыми"
    ai_chess_color = chess.BLACK if s.player_color == "white" else chess.WHITE

    # Читерская ветка
    if s.current_role == "cheater" and random.random() < 0.7:
        raw = ollama_svc.get_move(
            s.board.fen(), legal_list, ai_color_ru,
            temperature=1.0, cheat_mode=True
        )
        if raw and len(raw) >= 4:
            try:
                from_sq = chess.parse_square(raw[:2])
                to_sq = chess.parse_square(raw[2:4])
                fake = apply_cheat_move(s.board, from_sq, to_sq, ai_chess_color)
                if fake:
                    return fake, True
            except Exception:
                pass

    if not legal_list:
        return None, False

    # Легальный ход через LLM
    for _ in range(3):
        raw = ollama_svc.get_move(s.board.fen(), legal_list, ai_color_ru)
        if raw:
            try:
                m = chess.Move.from_uci(raw)
                if m in s.board.legal_moves:
                    return m, False
            except Exception:
                continue

    return next(iter(s.board.legal_moves), None), False


def _game_over_response(s: GameSession, classification: str = "Мат", cpl: float = 0.0):
    result = s.board.result()
    res_map = {"1-0": "Победа белых", "0-1": "Победа чёрных", "1/2-1/2": "Ничья"}
    readable = res_map.get(result, result)
    review = _generate_review(s, readable)
    return jsonify({
        "status": "game_over",
        "game_over": True,
        "fen": s.board.fen(),
        "result": result,
        "history": get_san_history(s.custom_history, s.initial_fen),
        "highlight": _last_move_highlight(s.board),
        "captured": get_captured_pieces(s.custom_history, s.initial_fen),
        "review": review,
        "classification": classification,
        "cpl": round(cpl, 1),
        "eval": s.last_eval,
    })


def _generate_review(s: GameSession, result_text: str) -> str:
    history_rows = get_san_history(s.custom_history, s.initial_fen)
    history_san = _history_to_plain_text(history_rows)
    prompts = get_prompts(s.ai_name, s.player_name)
    system = (
        f"{prompts.get(s.current_role, prompts['aggressive'])}\n"
        f"Партия завершилась. Твой соперник {s.player_name} играл {'белыми' if s.player_color == 'white' else 'чёрными'} и результат партии: {result_text}. "
        "Напиши развернутый обзор партии в своем стиле. 1–2 абзаца."
    )
    return ollama_svc.chat(system, f"История ходов:\n{history_san}\nТвой вердикт:")


@bp.post("/undo")
def undo():
    s = get_session()
    if len(s.custom_history) < 2:
        return jsonify({"error": "Нечего отменять"}), 400

    s.pop_last_move()
    s.pop_last_move()

    new_eval = engine.analyse(s.board, time_limit=0.1)
    if new_eval is not None:
        s.last_eval = new_eval

    return jsonify({
        "status": "success",
        "fen": s.board.fen(),
        "history": get_san_history(s.custom_history, s.initial_fen),
        "captured": get_captured_pieces(s.custom_history, s.initial_fen),
        "eval": s.last_eval,
        "highlight": _last_move_highlight(s.board),
    })


@bp.post("/hint")
def hint():
    s = get_session()
    player_chess_color = chess.WHITE if s.player_color == "white" else chess.BLACK
    if s.board.turn != player_chess_color:
        return jsonify({"error": "Сейчас ход ИИ, подожди немного!"}), 400

    best = engine.best_move(s.board, level=20, time_limit=0.2)
    if not best:
        return jsonify({"error": "Не удалось получить подсказку (возможно, позиция нестандартная из-за читов)"}), 400
    return jsonify({
        "status": "success",
        "hint": {"from": chess.square_name(best.from_square), "to": chess.square_name(best.to_square)},
        "san": s.board.san(best),
    })


@bp.post("/chat")
def chat():
    s = get_session()
    data = request.get_json(silent=True) or {}
    msg = str(data.get("message", "")).strip()
    if not msg:
        return jsonify({"error": "Пустое сообщение"}), 400

    prompts = get_prompts(s.ai_name, s.player_name)
    system = prompts.get(s.current_role, prompts["aggressive"])
    context = (
        f"Ты играешь {'чёрными' if s.player_color == 'white' else 'белыми'}. "
        f"Соперник {s.player_name} играет {'белыми' if s.player_color == 'white' else 'чёрными'}. "
        f"FEN: {s.board.fen()}"
    )
    reply = ollama_svc.chat(system, f"({context}) {s.player_name}: {msg}", history=s.chat_history)
    s.chat_history.append({"role": "user", "content": msg})
    s.chat_history.append({"role": "assistant", "content": reply})
    return jsonify({"response": reply})


@bp.post("/reset")
def reset():
    s = get_session()
    s.reset()

    if s.player_color == "black":
        ai_move, ai_cheated = _make_ai_move(s)
        if ai_move:
            if not ai_cheated:
                s.board.push(ai_move)
            s.custom_history.append(ai_move)
            s.custom_fens.append(s.board.fen())
            new_eval = engine.analyse(s.board, time_limit=0.1)
            if new_eval is not None:
                s.last_eval = new_eval

    return jsonify({
        "status": "success",
        "fen": s.board.fen(),
        "eval": s.last_eval,
        "highlight": _last_move_highlight(s.board),
        "history": get_san_history(s.custom_history, s.initial_fen),
    })


@bp.post("/save_game")
def save_game():
    s = get_session()
    if not s.custom_history:
        return jsonify({"error": "Нечего сохранять"}), 400

    pgn_string = generate_pgn(
        s.board, s.custom_history, s.player_name, s.ai_name, s.player_color, s.initial_fen
    )
    result = s.board.result() if s.board.is_game_over() else "*"
    if not s.board.king(chess.WHITE):
        result = "0-1"
    elif not s.board.king(chess.BLACK):
        result = "1-0"

    saved = SavedGame(
        player_name=s.player_name,
        ai_name=s.ai_name,
        pgn=pgn_string,
        result=result,
    )
    db.session.add(saved)
    db.session.commit()
    return jsonify({"status": "success", "id": saved.id})


@bp.get("/load_games")
def load_games():
    games = SavedGame.query.order_by(SavedGame.created_at.desc()).all()
    return jsonify([g.to_dict() for g in games])


@bp.post("/load_game/<int:game_id>")
def load_game(game_id):
    saved = SavedGame.query.get_or_404(game_id)
    s = get_session()

    try:
        restore_session_from_pgn(s, saved.pgn)
    except Exception as e:
        logger.exception("Ошибка загрузки партии %s", game_id)
        return jsonify({"error": f"Не удалось загрузить партию: {e}"}), 400

    s.player_name = saved.player_name
    s.ai_name = saved.ai_name

    # Определяем цвет игрока из тега [White "..."] в PGN
    if f'[White "{saved.ai_name}"]' in saved.pgn and f'[White "{saved.player_name}"]' not in saved.pgn:
        s.player_color = "black"
    else:
        s.player_color = "white"

    new_eval = engine.analyse(s.board, time_limit=0.1)
    s.last_eval = new_eval if new_eval is not None else 0.0

    return jsonify({
        "status": "success",
        "fen": s.board.fen(),
        "eval": s.last_eval,
        "player_color": s.player_color,
        "highlight": _last_move_highlight(s.board),
        "history": get_san_history(s.custom_history, s.initial_fen),
        "captured": get_captured_pieces(s.custom_history, s.initial_fen),
        "player_name": saved.player_name,
        "ai_name": saved.ai_name,
    })


@bp.post("/analyze_position")
def analyze_position():
    s = get_session()
    data = request.get_json(silent=True) or {}
    custom_fen = data.get("fen")
    target_board = s.board

    if custom_fen:
        try:
            target_board = chess.Board(custom_fen)
        except Exception:
            return jsonify({"error": "Некорректная позиция (проверь наличие обоих королей)"}), 400

    if not target_board.is_valid():
        return jsonify({
            "error": "Позиция невозможна по правилам шахмат (нет короля, шах неактивному королю или пешка на 1/8 линии)"
        }), 400

    lines = engine.top_moves(target_board, num_lines=3, time_limit=0.3)
    if not lines:
        return jsonify({"error": "Stockfish не смог рассчитать варианты"}), 400

    return jsonify({"status": "success", "lines": lines})


@bp.post("/set_custom_position")
def set_custom_position():
    s = get_session()
    data = request.get_json(silent=True) or {}
    fen = data.get("fen")
    if not fen or not isinstance(fen, str):
        return jsonify({"error": "Пустой FEN"}), 400

    try:
        new_board = chess.Board(fen)
        if not new_board.is_valid():
            return jsonify({
                "error": "Невозможная позиция! Убедись, что у обеих сторон есть по одному королю и нет пешек на 1/8 горизонталях."
            }), 400
    except Exception:
        return jsonify({"error": "Неверный формат позиции"}), 400

    s.reset(fen=new_board.fen())
    new_eval = engine.analyse(s.board, time_limit=0.1)
    if new_eval is not None:
        s.last_eval = new_eval

    # Если игрок играет за белых, а в кастомной позиции очередь хода чёрных (или наоборот) — ИИ делает первый ход
    player_chess_color = chess.WHITE if s.player_color == "white" else chess.BLACK
    if s.board.turn != player_chess_color and not s.board.is_game_over():
        ai_move, ai_cheated = _make_ai_move(s)
        if ai_move:
            if not ai_cheated:
                s.board.push(ai_move)
            s.custom_history.append(ai_move)
            s.custom_fens.append(s.board.fen())
            after_eval = engine.analyse(s.board, time_limit=0.1)
            if after_eval is not None:
                s.last_eval = after_eval

    return jsonify({
        "status": "success",
        "fen": s.board.fen(),
        "eval": s.last_eval,
        "highlight": _last_move_highlight(s.board),
        "history": get_san_history(s.custom_history, s.initial_fen),
    })
