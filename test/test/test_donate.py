import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = ROOT.parent / "app"
ENGINE = ROOT.parent.parent / "Chat Bot Engine"
for _p in (str(APP), str(ENGINE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from client_core import TestCore
from engine.app import Engine

FAILED = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def make_root():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-pay-")).resolve()
    src = ENGINE / "bots" / "work" / "official test"
    shutil.copytree(src, tmp / "bots" / "work" / "official test", ignore=shutil.ignore_patterns(".git", "__pycache__"))
    shutil.copy2(ENGINE / "verified-developer.json", tmp / "verified-developer.json")
    return tmp, Engine(tmp)


def test_official_donate():
    tmp, engine = make_root()
    try:
        u = tmp / "users" / "official test" / "42"
        r1 = engine.process({"id": "p1", "bot": "official test", "user": 42, "text": "/start"})
        buttons = [a for a in r1.get("actions", []) if a.get("type") == "button"]
        pay = next((b for b in buttons if b.get("id") == "pay"), None)
        check("pay: кнопка «Оплатить» в меню /start", pay is not None and pay.get("kind") == "donate" and pay.get("amount") == 10, str(buttons)[:300])
        check("pay: описание кнопки", pay is not None and pay.get("description") == "Поблагодарить автора", str(pay)[:200])
        check("pay: name кнопки", pay is not None and pay.get("name") == "Оплатить", str(pay)[:200])

        r2 = engine.process({"id": "p2", "bot": "official test", "user": 42, "text": "pay"})
        donate = [a for a in r2.get("actions", []) if a.get("type") == "donate"]
        check("pay: нажатие даёт запрос donate", len(donate) == 1, str(r2)[:400])
        act = donate[0] if donate else {}
        check(
            "pay: поля запроса donate",
            act.get("button") == "pay" and act.get("id") == "pay" and act.get("name") == "Оплатить"
            and act.get("kind") == "donate" and act.get("amount") == 10 and act.get("description") == "Поблагодарить автора",
            str(act)[:400],
        )
        check(
            "pay: пользователь, бот, создатель, время",
            act.get("user") == 42 and act.get("bot") == "official test" and act.get("creator") == "creator_001" and isinstance(act.get("time"), int),
            str(act)[:400],
        )
        check("pay: notify в ответе", isinstance(r2.get("notify"), list) and len(r2["notify"]) == 1 and r2["notify"][0].get("type") == "donate", str(r2.get("notify"))[:300])
        check("pay: notify совпадает с запросом", r2["notify"][0].get("amount") == 10 and r2["notify"][0].get("creator") == "creator_001" and r2["notify"][0].get("user") == 42, str(r2["notify"])[:300])

        don_file = u / "donations.json"
        dj = json.loads(don_file.read_text(encoding="utf-8")) if don_file.is_file() else {}
        check("pay: donations.json создан", don_file.is_file(), str(don_file))
        check("pay: запись в donations.json", len(dj.get("donations", [])) == 1, str(dj)[:400])
        rec = dj["donations"][0] if dj.get("donations") else {}
        check(
            "pay: поля записи доната",
            rec.get("type") == "donate" and rec.get("button") == "pay" and rec.get("name") == "Оплатить"
            and rec.get("amount") == 10 and rec.get("user") == 42 and rec.get("creator") == "creator_001"
            and rec.get("bot") == "official test" and rec.get("time") == act.get("time"),
            str(rec)[:400],
        )
        check("pay: notifications не тронуты", dj.get("notifications") == [], str(dj)[:200])
        data = json.loads((u / "data.json").read_text(encoding="utf-8"))
        check("pay: data.json считает сообщения", data.get("messages") == 2, str(data)[:200])

        r3 = engine.process({"id": "p3", "bot": "official test", "user": 42, "text": "pay"})
        dj2 = json.loads(don_file.read_text(encoding="utf-8"))
        check("pay: повторное нажатие добавляет второй донат", len(dj2.get("donations", [])) == 2 and dj2["donations"][1].get("amount") == 10, str(dj2)[:300])
        check("pay: первый донат сохранён", dj2["donations"][0].get("time") == rec.get("time"), str(dj2["donations"][0])[:200])

        engine.reset_user("official test", 42)
        dj3 = json.loads(don_file.read_text(encoding="utf-8")) if don_file.is_file() else {}
        check("pay: reset очищает донаты", dj3.get("donations") == [] and dj3.get("notifications") == [], str(dj3)[:200])

        core = TestCore(engine_dir=tmp)
        rc = core.send("official test", "7", "/start")
        cbtn = next((b for b in rc.get("actions", []) if b.get("type") == "button" and b.get("id") == "pay"), None)
        check("pay: редактор видит кнопку donate", cbtn is not None and cbtn.get("kind") == "donate", str(rc)[:300])
        check("pay: button_command ведёт на id кнопки", core.button_command(cbtn) == "pay" if cbtn else False)
        rp = core.send("official test", "7", "pay")
        check("pay: редактор получает donate", any(a.get("type") == "donate" and a.get("amount") == 10 for a in rp.get("actions", [])), str(rp)[:300])
        f7 = tmp / "users" / "official test" / "7" / "donations.json"
        d7 = json.loads(f7.read_text(encoding="utf-8")) if f7.is_file() else {}
        check("pay: донат редактора в donations.json", len(d7.get("donations", [])) == 1 and d7["donations"][0].get("user") == "7", str(d7)[:300])

        r9s = core.send("official test", "9", "/start")
        hello = next((b for b in r9s.get("actions", []) if b.get("type") == "button" and b.get("id") == "hello"), None)
        cmd = core.button_command(hello) if hello else None
        rh = core.send("official test", "9", cmd or "")
        th = [a.get("text", "") for a in rh.get("actions", []) if a.get("type") == "text"]
        f9 = tmp / "users" / "official test" / "9" / "donations.json"
        d9 = json.loads(f9.read_text(encoding="utf-8")) if f9.is_file() else {}
        check("pay: обычная кнопка не создаёт донат", cmd == "Привет" and "Как тебя зовут?" in th and d9.get("donations") == [], str(d9)[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_donate_alias_and_defaults():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-pay2-")).resolve()
    try:
        bot = tmp / "bots" / "work" / "paybot"
        (bot / "profile").mkdir(parents=True)
        (bot / "profile" / "id.txt").write_text("paybot\n", encoding="utf-8")
        (bot / "creator.txt").write_text("creator_x\n", encoding="utf-8")
        scene = bot / "Scenes" / "cmd"
        scene.mkdir(parents=True)
        (scene / "scene_data.awbs").write_text(
            'option trigger = "/pay"\n'
            'lib_\n{\n'
            '    button("d1")_\n    {\n        name("Донат")\n        type(донат)\n        amount(25)\n    }\n'
            '    button("d2")_\n    {\n        name("Донат без суммы")\n        type(donate)\n    }\n'
            '}\n'
            'send "Жми" with button("d1"), button("d2")\n',
            encoding="utf-8",
        )
        engine = Engine(tmp)
        r = engine.process({"id": "a1", "bot": "paybot", "user": 1, "text": "/pay"})
        buttons = [a for a in r.get("actions", []) if a.get("type") == "button"]
        check("pay2: кириллический type(донат)", len(buttons) == 2 and buttons[0].get("kind") == "donate" and buttons[0].get("amount") == 25, str(buttons)[:300])
        r2 = engine.process({"id": "a2", "bot": "paybot", "user": 1, "text": "d1"})
        a2 = (r2.get("actions") or [{}])[0]
        check("pay2: type(донат) срабатывает при нажатии", a2.get("type") == "donate" and a2.get("amount") == 25 and a2.get("creator") == "creator_x", str(a2)[:300])
        r3 = engine.process({"id": "a3", "bot": "paybot", "user": 1, "text": "d2"})
        a3 = (r3.get("actions") or [{}])[0]
        check("pay2: без amount сумма 0", a3.get("type") == "donate" and a3.get("amount") == 0, str(a3)[:300])
        dj = json.loads((tmp / "users" / "paybot" / "1" / "donations.json").read_text(encoding="utf-8"))
        check("pay2: обе записи в donations.json", len(dj.get("donations", [])) == 2, str(dj)[:300])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    print("== donate")
    test_official_donate()
    test_donate_alias_and_defaults()
    if FAILED:
        print("\nПРОВАЛЕНО: " + str(len(FAILED)))
        for n in FAILED:
            print(" -", n)
        raise SystemExit(1)
    print("\nВсе тесты оплаты боту прошли")
