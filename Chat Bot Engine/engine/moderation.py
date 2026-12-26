from __future__ import annotations

import json
import re
from pathlib import Path

__all__ = [
    "COMPONENT_WORKER",
    "COMPONENT_DONATE",
    "VERIFIED_FILENAME",
    "detect_components",
    "read_creator",
    "load_verified",
    "needs_moderation",
]

COMPONENT_WORKER = "worker"
COMPONENT_DONATE = "donate"
VERIFIED_FILENAME = "verified-developer.json"

_DONATE_RE = re.compile(r"type\s*\(\s*[\"']?(?:donate|донат)[\"']?\s*\)", re.IGNORECASE)


def _has_worker(bot_dir: Path) -> bool:
    worker = bot_dir / "worker"
    if worker.is_dir():
        return any(p.suffix.lower() == ".py" for p in worker.rglob("*.py"))
    return worker.is_file() and worker.suffix.lower() == ".py"


def _has_donate(bot_dir: Path) -> bool:
    scenes = bot_dir / "Scenes"
    if not scenes.is_dir():
        return False
    for script in list(scenes.glob("*/*.awbs")) + list(scenes.glob("*/*.awds")):
        try:
            text = script.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        if _DONATE_RE.search(text):
            return True
    return False


def detect_components(bot_dir) -> list[str]:
    bot_dir = Path(bot_dir)
    found: list[str] = []
    if _has_worker(bot_dir):
        found.append(COMPONENT_WORKER)
    if _has_donate(bot_dir):
        found.append(COMPONENT_DONATE)
    return found


def read_creator(bot_dir) -> str:
    try:
        return (Path(bot_dir) / "creator.txt").read_text(encoding="utf-8-sig").strip()
    except OSError:
        return ""


def load_verified(engine_root) -> set[str]:
    path = Path(engine_root) / VERIFIED_FILENAME
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return set()
    if isinstance(data, dict):
        items = data.get("developers") or data.get("verified") or []
    elif isinstance(data, list):
        items = data
    else:
        items = []
    if not isinstance(items, list):
        return set()
    return {str(x).strip() for x in items if str(x).strip()}


def needs_moderation(bot_dir, engine_root) -> list[str]:
    components = detect_components(bot_dir)
    if not components:
        return []
    creator = read_creator(bot_dir)
    if creator and creator in load_verified(engine_root):
        return []
    return components
