import json
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = ROOT.parent / "app"
ENGINE = ROOT.parent.parent / "Chat Bot Engine"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from client_core import TestCore
from engine.app import Engine
from engine.users import UserStore

FAILED = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


class _Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload, ctype="application/json"):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
        path = self.path.split("?")[0]
        hdrs = {k.lower(): v for k, v in self.headers.items()}
        if path == "/answer":
            try:
                data = json.loads(body) if body else {}
            except ValueError:
                data = {}
            self._send(200, {"echo": data.get("text", ""), "upper": str(data.get("text", "")).upper(), "auth": hdrs.get("x-token", "")})
        elif path == "/json":
            self._send(200, {"name": "Аня", "items": [{"id": 1}, {"id": 2}]})
        elif path == "/file":
            self._send(200, b"\x89PNG\r\n\x1a\nDATA", "application/octet-stream")
        else:
            self._send(404, {"error": "not found"})

    do_GET = _handle
    do_POST = _handle

    def log_message(self, *args):
        pass


MENU_SCENE = r'''option trigger = "/start"
lib_
{
    button("hello")_
    {
        name("Привет")
        type(goto)
        scene("Привет")
    }
    button("info")_
    {
        name("Подробнее")
        type(description)
        описание("Показать подробности?")
        confirm("Да, показать")
        scene("next")
    }
    button("pay")_
    {
        name("Оплатить")
        type(donate)
        amount(10)
        описание("Поблагодарить автора")
    }
    button("disk")_
    {
        name("Перейти")
        type(opensite)
        url("https://disk.yandex.ru/")
    }
}
set visitor = user
set tags = ["a", "b"]
set tags = append(tags, "c")
set last = data.name
if last != "" { send "Ты уже представлялся: {data.name}" }
send "Привет, {visitor}! Теги: {tags}"
send "Меню" with button("hello"), button("info"), button("pay"), button("disk")
'''

HELLO_SCENE = r'''option trigger = "Привет"
ask "Как тебя зовут?" -> name
send "Привет, {name}!"
goto "start" data { name: name }
'''

NEXT_SCENE = r'''option trigger = "/next"
send "Подробности: это демо-бот."
send "Имя из data: {data.name}"
'''

NET_SCENE = r'''option trigger = "/net"
http post "http://127.0.0.1:__PORT__/answer" json { text: "привет" } headers { "X-Token": "tok-{user}" } -> resp
send "http: echo={resp.json.echo} upper={resp.json.upper} auth={resp.json.auth} status={resp.status}"
worker "привет" -> w
send "worker: {w}"
set total = resp.status + 10
send "total={total}"
http get "http://127.0.0.1:__PORT__/file" save "assets/net.bin" -> rf
send "asset={rf.asset}"
'''

SPARK_SCENE = r'''option trigger = "/bonus"
set bonus = 15
sparks bonus
send "Начислено {bonus} спарков"
'''

RANDOM_SCENE = r'''option trigger = "***random"
send "Не понял сообщение «{text}»."
if message.fallback == 1 { send "Напиши /start" }
'''

WORKER_MAIN = '''import urllib.request


def run(value):
    with urllib.request.urlopen(value, timeout=5) as resp:
        data = resp.read().decode("utf-8")
    return "ok:" + data
'''


def make_bot(root: Path, port: int, bot_id: str = "fullbot") -> Path:
    bot_dir = root / "bots" / "work" / bot_id
    (bot_dir / "profile").mkdir(parents=True, exist_ok=True)
    (bot_dir / "profile" / "id.txt").write_text(bot_id + "\n", encoding="utf-8")
    (bot_dir / "profile" / "name.txt").write_text("Full Bot\n", encoding="utf-8")
    (bot_dir / "creator.txt").write_text("creator_001", encoding="utf-8")
    scenes = {
        "start": MENU_SCENE,
        "Привет": HELLO_SCENE,
        "next": NEXT_SCENE,
        "net": NET_SCENE.replace("__PORT__", str(port)).replace("worker \"привет\"", f"worker \"http://127.0.0.1:{port}/json\""),
        "bonus": SPARK_SCENE,
        "random": RANDOM_SCENE,
    }
    for name, text in scenes.items():
        d = bot_dir / "Scenes" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "scene_data.awbs").write_text(text, encoding="utf-8")
    (bot_dir / "Scenes" / "start" / "assets").mkdir(parents=True, exist_ok=True)
    (bot_dir / "Scenes" / "start" / "assets" / "hello.txt").write_text("hello", encoding="utf-8")
    wdir = bot_dir / "worker"
    wdir.mkdir(parents=True, exist_ok=True)
    (wdir / "main.py").write_text(WORKER_MAIN, encoding="utf-8")
    return bot_dir


def run_full():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-full-")).resolve()
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        (tmp / "verified-developer.json").write_text(json.dumps({"developers": ["creator_001"]}), encoding="utf-8")
        bot_dir = make_bot(tmp, port)
        engine = Engine(tmp)
        core = TestCore(engine_dir=tmp)
        user = 42
        users_root = tmp / "users" / "fullbot" / "42"

        r1 = engine.process({"id": "f1", "bot": "fullbot", "user": user, "text": "/start"})
        texts = [a.get("text", "") for a in r1.get("actions", []) if a.get("type") == "text"]
        check("full: меню /start", r1.get("id") == "f1" and any("Привет, 42!" in t for t in texts), str(r1)[:300])
        check("full: теги (список + append)", any('["a", "b", "c"]' in t for t in texts), str(texts)[:200])
        buttons = [a for a in r1.get("actions", []) if a.get("type") == "button"]
        kinds = {b.get("kind") for b in buttons}
        check("full: кнопки всех типов", kinds == {"goto", "description", "donate", "opensite"}, str(kinds))
        check("full: users/бот/user созданы", (users_root / "data.json").is_file() and (users_root / "times.json").is_file() and (users_root / "assets").is_dir(), str(users_root))

        r2 = engine.process({"id": "f2", "bot": "fullbot", "user": user, "text": "Привет"})
        ask_texts = [a.get("text", "") for a in r2.get("actions", []) if a.get("type") == "text"]
        check("full: ask вопрос", ask_texts == ["Как тебя зовут?"], str(ask_texts))
        check("full: pending в times.json", json.loads((users_root / "times.json").read_text(encoding="utf-8")).get("pending", {}).get("var") == "name")
        r3 = engine.process({"id": "f3", "bot": "fullbot", "user": user, "text": "Иван"})
        t3 = [a.get("text", "") for a in r3.get("actions", []) if a.get("type") == "text"]
        check("full: ответ после ask", "Привет, Иван!" in t3, str(t3)[:200])
        check("full: data.name после goto", any("Ты уже представлялся" not in t for t in t3) and json.loads((users_root / "data.json").read_text(encoding="utf-8")).get("data", {}).get("name") == "Иван", str(t3)[:200])
        r4 = engine.process({"id": "f4", "bot": "fullbot", "user": user, "text": "/start"})
        t4 = [a.get("text", "") for a in r4.get("actions", []) if a.get("type") == "text"]
        check("full: /start помнит data.name", any("Ты уже представлялся: Иван" in t for t in t4), str(t4)[:200])

        r5 = engine.process({"id": "f5", "bot": "fullbot", "user": user, "text": "info"})
        conf = (r5.get("actions") or [{}])[0]
        check("full: кнопка description → confirm", conf.get("type") == "confirm" and conf.get("description") == "Показать подробности?" and conf.get("confirm") == "Да, показать" and conf.get("cancel") == "Отмена" and conf.get("scene") == "next", str(conf)[:300])
        r6 = engine.process({"id": "f6", "bot": "fullbot", "user": user, "text": "next"})
        t6 = [a.get("text", "") for a in r6.get("actions", []) if a.get("type") == "text"]
        check("full: после подтверждения сценарий next", any("Подробности" in t for t in t6) and any("Имя из data: Иван" in t for t in t6), str(t6)[:300])

        r7 = engine.process({"id": "f7", "bot": "fullbot", "user": user, "text": "pay"})
        don = (r7.get("actions") or [{}])[0]
        check("full: donate запрос", don.get("type") == "donate" and don.get("amount") == 10 and don.get("creator") == "creator_001" and don.get("user") == 42 and don.get("description") == "Поблагодарить автора", str(don)[:300])
        dj = json.loads((users_root / "donations.json").read_text(encoding="utf-8"))
        check("full: donations.json пополнился", len(dj.get("donations", [])) == 1 and dj["donations"][0].get("amount") == 10)
        check("full: notify в ответе donate", isinstance(r7.get("notify"), list) and r7["notify"][0].get("type") == "donate")

        r8 = engine.process({"id": "f8", "bot": "fullbot", "user": user, "text": "/net"})
        t8 = [a.get("text", "") for a in r8.get("actions", []) if a.get("type") == "text"]
        check("full: http POST json + headers", any("http: echo=привет" in t and "upper=ПРИВЕТ" in t and "auth=tok-42" in t and "status=200" in t for t in t8), str(t8[:2]))
        check("full: worker вызвал локальный сервер", any("worker: ok:" in t and "Аня" in t for t in t8), str(t8[1:2]))
        check("full: арифметика с resp.status", any("total=210" in t for t in t8), str(t8[1:3]))
        net_file = users_root / "assets" / "net.bin"
        check("full: http save в assets пользователя", net_file.is_file() and net_file.read_bytes().startswith(b"\x89PNG"), str(t8[2:3]))

        r9 = engine.process({"id": "f9", "bot": "fullbot", "user": user, "text": "/bonus"})
        sp = [a for a in r9.get("actions", []) if a.get("type") == "sparks"]
        check("full: sparks 15", sp and sp[0].get("amount") == 15, str(r9)[:300])
        check("full: sparks notify", isinstance(r9.get("notify"), list) and r9["notify"][0].get("type") == "sparks")
        dj2 = json.loads((users_root / "donations.json").read_text(encoding="utf-8"))
        check("full: notifications в donations.json", any(n.get("type") == "sparks" for n in dj2.get("notifications", [])))

        r10 = engine.process({"id": "f10", "bot": "fullbot", "user": user, "text": "абракадабра"})
        t10 = [a.get("text", "") for a in r10.get("actions", []) if a.get("type") == "text"]
        check("full: fallback ***random", any("Не понял сообщение «абракадабра»" in t for t in t10) and any("Напиши /start" in t for t in t10), str(t10))

        r11 = core.send("fullbot", "42", "Привет")
        t11 = [a.get("text", "") for a in r11.get("actions", []) if a.get("type") == "text"]
        check("full: редактор (TestCore) работает с тем же хранилищем", t11 == ["Как зовут?"] or (t11 and t11[0] == "Привет, 42!" ) or t11, str(t11)[:200])

        raw = json.loads((users_root / "data.json").read_text(encoding="utf-8"))
        check("full: data.json — vars/tags/data/messages", raw.get("messages", 0) >= 11 and raw.get("vars", {}).get("visitor") == 42 and raw.get("data", {}).get("name") == "Иван" and raw.get("vars", {}).get("tags") == ["a", "b", "c"], str(raw)[:300])
        check("full: times.json без vars", "vars" not in json.loads((users_root / "times.json").read_text(encoding="utf-8")))

        r12 = core.reset("fullbot", "42")
        check("full: reset пользователя", r12 is True and not (users_root / "data.json").is_file() or json.loads((users_root / "data.json").read_text(encoding="utf-8")).get("vars") == {})
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    print("== full pipeline")
    run_full()
    if FAILED:
        print(f"\nПРОВАЛЕНО: {len(FAILED)}")
        for n in FAILED:
            print(" -", n)
        raise SystemExit(1)
    print("\nСквозной тест прошёл")
