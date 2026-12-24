import re
import chess


def _apply_move_any(board: chess.Board, move: chess.Move) -> tuple[str, bool, chess.Piece | None]:
    """
    Применяет как легальный, так и читерский ход на доску.
    Возвращает: (нотация_хода, это_чит, съеденная_фигура).
    """
    if move in board.legal_moves:
        captured_piece = None
        if board.is_capture(move):
            captured_piece = board.piece_at(move.to_square)
            if captured_piece is None:  # Взятие на проходе
                ep_sq = move.to_square - 8 if board.turn == chess.WHITE else move.to_square + 8
                captured_piece = board.piece_at(ep_sq)

        san = board.san(move)
        board.push(move)
        return san, False, captured_piece

    # Нелегальный (читерский) ход
    captured_piece = board.piece_at(move.to_square)
    board.push(move)
    board.ep_square = None
    return f"{move.uci()}(чит)", True, captured_piece


def get_san_history(history: list[chess.Move], initial_fen: str = chess.STARTING_FEN) -> list[dict]:
    """Возвращает структурированную историю ходов для безопасного рендеринга на клиенте."""
    temp_board = chess.Board(initial_fen)
    entries = []

    for move in history:
        notation, is_cheat, _ = _apply_move_any(temp_board, move)
        entries.append({"text": notation, "is_cheat": is_cheat})

    rows = []
    start_num = temp_board.fullmove_number if not history else chess.Board(initial_fen).fullmove_number
    starts_black = chess.Board(initial_fen).turn == chess.BLACK

    idx = 0
    move_num = start_num
    if starts_black and entries:
        rows.append({"num": move_num, "white": {"text": "...", "is_cheat": False}, "black": entries[0]})
        idx = 1
        move_num += 1

    while idx < len(entries):
        w_move = entries[idx]
        b_move = entries[idx + 1] if (idx + 1) < len(entries) else None
        rows.append({"num": move_num, "white": w_move, "black": b_move})
        idx += 2
        move_num += 1

    return rows


def get_captured_pieces(history: list[chess.Move], initial_fen: str = chess.STARTING_FEN) -> dict[str, list[str]]:
    """Подсчитывает съеденные фигуры с учетом стартовой позиции и читерских ходов."""
    w_captured: list[str] = []
    b_captured: list[str] = []

    temp_board = chess.Board(initial_fen)
    for move in history:
        mover_turn = temp_board.turn
        _, _, captured_piece = _apply_move_any(temp_board, move)
        if captured_piece:
            if mover_turn == chess.WHITE:
                b_captured.append(captured_piece.symbol())
            else:
                w_captured.append(captured_piece.symbol())

    return {"w_captured": w_captured, "b_captured": b_captured}


def apply_cheat_move(board: chess.Board, from_sq: int, to_sq: int, mover_color: chess.Color) -> chess.Move | None:
    if from_sq == to_sq:
        return None

    piece = board.piece_at(from_sq)
    if piece is None or piece.color != mover_color:
        return None

    # Не даём читеру "съесть" свою собственную фигуру
    target = board.piece_at(to_sq)
    if target is not None and target.color == mover_color:
        return None

    is_promotion = piece.piece_type == chess.PAWN and chess.square_rank(to_sq) in (0, 7)
    fake = chess.Move(from_sq, to_sq, promotion=chess.QUEEN if is_promotion else None)

    try:
        board.push(fake)
        board.ep_square = None
        return fake
    except Exception:
        return None


def generate_pgn(
    board: chess.Board,
    history: list[chess.Move],
    player_name: str,
    ai_name: str,
    player_color: str,
    initial_fen: str = chess.STARTING_FEN,
) -> str:
    temp_board = chess.Board(initial_fen)
    pgn_tokens = []

    move_num = temp_board.fullmove_number
    if temp_board.turn == chess.BLACK and history:
        pgn_tokens.append(f"{move_num}...")

    for move in history:
        is_white_turn = temp_board.turn == chess.WHITE
        current_num = temp_board.fullmove_number
        notation, _, _ = _apply_move_any(temp_board, move)

        if is_white_turn:
            pgn_tokens.append(f"{current_num}. {notation}")
        else:
            pgn_tokens.append(notation)

    result = board.result() if board.is_game_over() else "*"
    if not board.king(chess.WHITE):
        result = "0-1"
    elif not board.king(chess.BLACK):
        result = "1-0"

    headers = [
        f'[White "{player_name if player_color == "white" else ai_name}"]',
        f'[Black "{ai_name if player_color == "white" else player_name}"]',
        f'[Result "{result}"]',
    ]
    if initial_fen != chess.STARTING_FEN:
        headers.append('[SetUp "1"]')
        headers.append(f'[FEN "{initial_fen}"]')

    body = " ".join(pgn_tokens + [result]).strip()
    return "\n".join(headers) + "\n\n" + body


def restore_session_from_pgn(s, pgn_text: str):
    """Восстанавливает доску и историю сессии из PGN (включая кастомный FEN и читерские ходы)."""
    start_fen = chess.STARTING_FEN
    body_lines = []

    for raw_line in pgn_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("["):
            fen_match = re.match(r'^\[FEN\s+"([^"]+)"\]$', line)
            if fen_match:
                start_fen = fen_match.group(1)
        else:
            body_lines.append(line)

    s.reset(fen=start_fen)
    moves_body = " ".join(body_lines)

    for token in moves_body.split():
        if re.match(r"^\d+\.+$", token) or token in ("1-0", "0-1", "1/2-1/2", "*"):
            continue

        if token.endswith("(чит)"):
            uci_str = token.replace("(чит)", "")
            move = chess.Move.from_uci(uci_str)
            s.board.push(move)
            s.board.ep_square = None
        else:
            move = s.board.parse_san(token)
            s.board.push(move)

        s.custom_history.append(move)
        s.custom_fens.append(s.board.fen())
