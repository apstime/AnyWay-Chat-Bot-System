from __future__ import annotations

import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ENGINE_DIR = HERE.parent.parent / "Chat Bot Engine"
if str(DEFAULT_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(DEFAULT_ENGINE_DIR))

from engine.app import Engine

__all__ = ["TestCore", "DEFAULT_ENGINE_DIR"]


class TestCore:
    def __init__(self, engine_dir=None):
        chosen = engine_dir or os.environ.get("AWBS_ENGINE_ROOT") or DEFAULT_ENGINE_DIR
        self.engine_dir = Path(chosen).resolve()
        self.engine = Engine(self.engine_dir)
        self._counter = 0

    def bots(self):
        return self.engine.registry.list_bots()

    def get_bot(self, bot_id):
        return self.engine.registry.get_bot(bot_id)

    def next_id(self, prefix: str = "test") -> str:
        self._counter += 1
        return f"{prefix}-{int(time.time() * 1000)}-{self._counter}"

    def send(self, bot_id: str, user: str, text: str = "", files=None, data=None, prefix: str = "ui") -> dict:
        request = {
            "id": self.next_id(prefix),
            "bot": bot_id or "",
            "user": user or "tester",
            "text": text or "",
            "files": list(files or []),
        }
        return self.engine.process(request)

    def reset(self, bot_id: str, user: str) -> bool:
        bot = self.get_bot(bot_id)
        if bot is None:
            return False
        return self.engine.reset_user(bot.id, user or "tester")

    @staticmethod
    def button_command(action: dict):
        kind = action.get("kind")
        if kind == "opensite":
            return None
        if kind in ("description", "описание", "desc", "confirm"):
            return action.get("id") or action.get("name")
        if kind == "goto":
            return action.get("scene") or action.get("name") or action.get("id")
        return action.get("scene") or action.get("id") or action.get("name")

    @staticmethod
    def describe_button(action: dict) -> str:
        label = action.get("name") or action.get("id") or "Кнопка"
        kind = action.get("kind") or ""
        extra = action.get("url") or action.get("scene") or ""
        if kind and extra:
            return f"{label} ({kind} -> {extra})"
        if kind:
            return f"{label} ({kind})"
        return str(label)
