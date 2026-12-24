import atexit
import logging
from flask import Flask
from app.extensions import db


def create_app(config_object="app.config.ProductionConfig"):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    app = Flask(__name__)
    app.config.from_object(config_object)

    db.init_app(app)
    with app.app_context():
        from app.models import SavedGame  # noqa: F401
        db.create_all()

    from app.routes.game import bp, engine
    app.register_blueprint(bp)

    # Корректно завершаем процесс Stockfish при остановке сервера
    atexit.register(engine.close)

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:;"
        )
        return response

    return app
