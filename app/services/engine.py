import logging
import os
import threading
import chess
import chess.engine

logger = logging.getLogger(__name__)


class StockfishService:
    def __init__(self, path: str):
        self._path = path
        self._lock = threading.Lock()
        self._engine: chess.engine.SimpleEngine | None = None

    def _get_engine(self) -> chess.engine.SimpleEngine | None:
        """Возвращает активный процесс Stockfish или запускает новый."""
        if self._engine is not None:
            # Проверяем, жив ли процесс
            if self._engine.transport is not None and self._engine.transport.get_returncode() is None:
                return self._engine
            self._close_unsafe()

        if not os.path.exists(self._path):
            logger.error("Бинарник Stockfish не найден по пути: %s", self._path)
            return None

        try:
            self._engine = chess.engine.SimpleEngine.popen_uci(self._path)
            logger.info("Stockfish успешно запущен: %s", self._path)
            return self._engine
        except Exception:
            logger.exception("Не удалось запустить Stockfish по пути: %s", self._path)
            self._engine = None
            return None

    def _close_unsafe(self):
        if self._engine is not None:
            try:
                self._engine.quit()
            except Exception:
                pass
            finally:
                self._engine = None

    def close(self):
        with self._lock:
            self._close_unsafe()

    def _is_engine_safe(self, board: chess.Board) -> bool:
        return board.is_valid()

    def best_move(self, board: chess.Board, level: int = 20, time_limit: float = 0.1) -> chess.Move | None:
        if not self._is_engine_safe(board):
            return None

        with self._lock:
            eng = self._get_engine()
            if not eng:
                return None
            try:
                eng.configure({"Skill Level": level})
                result = eng.play(board, chess.engine.Limit(time=time_limit))
                return result.move
            except Exception:
                logger.exception("Ошибка Stockfish в best_move")
                self._close_unsafe()
                return None

    def analyse(self, board: chess.Board, time_limit: float = 0.1) -> float | None:
        if not self._is_engine_safe(board):
            return None

        with self._lock:
            eng = self._get_engine()
            if not eng:
                return None
            try:
                # Возвращаем максимальный уровень для объективной оценки позиции
                eng.configure({"Skill Level": 20})
                info = eng.analyse(board, chess.engine.Limit(time=time_limit))
                score = info["score"].white()
                if score.is_mate():
                    return 100.0 if score.mate() > 0 else -100.0
                return score.score() / 100.0
            except Exception:
                logger.exception("Ошибка Stockfish в analyse")
                self._close_unsafe()
                return None

    def top_moves(self, board: chess.Board, level: int = 20, num_lines: int = 3, time_limit: float = 0.3) -> list[dict]:
        if not self._is_engine_safe(board):
            return []

        with self._lock:
            eng = self._get_engine()
            if not eng:
                return []
            try:
                eng.configure({"Skill Level": level})
                infos = eng.analyse(board, chess.engine.Limit(time=time_limit), multipv=num_lines)
                results = []

                for info in infos:
                    pv = info.get("pv")
                    if not pv:
                        continue
                    first_move = pv[0]
                    score = info["score"].white()
                    if score.is_mate():
                        eval_str = f"Мат в {abs(score.mate())}" if score.mate() > 0 else f"-Мат в {abs(score.mate())}"
                    else:
                        val = score.score() / 100.0
                        eval_str = f"{val:+.2f}"

                    line_san = []
                    b_copy = board.copy()
                    for m in pv[:4]:
                        line_san.append(b_copy.san(m))
                        b_copy.push(m)

                    results.append({
                        "from": chess.square_name(first_move.from_square),
                        "to": chess.square_name(first_move.to_square),
                        "san": board.san(first_move),
                        "eval": eval_str,
                        "line": " ".join(line_san),
                    })
                return results
            except Exception:
                logger.exception("Ошибка Stockfish в top_moves")
                self._close_unsafe()
                return []
