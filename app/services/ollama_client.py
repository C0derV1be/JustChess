import json
import logging
import re
from typing import Optional
from pydantic import BaseModel, Field
import ollama
from json_repair import repair_json

logger = logging.getLogger(__name__)


class ChessMoveSchema(BaseModel):
    move: str = Field(description="UCI-ход, например e2e4")


class OllamaService:
    def __init__(self, host: str, default_model: str, timeout: float = 30.0):
        self._client = ollama.Client(host=host, timeout=timeout)
        self.default_model = default_model

    def list_models(self) -> list[str]:
        """Возвращает список установленных в Ollama моделей."""
        try:
            resp = self._client.list()
            models = []
            for item in getattr(resp, "models", []) or resp.get("models", []):
                name = getattr(item, "model", None) or item.get("model") or item.get("name")
                if name:
                    models.append(name)
            if self.default_model and self.default_model not in models:
                models.insert(0, self.default_model)
            return models or [self.default_model]
        except Exception:
            logger.warning("Не удалось получить список моделей Ollama, используем модель по умолчанию")
            return [self.default_model]

    def chat(
        self,
        system: str,
        user: str,
        history: list[dict] | None = None,
        temperature: float = 0.7,
        model: str | None = None,
    ) -> str:
        target_model = model or self.default_model
        messages = [{"role": "system", "content": system}]
        if history:
            messages.extend(trim_history(history))
        messages.append({"role": "user", "content": user})
        try:
            resp = self._client.chat(model=target_model, messages=messages, options={"temperature": temperature})
            return resp.message.content.strip()
        except Exception as e:
            logger.exception("Ошибка при запросе к чату Ollama")
            return f"Не удалось получить ответ от нейросети ({e}). Проверьте, запущена ли Ollama."

    def get_move(
        self,
        fen: str,
        legal_moves: list[str],
        ai_color: str,
        temperature: float = 0.1,
        cheat_mode: bool = False,
        model: str | None = None,
    ) -> Optional[str]:
        target_model = model or self.default_model
        if cheat_mode:
            system = (
                f"Ты — шахматный читер. Играешь {ai_color} фигурами. "
                "Напиши НЕЛЕГАЛЬНЫЙ ход — такой, которого НЕТ в списке легальных. "
                "Выбери СВОЮ фигуру и перемести её туда, куда она ходить не должна. "
                'Верни JSON: {"move": "нелегальный_ход"}. Ничего кроме JSON.'
            )
            user = f"FEN: {fen}\nПридумай нелегальный ход:"
        else:
            system = (
                f"Ты — шахматный движок. Играешь {ai_color} фигурами. "
                f"Выбери ровно один ход из списка легальных: [{', '.join(legal_moves)}]. "
                'Верни JSON: {"move": "ход"}. Ничего кроме JSON.'
            )
            user = f"FEN: {fen}\nТвой ход:"

        try:
            resp = self._client.chat(
                model=target_model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                format=ChessMoveSchema.model_json_schema(),
                options={"temperature": temperature},
            )
            return self._parse_move(resp.message.content)
        except Exception:
            logger.warning("Structured output в Ollama не сработал, пробуем обычный режим")
            try:
                resp = self._client.chat(
                    model=target_model,
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                    options={"temperature": temperature},
                )
                return self._parse_move(resp.message.content)
            except Exception:
                logger.exception("Не удалось получить ход от Ollama")
                return None

    def _parse_move(self, raw: str) -> Optional[str]:
        try:
            data = json.loads(repair_json(raw))
            if isinstance(data, dict):
                move = str(data.get("move", "")).strip().lower()
                if move:
                    return move
        except Exception:
            pass

        matches = re.findall(r"\b[a-h][1-8][a-h][1-8][qrbn]?\b", raw.lower())
        return matches[-1] if matches else None


def trim_history(history: list[dict], max_tokens: int = 8192) -> list[dict]:
    total = 0
    trimmed = []
    for msg in reversed(history):
        tokens = len(msg.get("content", "")) // 4
        if total + tokens > max_tokens:
            break
        trimmed.append(msg)
        total += tokens
    return list(reversed(trimmed))
