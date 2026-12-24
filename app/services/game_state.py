import threading
import time
import uuid
import chess
from flask import session


class GameSession:
    def __init__(self):
        self.board = chess.Board()
        self.initial_fen: str = chess.STARTING_FEN
        self.player_color = "white"
        self.current_role = "aggressive"
        self.chat_history: list[dict] = []
        self.stockfish_level = 20
        self.player_name = "Игрок"
        self.ai_name = "ии"
        self.last_eval = 0.0
        self.player_cheat_mode = False
        self.custom_history: list[chess.Move] = []
        self.custom_fens: list[str] = []
        self.updated_at: float = time.time()

    def touch(self):
        self.updated_at = time.time()

    def reset(self, fen: str = chess.STARTING_FEN):
        self.initial_fen = fen
        self.board = chess.Board(fen)
        self.chat_history.clear()
        self.last_eval = 0.0
        self.custom_history.clear()
        self.custom_fens.clear()
        self.touch()

    def pop_last_move(self):
        if self.board.move_stack:
            self.board.pop()
        if self.custom_history:
            self.custom_history.pop()
        if self.custom_fens:
            self.custom_fens.pop()
        self.touch()


_sessions: dict[str, GameSession] = {}
_sessions_lock = threading.Lock()
_SESSION_TTL = 12 * 3600  # Удаляем заброшенные сессии через 12 часов


def _cleanup_expired_sessions():
    now = time.time()
    expired = [sid for sid, gs in _sessions.items() if now - gs.updated_at > _SESSION_TTL]
    for sid in expired:
        del _sessions[sid]


def get_session() -> GameSession:
    sid = session.get("sid")
    if not sid:
        sid = uuid.uuid4().hex
        session["sid"] = sid

    with _sessions_lock:
        if len(_sessions) > 100:
            _cleanup_expired_sessions()

        gs = _sessions.get(sid)
        if gs is None:
            gs = GameSession()
            _sessions[sid] = gs
        else:
            gs.touch()
        return gs
