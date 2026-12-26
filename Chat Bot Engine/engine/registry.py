from __future__ import annotations

import re
from pathlib import Path

from .interpreter import AwbsRuntimeError
from .parser import AwbsSyntaxError, Scenario, load_scenario

__all__ = [
    "Bot",
    "Registry",
    "FALLBACK_TRIGGER",
    "WORK_DIRNAME",
    "IMPORTERS_DIRNAME",
    "BLOCKED_DIRNAME",
]

SCRIPT_NAMES = ("scene_data.awbs", "scene_data.awds")
FALLBACK_TRIGGER = "***random"

WORK_DIRNAME = "work"
IMPORTERS_DIRNAME = "importers"
BLOCKED_DIRNAME = "blocked"


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError:
        return path.read_text(encoding="cp1251", errors="replace").strip()


def _matches(sc: Scenario, text: str) -> bool:
    candidates = {sc.trigger, sc.folder_name}
    if sc.trigger.startswith("/"):
        candidates.add(sc.trigger.lstrip("/"))
    else:
        candidates.add("/" + sc.trigger)
    if text in candidates:
        return True
    folded = text.casefold()
    return folded in {c.casefold() for c in candidates}


class Bot:
    def __init__(self, path: str | Path):
        self.path = Path(path).resolve()
        self.profile_dir = self.path / "profile"
        self.scenes_dir = self.path / "Scenes"
        self.mini_app_dir = self.path / "Mini app"

    @property
    def id(self) -> str:
        return _read_text(self.profile_dir / "id.txt") or self.path.name

    @property
    def name(self) -> str:
        return _read_text(self.profile_dir / "name.txt") or self.id

    @property
    def icon(self) -> Path | None:
        p = self.profile_dir / "icon.png"
        return p if p.exists() else None

    @property
    def creator(self) -> str:
        return _read_text(self.path / "creator.txt")

    @property
    def has_mini_app(self) -> bool:
        return self.mini_app_dir.is_dir() and any(self.mini_app_dir.iterdir())

    def load_scenarios(self) -> list[Scenario]:
        if not self.scenes_dir.is_dir():
            return []
        result: list[Scenario] = []
        for directory in sorted(self.scenes_dir.iterdir()):
            if not directory.is_dir():
                continue
            script = self._find_script(directory)
            if script is None:
                continue
            try:
                result.append(load_scenario(directory, script))
            except AwbsSyntaxError as exc:
                result.append(
                    Scenario(
                        trigger=directory.name,
                        folder_name=directory.name,
                        directory=directory,
                        script_path=script,
                        options={},
                        objects={},
                        uses=[],
                        body=[],
                        error=f"{script.name}: {exc}",
                    )
                )
        return result

    @staticmethod
    def _find_script(directory: Path) -> Path | None:
        for name in SCRIPT_NAMES:
            p = directory / name
            if p.is_file():
                return p
        others = sorted(directory.glob("*.awbs")) + sorted(directory.glob("*.awds"))
        return others[0] if others else None

    @staticmethod
    def _is_fallback(sc: Scenario) -> bool:
        return sc.trigger.casefold() == FALLBACK_TRIGGER.casefold() or sc.folder_name.casefold() == FALLBACK_TRIGGER.casefold()

    def find_fallback(self) -> Scenario | None:
        for sc in self.load_scenarios():
            if self._is_fallback(sc):
                return sc
        return None

    @staticmethod
    def _button_type(obj: dict) -> str:
        if obj.get("kind") != "button":
            return ""
        prop = obj.get("props", {}).get("type")
        if not isinstance(prop, dict):
            return ""
        value = prop.get("v") if prop.get("t") == "str" else prop.get("name", "")
        return str(value or "").casefold()

    @classmethod
    def _is_donate_object(cls, obj: dict) -> bool:
        return cls._button_type(obj) in ("donate", "донат")

    @classmethod
    def _is_description_object(cls, obj: dict) -> bool:
        return cls._button_type(obj) in ("description", "описание", "desc", "confirm")

    def _find_button(self, text: str, predicate):
        text = (text or "").strip()
        if not text:
            return None
        for sc in self.load_scenarios():
            for name, obj in sc.objects.items():
                if not predicate(obj):
                    continue
                if text == name or text == obj.get("name"):
                    return sc, obj
                nm = obj.get("props", {}).get("name")
                if isinstance(nm, dict) and nm.get("t") == "str" and text == nm.get("v"):
                    return sc, obj
        return None

    def find_donate_button(self, text: str):
        return self._find_button(text, self._is_donate_object)

    def find_description_button(self, text: str):
        return self._find_button(text, self._is_description_object)

    def find_scenario(self, text: str) -> Scenario | None:
        text = (text or "").strip()
        scenarios = self.load_scenarios()
        for sc in scenarios:
            if self._is_fallback(sc):
                continue
            if sc.trigger == text or sc.folder_name == text:
                return sc
        for sc in scenarios:
            if self._is_fallback(sc):
                continue
            if _matches(sc, text):
                return sc
        return None

    def resolve_message(self, text: str) -> tuple[Scenario | None, bool]:
        text = (text or "").strip()
        if text.casefold() == FALLBACK_TRIGGER.casefold():
            fb = self.find_fallback()
            if fb is not None:
                return fb, True
        sc = self.find_scenario(text)
        if sc is not None:
            return sc, False
        fb = self.find_fallback()
        if fb is not None:
            return fb, True
        return None, False

    def get_scenario_by_target(self, name: str) -> Scenario:
        name = (name or "").strip()
        scenarios = self.load_scenarios()
        for sc in scenarios:
            if sc.trigger == name or sc.folder_name == name:
                return sc
        for sc in scenarios:
            if _matches(sc, name):
                return sc
        raise AwbsRuntimeError(f"сценарий {name!r} не найден")


class Registry:
    def __init__(self, bots_root: str | Path):
        self.bots_root = Path(bots_root)
        self.work_dir = self.bots_root / WORK_DIRNAME
        self.importers_dir = self.bots_root / IMPORTERS_DIRNAME
        self.blocked_dir = self.bots_root / BLOCKED_DIRNAME
        self.last_error = ""

    def list_bots(self) -> list[Bot]:
        if not self.work_dir.is_dir():
            return []
        return [Bot(p) for p in sorted(self.work_dir.iterdir()) if p.is_dir()]

    def _find_bot(self, target: str) -> Bot | None:
        for bot in self.list_bots():
            if bot.id == target or bot.path.name == target:
                return bot
        folded = target.casefold()
        for bot in self.list_bots():
            if bot.id.casefold() == folded or bot.path.name.casefold() == folded:
                return bot
        return None

    def list_blocked(self) -> list[Bot]:
        if not self.blocked_dir.is_dir():
            return []
        return [Bot(p) for p in sorted(self.blocked_dir.iterdir()) if p.is_dir()]

    def _find_blocked(self, target: str) -> Bot | None:
        for bot in self.list_blocked():
            if bot.id == target or bot.path.name == target:
                return bot
        folded = target.casefold()
        for bot in self.list_blocked():
            if bot.id.casefold() == folded or bot.path.name.casefold() == folded:
                return bot
        return None

    def get_bot(self, bot_id: str | None) -> Bot | None:
        self.last_error = ""
        if not bot_id:
            return None
        target = bot_id.strip()
        bot = self._find_bot(target)
        if bot is not None:
            return bot
        blocked = self._find_blocked(target)
        if blocked is not None:
            self.last_error = f"бот {target!r} заблокирован (требует модерации)"
            return None

        from .installer import InstallError, find_link_for_bot, install_bot

        link = find_link_for_bot(self.bots_root, target)
        if not link:
            return None
        try:
            info = install_bot(self.bots_root, link)
        except InstallError as exc:
            self.last_error = f"установка по ссылке {link}: {exc}"
            return None
        bot = self._find_bot(target)
        if bot is None:
            if info.get("blocked") or self._find_blocked(target) is not None:
                reasons = ", ".join(info.get("components") or []) or "модерация"
                self.last_error = f"бот {target!r} заблокирован (требует модерации: {reasons})"
            return None
        return bot
