from __future__ import annotations

import time
from pathlib import Path

from .interpreter import Runtime
from .registry import Registry
from .session import normalize_state
from .users import UserStore

__all__ = ["Engine"]


class Engine:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root).resolve() if root else Path(__file__).resolve().parent.parent
        self.registry = Registry(self.root / "bots")
        self.users = UserStore(self.root)

    def reset_user(self, bot_id, user) -> bool:
        bot = self.registry.get_bot(bot_id)
        if bot is None:
            return False
        if user is None or str(user).strip() == "":
            user = "default"
        self.users.reset_user(bot.id, user)
        return True

    def process(self, request: dict) -> dict:
        req_id = request.get("id")
        user = request.get("user") if request.get("user") is not None else request.get("user_id")
        if user is None or str(user).strip() == "":
            user = "default"
        response: dict = {"id": req_id, "user": user, "actions": []}

        bot_id = request.get("bot") or request.get("bot_id")
        bot = self.registry.get_bot(bot_id)
        if bot is None:
            if self.registry.last_error:
                response["error"] = self.registry.last_error
            else:
                response["error"] = f"бот {bot_id!r} не найден"
            return response

        self.users.ensure_bot(bot.id)
        space = self.users.space(bot.id, user).ensure()

        files = request.get("files")
        if isinstance(files, list) and files:
            saved_files = []
            for item in files:
                try:
                    src = Path(str(item))
                    if src.is_file():
                        saved_files.append(str(space.add_asset(src)))
                except OSError:
                    pass
            if saved_files:
                request = dict(request)
                request["saved_files"] = saved_files

        stored = space.state()

        data = request.get("data")
        incoming_state = request.get("state")
        if incoming_state is None and isinstance(data, dict):
            incoming_state = data.get("state")
        state = normalize_state(incoming_state) if incoming_state is not None else stored
        if incoming_state is not None:
            for key in ("vars", "data", "frames", "pending"):
                if key not in (incoming_state if isinstance(incoming_state, dict) else {}):
                    state[key] = stored[key]

        runtime = Runtime(self, bot, state, request, user_space=space)
        ok, error = runtime.run()

        if error:
            state["frames"] = []
            state["pending"] = None

        saved = space.save_state(state, count_message=True)
        actions = runtime.actions
        creator = bot.creator
        notify = []
        for record in runtime.notify:
            record = dict(record)
            record["creator"] = creator
            record.setdefault("bot", bot.id)
            record.setdefault("time", int(time.time()))
            if record.get("type") == "sparks":
                space.add_notification(record)
            notify.append(record)
        response["actions"] = actions
        response["state"] = runtime_state(state)
        if notify:
            response["notify"] = notify
        if error:
            response["error"] = error
        return response


def runtime_state(state: dict) -> dict:
    return {
        "vars": state.get("vars", {}),
        "data": state.get("data", {}),
        "frames": state.get("frames", []),
        "pending": state.get("pending"),
    }
