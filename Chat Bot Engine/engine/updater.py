from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from .installer import InstallError, download_github_zip, install_bot_from_zip
from .registry import IMPORTERS_DIRNAME

__all__ = ["Updater", "DEFAULT_INTERVAL", "STATE_FILENAME"]

DEFAULT_INTERVAL = 60
STATE_FILENAME = "updater.json"


class Updater:
    def __init__(self, bots_root: str | Path, state_path: str | Path | None = None):
        self.bots_root = Path(bots_root)
        self.importers_dir = self.bots_root / IMPORTERS_DIRNAME
        self.state_path = Path(state_path) if state_path else self.bots_root.parent / STATE_FILENAME

    def _load_state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self, state: dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.state_path)

    def _links(self) -> list[tuple[str, str]]:
        if not self.importers_dir.is_dir():
            return []
        result = []
        for path in sorted(self.importers_dir.glob("*.txt")):
            try:
                text = path.read_text(encoding="utf-8-sig")
            except OSError:
                continue
            url = ""
            for line in text.splitlines():
                line = line.strip()
                if line:
                    url = line
                    break
            if url:
                result.append((path.stem, url))
        return result

    def check_all(self, downloader=None, force: bool = False) -> list[dict]:
        state = self._load_state()
        bots_state = state.get("bots") if isinstance(state.get("bots"), dict) else {}
        reports = []
        for name, url in self._links():
            report = self._check_one(name, url, bots_state, downloader=downloader or download_github_zip, force=force)
            reports.append(report)
        state["bots"] = bots_state
        state["updated_at"] = int(time.time())
        self._save_state(state)
        return reports

    def _check_one(self, name: str, url: str, bots_state: dict, downloader, force: bool) -> dict:
        entry = bots_state.get(name) if isinstance(bots_state.get(name), dict) else {}
        try:
            data = downloader(url)
        except InstallError as exc:
            report = {"name": name, "url": url, "status": "error", "error": str(exc)}
            bots_state[name] = {**entry, "url": url, "last_check": int(time.time()), "last_error": str(exc)}
            return report
        except Exception as exc:
            report = {"name": name, "url": url, "status": "error", "error": str(exc)}
            bots_state[name] = {**entry, "url": url, "last_check": int(time.time()), "last_error": str(exc)}
            return report
        digest = hashlib.sha256(data).hexdigest()
        if not force and entry.get("hash") == digest and entry.get("installed"):
            bots_state[name] = {**entry, "last_check": int(time.time()), "last_error": ""}
            return {"name": name, "url": url, "status": "same", "hash": digest}
        try:
            info = install_bot_from_zip(self.bots_root, data, url, force=True)
        except InstallError as exc:
            bots_state[name] = {**entry, "url": url, "last_check": int(time.time()), "last_error": str(exc)}
            return {"name": name, "url": url, "status": "error", "error": str(exc)}
        bots_state[name] = {
            "url": url,
            "hash": digest,
            "installed": True,
            "id": info.get("id"),
            "path": info.get("path"),
            "blocked": info.get("blocked"),
            "installed_at": int(time.time()),
            "last_check": int(time.time()),
            "last_error": "",
        }
        return {
            "name": name,
            "url": url,
            "status": "updated",
            "id": info.get("id"),
            "path": info.get("path"),
            "blocked": info.get("blocked"),
        }

    def __repr__(self) -> str:
        return f"Updater({self.bots_root!r})"
