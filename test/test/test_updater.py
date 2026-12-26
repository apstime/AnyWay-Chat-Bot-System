import io
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT.parent.parent / "Chat Bot Engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from engine.installer import InstallError
from engine.updater import DEFAULT_INTERVAL, STATE_FILENAME, Updater

FAILED = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def files_to_zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, text in files.items():
            zf.writestr("repo-main/" + path, text)
    return buf.getvalue()


def bot_files(bot_id="updbot", creator="creator_x", body="привет", worker=None):
    files = {
        "profile/id.txt": bot_id + "\n",
        "profile/name.txt": "Upd Bot\n",
        "creator.txt": creator + "\n",
        "Scenes/cmd/scene_data.awbs": 'option trigger = "/hi"\nsend "' + body + '"\n',
    }
    if worker:
        files["worker/main.py"] = worker
    return files


def test_updater_cycle():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-upd-")).resolve()
    try:
        (tmp / "bots" / "importers").mkdir(parents=True)
        (tmp / "bots" / "importers" / "updbot.txt").write_text("https://github.com/test/updbot\n", encoding="utf-8")
        (tmp / "verified-developer.json").write_text(json.dumps({"developers": []}), encoding="utf-8")
        state_path = tmp / STATE_FILENAME
        updater = Updater(tmp / "bots", state_path)
        zip1 = files_to_zip(bot_files(body="привет"))

        r1 = updater.check_all(downloader=lambda url: zip1)
        check("updater: первая проверка ставит бота", bool(r1) and r1[0].get("status") == "updated" and (tmp / "bots" / "work" / "updbot" / "profile" / "id.txt").is_file(), str(r1))
        st = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
        check("updater: состояние сохранено", "updbot" in st.get("bots", {}) and st["bots"]["updbot"].get("hash"), str(st)[:200])
        check("updater: интервал по умолчанию 60", DEFAULT_INTERVAL == 60)

        r2 = updater.check_all(downloader=lambda url: zip1)
        check("updater: без изменений — same", bool(r2) and r2[0].get("status") == "same", str(r2))

        zip2 = files_to_zip(bot_files(body="обновлено"))
        r3 = updater.check_all(downloader=lambda url: zip2)
        check("updater: изменение — updated", bool(r3) and r3[0].get("status") == "updated", str(r3))
        scene = (tmp / "bots" / "work" / "updbot" / "Scenes" / "cmd" / "scene_data.awbs").read_text(encoding="utf-8")
        check("updater: файл бота обновился", "обновлено" in scene, scene)
        st3 = json.loads(state_path.read_text(encoding="utf-8"))
        check("updater: хэш обновился", st3["bots"]["updbot"].get("hash") != st["bots"]["updbot"].get("hash"), str(st3)[:200])

        def broken(url):
            raise InstallError("сеть недоступна")

        updater2 = Updater(tmp / "bots", state_path)
        r4 = updater2.check_all(downloader=broken)
        check("updater: ошибка скачивания не роняет", bool(r4) and r4[0].get("status") == "error" and "сеть" in r4[0].get("error", ""), str(r4))
        st4 = json.loads(state_path.read_text(encoding="utf-8"))
        check("updater: ошибка записана в состояние", "сеть" in st4["bots"]["updbot"].get("last_error", ""), str(st4["bots"]["updbot"])[:200])

        wzip = files_to_zip(bot_files("wbot", "creator_x", "hi", worker="def run(v):\n    return v\n"))
        (tmp / "bots" / "importers" / "wbot.txt").write_text("https://github.com/test/wbot\n", encoding="utf-8")
        r5 = updater2.check_all(downloader=lambda url: wzip if "wbot" in url else zip2)
        by = {x["name"]: x for x in r5}
        check("updater: бот с воркером уходит в blocked", by.get("wbot", {}).get("status") == "updated" and by.get("wbot", {}).get("blocked") is True and (tmp / "bots" / "blocked" / "wbot").is_dir(), str(by.get("wbot")))
        check("updater: второй бот этим же проходом — same", by.get("updbot", {}).get("status") == "same", str(by.get("updbot")))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    print("== updater")
    test_updater_cycle()
    if FAILED:
        print("\nПРОВАЛЕНО: " + str(len(FAILED)))
        for n in FAILED:
            print(" -", n)
        raise SystemExit(1)
    print("\nВсе тесты апдейтера прошли")
