import os
import shutil


def _find_default_stockfish() -> str:
    # 1. Проверяем, установлен ли stockfish в системе (PATH)
    system_sf = shutil.which("stockfish")
    if system_sf:
        return system_sf

    # 2. Иначе ищем в локальной папке bin/ с учетом ОС
    bin_name = "stockfish.exe" if os.name == "nt" else "stockfish"
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bin", bin_name))


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or os.urandom(24).hex()
    STOCKFISH_PATH = os.environ.get("STOCKFISH_PATH") or _find_default_stockfish()
    OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
    OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "gemma4:e4b")
    OLLAMA_TIMEOUT = float(os.environ.get("OLLAMA_TIMEOUT", "30.0"))

    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SECURE = os.environ.get("FLASK_ENV") == "production"

    DEBUG = False
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///chess_arena.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False


class DevelopmentConfig(Config):
    DEBUG = True
    # В режиме разработки фиксируем ключ, чтобы сессии не слетали при автоперезагрузке кода
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key-local-only")


class ProductionConfig(Config):
    DEBUG = False
