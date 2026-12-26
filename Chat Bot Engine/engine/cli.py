from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path


def _bootstrap() -> None:
    root = Path(__file__).resolve().parent
    if str(root) in sys.path:
        return
    parent_name = root.parent.name
    if parent_name == "Engine":
        sys.path.insert(0, str(root))
        return
    sys.path.insert(0, str(root.parent))


_bootstrap()

from engine.app import Engine

_GITHUB_LINK_RE = re.compile(r"^(?:https?://)?(?:www\.)?github\.com/", re.IGNORECASE)


def _read_request(args) -> dict:
    if args.bot is not None and args.text is not None:
        return {
            "id": args.id or f"cli-{int(time.time() * 1000)}",
            "bot": args.bot,
            "user": args.user if args.user is not None else "cli",
            "text": args.text,
            "files": args.file or [],
            "data": {},
        }
    source = args.command or args.input
    if source:
        raw = Path(source).read_text(encoding="utf-8-sig")
    else:
        raw = sys.stdin.read()
    request = json.loads(raw)
    if not isinstance(request, dict):
        raise ValueError("команда должна быть JSON-объектом {id, bot, user, text}")
    return request


def _resolve_bot_link(engine, request: dict):
    bot_ref = request.get("bot") if request.get("bot") is not None else request.get("bot_id")
    if not isinstance(bot_ref, str) or not _GITHUB_LINK_RE.match(bot_ref.strip()):
        return None
    from engine.installer import InstallError, find_bot_by_link, install_bot, normalize_url

    url = normalize_url(bot_ref.strip())
    bots_root = engine.registry.bots_root
    try:
        installed = install_bot(bots_root, url)
        bot_id = installed["id"]
    except InstallError:
        bot_id = find_bot_by_link(bots_root, url)
        if not bot_id:
            raise
    request.pop("bot_id", None)
    request["bot"] = bot_id
    return bot_id


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser(
        description="Движок сценариев .awbs: команда (JSON) -> ответ (JSON)"
    )
    ap.add_argument("command", nargs="?", help="JSON-файл команды: id, bot, user, text, files, data")
    ap.add_argument("answer", nargs="?", help="JSON-файл ответа; без него ответ пишется в stdout")
    ap.add_argument("-i", "--input", dest="input", help="JSON-файл команды (то же, что первый аргумент)")
    ap.add_argument("-o", "--output", help="JSON-файл ответа (то же, что второй аргумент)")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent), help="папка движка (bots/)")
    ap.add_argument("--bot", help="id бота для CLI-режима")
    ap.add_argument("--id", help="id команды для CLI-режима")
    ap.add_argument("--user", help="id пользователя для CLI-режима")
    ap.add_argument("--text", help="текст команды для CLI-режима")
    ap.add_argument("--file", action="append", default=[], help="прикреплённый файл (путь)")
    ap.add_argument("--install", metavar="URL", help="установить бота из GitHub-репозитория по ссылке (бот — в bots\\work, ссылка — в bots\\importers)")
    ap.add_argument("--force", action="store_true", help="переустановить бота, если он уже есть")
    ap.add_argument("--list-bots", action="store_true", help="показать работающих ботов из bots\\work и выйти")

    args = ap.parse_args(argv)
    engine = Engine(args.root)

    if args.install:
        from engine.installer import InstallError, install_bot

        try:
            info = install_bot(engine.registry.bots_root, args.install, force=args.force)
        except InstallError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1
        print(json.dumps({"ok": True, **info}, ensure_ascii=False, indent=2))
        return 0

    if args.list_bots:
        bots = []
        for bot in engine.registry.list_bots():
            bots.append(
                {
                    "id": bot.id,
                    "name": bot.name,
                    "folder": bot.path.name,
                    "scenes": [sc.trigger for sc in bot.load_scenarios()],
                }
            )
        print(json.dumps({"bots": bots}, ensure_ascii=False, indent=2))
        return 0

    try:
        request = _read_request(args)
    except Exception as exc:
        print(json.dumps({"id": None, "actions": [], "error": f"ошибка чтения команды: {exc}"}, ensure_ascii=False))
        return 1

    try:
        _resolve_bot_link(engine, request)
    except Exception as exc:
        response = {
            "id": request.get("id"),
            "user": request.get("user"),
            "actions": [],
            "error": f"установка бота по ссылке: {exc}",
        }
    else:
        response = engine.process(request)

    data = json.dumps(response, ensure_ascii=False, indent=2)
    out_path = args.output or args.answer
    if out_path:
        Path(out_path).write_text(data, encoding="utf-8")
        print(out_path)
    else:
        print(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
