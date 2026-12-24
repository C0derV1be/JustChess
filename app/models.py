from datetime import datetime, timezone
from app.extensions import db


class SavedGame(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    player_name = db.Column(db.String(100), default="Игрок")
    ai_name = db.Column(db.String(100), default="Gemma 4")
    pgn = db.Column(db.Text, nullable=False)
    result = db.Column(db.String(20), default="*")
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            "id": self.id,
            "player_name": self.player_name,
            "ai_name": self.ai_name,
            "result": self.result,
            "date": self.created_at.strftime("%d.%m.%Y %H:%M"),
        }
