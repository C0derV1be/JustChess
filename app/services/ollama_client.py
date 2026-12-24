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
    def __init__(self, host: str, model: str, timeout: float = 30.0):
        self._client = ollama.Client(host=host, timeout=timeout)
        self._model = model

    def chat(self, system: str, user: str, history: list[dict] | None = None, temperature: float = 0.7) -> str:
        messages = [{"role": "system", "content": system}]
        if history:
            messages.extend(trim_history(history))
        messages.append({"role": "user", "content": user})
        try:
            resp = self._client.chat(model=self._model, messages=messages, options={"temperature": temperature})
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
    ) -> Optional[str]:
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
                model=self._model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                format=ChessMoveSchema.model_json_schema(),
                options={"temperature": temperature},
            )
            return self._parse_move(resp.message.content)
        except Exception:
            logger.warning("Structured output в Ollama не сработал, пробуем обычный режим")
            try:
                resp = self._client.chat(
                    model=self._model,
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

        # Если модель ответила текстом, берем последний упомянутый ход (обычно это итоговый выбор)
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
