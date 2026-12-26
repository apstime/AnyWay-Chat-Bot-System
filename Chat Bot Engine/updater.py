from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.updater import DEFAULT_INTERVAL, Updater


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Проверка обновлений ботов из GitHub-репозиториев (боты/importers)")
    ap.add_argument("--root", default=str(ROOT), help="папка движка (bots/, users/)")
    ap.add_argument("--interval", type=int, default=DEFAULT_INTERVAL, help="интервал проверки в секундах")
    ap.add_argument("--once", action="store_true", help="проверить один раз и выйти")
    ap.add_argument("--quiet", action="store_true", help="печатать только обновления и ошибки")
    args = ap.parse_args(argv)

    updater = Updater(Path(args.root) / "bots")
    while True:
        started = time.time()
        reports = updater.check_all()
        updated = [r for r in reports if r.get("status") == "updated"]
        errors = [r for r in reports if r.get("status") == "error"]
        if not args.quiet:
            print(json.dumps({"time": int(started), "checked": len(reports), "updated": updated, "errors": errors}, ensure_ascii=False))
        else:
            for r in updated:
                print("updated:", r.get("id"), r.get("status"), "blocked" if r.get("blocked") else "work")
            for r in errors:
                print("error:", r.get("name"), r.get("error"))
        sys.stdout.flush()
        if args.once:
            return 0
        elapsed = time.time() - started
        time.sleep(max(1.0, args.interval - elapsed))


if __name__ == "__main__":
    raise SystemExit(main())
