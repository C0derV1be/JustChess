import threading
import time
import uuid
import chess
from flask import session
from app.config import Config


class GameSession:
    def __init__(self):
        self.board = chess.Board()
        self.initial_fen: str = chess.STARTING_FEN
        self.player_color = "white"
        self.current_role = "aggressive"
        self.ollama_model = Config.OLLAMA_MODEL
        self.chat_history: list[dict] = []
        self.stockfish_level = 20
        self.player_name = "игрок"
        self.ai_name = "ии"
        self.last_eval = 0.0
        self.player_cheat_mode = False
        self.custom_history: list[chess.Move] = []
        self.custom_fens: list[str] = []

        # Контроль времени (в секундах; 0 = без таймера)
        self.time_control: str = "none"
        self.base_time: int = 0
        self.increment: int = 0
        self.white_time: float = 0.0
        self.black_time: float = 0.0

        self.updated_at: float = time.time()

    def touch(self):
        self.updated_at = time.time()

    def set_time_control(self, preset: str):
        presets = {
            "none": (0, 0),
            "1+0": (60, 0),
            "3+2": (180, 2),
            "5+0": (300, 0),
            "10+0": (600, 0),
        }
        base, inc = presets.get(preset, (0, 0))
        self.time_control = preset if preset in presets else "none"
        self.base_time = base
        self.increment = inc
        self.white_time = float(base)
        self.black_time = float(base)
        self.touch()

    def reset(self, fen: str = chess.STARTING_FEN):
        self.initial_fen = fen
        self.board = chess.Board(fen)
        self.chat_history.clear()
        self.last_eval = 0.0
        self.custom_history.clear()
        self.custom_fens.clear()
        self.white_time = float(self.base_time)
        self.black_time = float(self.base_time)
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
_SESSION_TTL = 12 * 3600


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
