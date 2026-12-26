from __future__ import annotations

import json
import re
import time
from pathlib import Path

__all__ = ["UserStore", "UserSpace", "sanitize_name"]

_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED = {
    "con", "prn", "aux", "nul",
    "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9",
    "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
}


def sanitize_name(value, fallback: str = "default") -> str:
    text = str(value if value is not None else "").strip()
    text = _BAD_CHARS.sub("_", text)
    text = text.strip(" .")
    if not text or text in (".", ".."):
        text = fallback
    if text.split(".")[0].casefold() in _RESERVED:
        text = "_" + text
    return text


class UserSpace:
    def __init__(self, store: "UserStore", bot_id: str, user_id):
        self.store = store
        self.bot_id = bot_id
        self.user_id = user_id
        self.dir = store.user_dir(bot_id, user_id)
        self.assets_dir = self.dir / "assets"
        self.data_path = self.dir / "data.json"
        self.times_path = self.dir / "times.json"
        self.donations_path = self.dir / "donations.json"

    def ensure(self) -> "UserSpace":
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        now = int(time.time())
        if not self.data_path.is_file():
            data = {"user": self.user_id, "bot": self.bot_id, "messages": 0, "vars": {}, "data": {}, "created_at": now, "updated_at": now}
            self._write(data)
        if not self.times_path.is_file():
            times = {"user": self.user_id, "bot": self.bot_id, "frames": [], "pending": None, "updated_at": now}
            self._write_times(times)
        else:
            raw = self._read()
            if "frames" in raw or "pending" in raw:
                times = self._read_times()
                if "frames" in raw and not times.get("frames"):
                    times["frames"] = raw.get("frames") if isinstance(raw.get("frames"), list) else []
                if "pending" in raw and times.get("pending") is None:
                    times["pending"] = raw.get("pending") if isinstance(raw.get("pending"), dict) else None
                times["updated_at"] = now
                self._write_times(times)
                raw.pop("frames", None)
                raw.pop("pending", None)
                self._write(raw)
        if not self.donations_path.is_file():
            self._write_donations({"user": self.user_id, "bot": self.bot_id, "donations": [], "notifications": []})
        return self

    def _read(self) -> dict:
        try:
            data = json.loads(self.data_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, data: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.data_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.data_path)

    def _read_times(self) -> dict:
        try:
            data = json.loads(self.times_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_times(self, data: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.times_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.times_path)

    def read(self) -> dict:
        return self._read()

    def write(self, data: dict) -> None:
        self._write(data)

    def read_times(self) -> dict:
        return self._read_times()

    def write_times(self, data: dict) -> None:
        self._write_times(data)

    def _read_donations(self) -> dict:
        try:
            data = json.loads(self.donations_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        if not isinstance(data.get("donations"), list):
            data["donations"] = []
        if not isinstance(data.get("notifications"), list):
            data["notifications"] = []
        data["user"] = self.user_id
        data["bot"] = self.bot_id
        return data

    def _write_donations(self, data: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.donations_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.donations_path)

    def donations(self) -> list:
        return list(self._read_donations().get("donations") or [])

    def add_donation(self, record: dict) -> list:
        data = self._read_donations()
        data["donations"].append(record)
        self._write_donations(data)
        return list(data["donations"])

    def notifications(self) -> list:
        return list(self._read_donations().get("notifications") or [])

    def add_notification(self, record: dict) -> list:
        data = self._read_donations()
        items = data.get("notifications")
        if not isinstance(items, list):
            items = []
        items.append(record)
        data["notifications"] = items
        self._write_donations(data)
        return list(items)

    def times(self) -> dict:
        raw = self._read_times()
        return {
            "frames": raw.get("frames") if isinstance(raw.get("frames"), list) else [],
            "pending": raw.get("pending") if isinstance(raw.get("pending"), dict) else None,
        }

    def state(self) -> dict:
        raw = self._read()
        times = self._read_times()
        frames = times.get("frames") if isinstance(times.get("frames"), list) else (raw.get("frames") if isinstance(raw.get("frames"), list) else [])
        pending = times.get("pending") if isinstance(times.get("pending"), dict) else (raw.get("pending") if isinstance(raw.get("pending"), dict) else None)
        return {
            "vars": raw.get("vars") if isinstance(raw.get("vars"), dict) else {},
            "data": raw.get("data") if isinstance(raw.get("data"), dict) else {},
            "frames": frames,
            "pending": pending,
        }

    def save_state(self, state: dict, count_message: bool = False) -> dict:
        raw = self._read()
        if not raw:
            raw = {"user": self.user_id, "bot": self.bot_id, "messages": 0}
        raw["user"] = self.user_id
        raw["bot"] = self.bot_id
        messages = raw.get("messages")
        messages = int(messages) if isinstance(messages, (int, float)) else 0
        if count_message:
            messages += 1
        now = int(time.time())
        raw["messages"] = messages
        raw["vars"] = state.get("vars", {})
        raw["data"] = state.get("data", {})
        raw.pop("frames", None)
        raw.pop("pending", None)
        raw["updated_at"] = now
        raw.setdefault("created_at", now)
        self._write(raw)

        times = self._read_times()
        if not times:
            times = {"user": self.user_id, "bot": self.bot_id}
        times["user"] = self.user_id
        times["bot"] = self.bot_id
        times["frames"] = state.get("frames", [])
        times["pending"] = state.get("pending")
        times["updated_at"] = now
        self._write_times(times)
        return raw

    def add_asset(self, source: Path, name: str | None = None) -> Path:
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        target_name = sanitize_name(name or source.name, "file")
        target = self.assets_dir / target_name
        counter = 1
        while target.exists():
            target = self.assets_dir / f"{Path(target_name).stem}-{counter}{Path(target_name).suffix}"
            counter += 1
        target.write_bytes(Path(source).read_bytes())
        return target

    def list_assets(self) -> list[Path]:
        if not self.assets_dir.is_dir():
            return []
        return sorted(p for p in self.assets_dir.iterdir() if p.is_file())

    def asset_path(self, name: str) -> Path:
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        clean = sanitize_name(name, "file")
        target = (self.assets_dir / clean).resolve()
        try:
            target.relative_to(self.assets_dir.resolve())
        except ValueError:
            raise ValueError(f"недопустимое имя файла: {name!r}")
        return target


class UserStore:
    def __init__(self, engine_root: str | Path):
        self.root = Path(engine_root) / "users"

    def bot_dir(self, bot_id) -> Path:
        return self.root / sanitize_name(bot_id, "bot")

    def user_dir(self, bot_id, user_id) -> Path:
        return self.bot_dir(bot_id) / sanitize_name(user_id, "default")

    def bot_folder(self, bot_id) -> Path:
        directory = self.bot_dir(bot_id)
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def ensure_bot(self, bot_id) -> Path:
        return self.bot_folder(bot_id)

    def list_bot_folders(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir() if p.is_dir())

    def list_users(self, bot_id) -> list[str]:
        directory = self.bot_dir(bot_id)
        if not directory.is_dir():
            return []
        return sorted(p.name for p in directory.iterdir() if p.is_dir())

    def space(self, bot_id, user_id) -> UserSpace:
        return UserSpace(self, bot_id, user_id)

    def ensure_user(self, bot_id, user_id) -> UserSpace:
        return self.space(bot_id, user_id).ensure()

    def reset_user(self, bot_id, user_id) -> "UserSpace":
        space = self.space(bot_id, user_id)
        space.dir.mkdir(parents=True, exist_ok=True)
        for child in list(space.dir.iterdir()):
            if child.is_dir():
                for item in child.rglob("*"):
                    if item.is_file():
                        item.unlink()
                for item in sorted(child.rglob("*"), reverse=True):
                    if item.is_dir():
                        item.rmdir()
                child.rmdir()
            else:
                child.unlink()
        return space.ensure()
