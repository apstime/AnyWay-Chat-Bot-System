from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def _find_engine_root() -> Path:
    here = Path(__file__).resolve().parent
    for parent in (here, *here.parents):
        if (parent / "Chat Bot Engine").is_dir():
            return parent / "Chat Bot Engine"
    return here.parent.parent / "Chat Bot Engine"


ROOT = _find_engine_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.app import Engine
from engine.parser import parse

BOT = "official test"
FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = ""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def make_bot(tmp: Path, bot_id: str = BOT, scenes: dict | None = None) -> Path:
    bot_dir = tmp / "bots" / "work" / bot_id
    (bot_dir / "profile").mkdir(parents=True, exist_ok=True)
    (bot_dir / "profile" / "id.txt").write_text(bot_id + "\n", encoding="utf-8")
    (bot_dir / "profile" / "name.txt").write_text(bot_id + "\n", encoding="utf-8")
    for name, text in (scenes or {}).items():
        d = bot_dir / "Scenes" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "scene_data.awbs").write_text(text, encoding="utf-8")
    return bot_dir


START_SCENE = '''option trigger = "/start"
lib_
{
    button("hello")_
    {
        name("Привет")
        type(goto)
        scene("Привет")
    }
    button("disk")_
    {
        name("Перейти")
        type(opensite)
        url("https://disk.yandex.ru/")
    }
}
set visitor = user
if data.name != "" { send "Ты уже представлялся: {data.name}" }
send "Привет, {visitor}! Это бот official test на движке AnyWay."
send_file "assets/hello.txt" with button("hello"), button("disk")
'''

HELLO_SCENE = '''option trigger = "Привет"
ask "Как тебя зовут?" -> name
send "Привет, {name}!"
goto "start" data { name: name }
'''

FALLBACK_SCENE = '''option trigger = "***random"
send "Не понял сообщение «{text}». Такой команды у меня нет."
if message.fallback == 1 { send "Напиши /start — покажу, что я умею." }
'''


def make_demo_engine() -> tuple[Engine, Path]:
    tmp = Path(tempfile.mkdtemp(prefix="awbs-"))
    bot_dir = make_bot(tmp, BOT, {"start": START_SCENE, "Привет": HELLO_SCENE, "random": FALLBACK_SCENE})
    assets = bot_dir / "Scenes" / "start" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "hello.txt").write_text("привет", encoding="utf-8")
    return Engine(tmp), tmp


def test_parser():
    src = '''
Use.ChatBot
option trigger = "/start"
lib_
{
    button("tp")_
    {
        name("Перейти")
        type(opensite)
        url("https://disk.yandex.ru/")
    }
}
set x = 1
send "hi {x}" with button("tp")
if x == 1 { send "one" } else { send "other" }
goto "start" data { a: x, b: "s" }
'''
    ast = parse(src)
    types = [s["type"] for s in ast]
    check("parser: типы инструкций", types == ["use", "option", "lib", "set", "send", "if", "goto"], str(types))
    lib = ast[2]
    btn = lib["objects"][0]
    check("parser: button id", btn["name"] == "tp" and btn["kind"] == "button")
    check("parser: props button", set(btn["props"].keys()) == {"name", "type", "url"})
    send = ast[4]
    check("parser: with button", send["with"] == [{"kind": "button", "name": "tp"}])
    goto = ast[6]
    check("parser: goto data", goto["data"][0][0] == "a" and goto["data"][1][1]["v"] == "s")


def test_start():
    engine, tmp = make_demo_engine()
    try:
        resp = engine.process({"id": "m1", "bot": BOT, "user": "u1", "text": "/start", "files": []})
        check("start: эхо id", resp.get("id") == "m1", str(resp))
        check("start: эхо user", resp.get("user") == "u1", str(resp))
        check("start: нет ошибки", "error" not in resp, str(resp.get("error")))
        acts = resp["actions"]
        check("start: 4 действия", len(acts) == 4, json.dumps(acts, ensure_ascii=False))
        check("start: текст", acts[0]["type"] == "text" and acts[0]["text"] == "Привет, u1! Это бот official test на движке AnyWay.", str(acts[0]))
        check("start: файл", acts[1]["type"] == "file" and acts[1]["rel"] == "Scenes/start/assets/hello.txt" and Path(acts[1]["path"]).is_file(), str(acts[1]))
        check("start: кнопка hello", acts[2] == {"type": "button", "id": "hello", "name": "Привет", "kind": "goto", "scene": "Привет"}, str(acts[2]))
        check("start: кнопка disk", acts[3] == {"type": "button", "id": "disk", "name": "Перейти", "kind": "opensite", "url": "https://disk.yandex.ru/"}, str(acts[3]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_ask_and_data():
    engine, tmp = make_demo_engine()
    try:
        r1 = engine.process({"id": "a1", "bot": BOT, "user": "u2", "text": "Привет"})
        check("ask: вопрос", r1["id"] == "a1" and len(r1["actions"]) == 1 and r1["actions"][0]["text"] == "Как тебя зовут?", str(r1))
        check("ask: state вернулся в ответе", isinstance(r1.get("state"), dict) and r1["state"].get("pending"), str(r1)[:300])
        r2 = engine.process({"id": "a2", "bot": BOT, "user": "u2", "text": "Иван", "state": r1["state"]})
        acts = r2["actions"]
        check("ask: ответ и goto", r2["id"] == "a2" and "error" not in r2 and acts[0]["text"] == "Привет, Иван!", str(r2))
        check("ask: после ответа меню", any(a["type"] == "text" and "Иван" in a["text"] and "представлялся" in a["text"] for a in acts), str(acts))
        r3 = engine.process({"id": "a3", "bot": BOT, "user": "u2", "text": "/start", "state": r2["state"]})
        texts = [a["text"] for a in r3["actions"] if a["type"] == "text"]
        check("data: помнит имя после перехода", any("Ты уже представлялся: Иван" in t for t in texts), str(texts))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_stateless():
    engine, tmp = make_demo_engine()
    try:
        r1 = engine.process({"id": "s1", "bot": BOT, "user": 77, "text": "Привет"})
        state1 = r1.get("state")
        check("stateless: state в ответе", isinstance(state1, dict) and set(state1.keys()) == {"vars", "data", "frames", "pending"}, str(r1)[:200])
        r2 = engine.process({"id": "s2", "bot": BOT, "user": 77, "text": "Иван", "state": state1})
        check(
            "stateless: диалог продолжается по state",
            any(a.get("type") == "text" and a.get("text") == "Привет, Иван!" for a in r2.get("actions", [])),
            str(r2)[:300],
        )
        r3 = engine.process({"id": "s3", "bot": BOT, "user": 77, "text": "Иван"})
        r3_texts = [a.get("text", "") for a in r3.get("actions", []) if a.get("type") == "text"]
        check(
            "stateless: без state диалог не продолжается (срабатывает ***random)",
            "error" not in r3 and any("Не понял" in t for t in r3_texts) and not any("Привет, Иван!" in t for t in r3_texts),
            str(r3)[:300],
        )
        check("stateless: мусор в state не ломает движок", "error" not in engine.process({"id": "s4", "bot": BOT, "user": "u", "text": "/start", "state": "abc"}), "")
        check("stateless: движок ничего не пишет на диск", not (tmp / "state").exists())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_errors():
    engine, tmp = make_demo_engine()
    try:
        r = engine.process({"id": "e1", "bot": "no-such-bot", "user": "u", "text": "/start"})
        check("errors: бот не найден", r["id"] == "e1" and "error" in r, str(r))
        shutil.rmtree(tmp / "bots" / "work" / "official test" / "Scenes" / "random", ignore_errors=True)
        r2 = engine.process({"id": "e2", "bot": BOT, "user": "u", "text": "/unknown"})
        check("errors: сценарий не найден (без ***random)", r2["id"] == "e2" and "error" in r2, str(r2))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_fallback():
    engine, tmp = make_demo_engine()
    try:
        r = engine.process({"id": "f1", "bot": BOT, "user": "u", "text": "абракадабра"})
        texts = [a.get("text", "") for a in r.get("actions", []) if a.get("type") == "text"]
        check("fallback: нет ошибки", "error" not in r, str(r)[:300])
        check("fallback: текст с сообщением", any("Не понял сообщение «абракадабра»" in t for t in texts), str(texts))
        check("fallback: message.fallback = 1", any("/start" in t for t in texts), str(texts))
        r2 = engine.process({"id": "f2", "bot": BOT, "user": "u", "text": "/start"})
        check(
            "fallback: известная команда идёт в свой сценарий",
            "error" not in r2 and len(r2["actions"]) == 4 and r2["actions"][0]["text"].startswith("Привет, u!"),
            str(r2)[:200],
        )
        r3 = engine.process({"id": "f3", "bot": BOT, "user": "u", "text": "***random"})
        check(
            "fallback: прямое имя ***random",
            "error" not in r3 and any("Не понял" in a.get("text", "") for a in r3.get("actions", [])),
            str(r3)[:200],
        )
        shutil.rmtree(tmp / "bots" / "work" / "official test" / "Scenes" / "random", ignore_errors=True)
        r4 = engine.process({"id": "f4", "bot": BOT, "user": "u", "text": "абракадабра"})
        check("fallback: без ***random — ошибка", "error" in r4, str(r4)[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"hello": "world", "path": self.path}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_http_and_conditions():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-http-"))
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        scene = f'''option trigger = "/net"
http get "http://127.0.0.1:{port}/data?x=1" -> resp
send "status={{resp.status}}"
if resp.body contains "world" {{
    send "нашёл world"
}} else {{
    send "нет world"
}}
set n = 5
if n > 3 {{ send "n>3" }}
if n == 5 {{ send "n==5" }}
http get "http://127.0.0.1:{port}/second" -> resp2
send "body={{resp2.body}}"
'''
        make_bot(tmp, "netbot", {"cmd": scene})
        engine = Engine(tmp)
        r = engine.process({"id": "h1", "bot": "netbot", "user": "u", "text": "/net"})
        texts = [a["text"] for a in r["actions"] if a["type"] == "text"]
        check("http: статус", texts[0] == "status=200", str(texts))
        check("http: contains-ветка", texts[1] == "нашёл world", str(texts))
        check("if: n > 3", "n>3" in texts, str(texts))
        check("if: n == 5", "n==5" in texts, str(texts))
        check("http: тело в плейсхолдере", any('"hello": "world"' in t for t in texts), str(texts))
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


def test_cli():
    import subprocess

    tmp = Path(tempfile.mkdtemp(prefix="awbs-cli-"))
    try:
        make_bot(tmp, "clibot", {"cmd": 'option trigger = "/cls"\nsend "ok {user}"\n'})
        req = tmp / "req.json"
        out = tmp / "resp.json"
        req.write_text(
            json.dumps({"id": "cli-1", "bot": "clibot", "user": "u1", "text": "/cls"}, ensure_ascii=False),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), str(req), "-o", str(out), "--root", str(tmp)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        check("cli: код выхода 0", proc.returncode == 0, proc.stderr[-500:])
        data = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
        check("cli: id и actions", data.get("id") == "cli-1" and data.get("actions", [{}])[0].get("text") == "ok u1", str(data)[:300])

        out2 = tmp / "answer.json"
        proc2 = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), str(req), str(out2), "--root", str(tmp)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        check("cli: второй аргумент — файл ответа", proc2.returncode == 0 and out2.is_file(), (proc2.stderr or "")[-300:])
        data2 = json.loads(out2.read_text(encoding="utf-8")) if out2.is_file() else {}
        check("cli: ответ из файла", data2.get("id") == "cli-1" and data2.get("user") == "u1", str(data2)[:200])
        check("cli: печатает путь к файлу", str(out2) in (proc2.stdout or ""), (proc2.stdout or "")[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _make_bot_zip() -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        files = {
            "profile/id.txt": "zipbot\n",
            "profile/name.txt": "Zip Bot\n",
            "Scenes/cmd/scene_data.awbs": 'option trigger = "/zip"\nsend "zip ok {user}"\n',
            "Mini app/index.html": "<h1>zip</h1>\n",
            "creator.txt": "1\n",
            "readme.md": "# zip\n",
        }
        for path, text in files.items():
            zf.writestr("repo-main/" + path, text)
    return buf.getvalue()


def test_user_id_echo():
    engine, tmp = make_demo_engine()
    try:
        r = engine.process({"id": 101, "bot": BOT, "user": 42, "text": "/start"})
        check("user id: число возвращается числом", r.get("user") == 42 and r.get("id") == 101, str(r)[:200])
        r2 = engine.process({"id": "m2", "bot": BOT, "user": "42", "text": "/start"})
        check("user id: строка возвращается строкой", r2.get("user") == "42" and "error" not in r2, str(r2)[:200])
        r3 = engine.process({"id": "m3", "bot": "no-such-bot", "user": 7, "text": "/start"})
        check("user id: эхо есть и при ошибке", r3.get("user") == 7 and "error" in r3, str(r3)[:200])
        r4 = engine.process({"id": "m4", "bot": BOT, "user": 0, "text": "/start"})
        check("user id: 0 не превращается в default", r4.get("user") == 0, str(r4)[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_installer_parse():
    from engine.installer import InstallError, normalize_url, parse_github_url

    check("installer: простая ссылка", parse_github_url("https://github.com/owner/repo") == ("owner", "repo", ""))
    check("installer: .git", parse_github_url("https://github.com/owner/repo.git")[:2] == ("owner", "repo"))
    check("installer: ветка", parse_github_url("https://github.com/owner/repo/tree/dev") == ("owner", "repo", "dev"))
    check("installer: нормализация", normalize_url("github.com/owner/repo.git/") == "https://github.com/owner/repo")
    try:
        parse_github_url("https://gitlab.com/a/b")
        check("installer: чужой хост отклонён", False)
    except InstallError:
        check("installer: чужой хост отклонён", True)


def test_install_from_zip():
    import engine.installer as inst
    from engine.registry import Registry

    zip_bytes = _make_bot_zip()
    tmp = Path(tempfile.mkdtemp(prefix="awbs-zip-"))
    try:
        bots_root = tmp / "bots"
        info = inst.install_bot_from_zip(bots_root, zip_bytes, "https://github.com/test/repo")
        check("zip: id и папка", info["id"] == "zipbot" and (bots_root / "work" / "zipbot" / "profile" / "id.txt").is_file(), str(info))
        check("zip: файл ссылки", (bots_root / "importers" / "zipbot.txt").read_text(encoding="utf-8").strip() == "https://github.com/test/repo")
        engine = Engine(tmp)
        r = engine.process({"id": "z1", "bot": "zipbot", "user": "u1", "text": "/zip"})
        check("zip: бот работает", "error" not in r and r.get("actions", [{}])[0].get("text") == "zip ok u1", str(r)[:300])
        try:
            inst.install_bot_from_zip(bots_root, zip_bytes, "https://github.com/test/repo")
            check("zip: повтор без --force запрещён", False)
        except inst.InstallError:
            check("zip: повтор без --force запрещён", True)
        info2 = inst.install_bot_from_zip(bots_root, zip_bytes, "https://github.com/test/repo", force=True)
        check("zip: повтор с --force", info2["id"] == "zipbot")

        tmp2 = Path(tempfile.mkdtemp(prefix="awbs-zip2-"))
        try:
            bots2 = tmp2 / "bots"
            (bots2 / "importers").mkdir(parents=True)
            (bots2 / "importers" / "zipbot.txt").write_text("https://github.com/test/repo\n", encoding="utf-8")
            original = inst.download_github_zip
            inst.download_github_zip = lambda url, **kw: zip_bytes
            try:
                bot = Registry(bots2).get_bot("zipbot")
            finally:
                inst.download_github_zip = original
            check("auto: бот скачан по ссылке", bot is not None and (bots2 / "work" / "zipbot" / "Scenes").is_dir())
        finally:
            shutil.rmtree(tmp2, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_cli_bot_url():
    import contextlib
    import io

    import engine.installer as inst
    from engine.cli import main as cli_main

    tmp = Path(tempfile.mkdtemp(prefix="awbs-cli-url-"))
    try:
        req = tmp / "command.json"
        req.write_text(
            json.dumps(
                {"id": "u1", "bot": "https://github.com/test/repo", "user": 42, "text": "/zip"},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        original = inst.download_github_zip
        inst.download_github_zip = lambda url, **kw: _make_bot_zip()
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = cli_main([str(req), "--root", str(tmp)])
        finally:
            inst.download_github_zip = original
        data = json.loads(buf.getvalue())
        check("cli url: бот установлен по ссылке", rc == 0 and data.get("id") == "u1" and data.get("user") == 42, buf.getvalue()[:300])
        check(
            "cli url: ответ сценария",
            any(a.get("type") == "text" and a.get("text") == "zip ok 42" for a in data.get("actions", [])),
            str(data)[:300],
        )
        check("cli url: папка бота создана", (tmp / "bots" / "work" / "zipbot" / "Scenes").is_dir())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


VARS_SCENE = r'''option trigger = "/vars"
set x = 2 + 3 * 2
set y = (2 + 3) * 2
set neg = -5 + 1
send "x={x} y={y} neg={neg}"
set name = upper(trim("  аня  "))
send "name={name}"
set total = 10 / 4
set mod = 10 % 3
set mul = 3 * 4 - 2
send "total={total} mod={mod} mul={mul}"
set tags = split("a,b,c", ",")
set tags = append(tags, "d")
set count = len(tags)
set first = get(tags, 0)
set joined = join(tags, "-")
send "tags={tags} len={count} first={first} joined={joined}"
set obj = { a: 1, b: "two", nested: { c: [10, 20, 30] } }
set nested_val = obj.nested.c.1
send "obj={obj.a} {obj.b} {obj.nested.c.1} nv={nested_val}"
set counter = 5
set counter += 3
set counter *= 2
send "counter={counter}"
set txt = replace("hello world", "world", "мир")
set sub = substr("abcdef", 1, 3)
send "txt={txt} sub={sub}"
if x == 8 and counter == 16 { send "and ok" }
if x == 100 or counter == 16 { send "or ok" }
if not (x == 5) { send "not ok" }
if "b" in tags { send "in ok" }
if not "zzz" in tags { send "not in ok" }
set j = json("{\"title\": \"ok\", \"nums\": [3, 4]}")
set jt = j.title
set jn = j.nums.1
send "json title={jt} num={jn}"
set back = tojson(obj)
send "back={back}"
set n = number("42") + 1
send "n={n}"
set arr = [1, 2, 3]
set arr += [4]
if 3 in arr { send "arr has3" }
set r = round(3.14159, 2)
set mx = max(3, 7)
set mn = min(3, 7)
set rnd = random(1, 1)
send "round={r} max={mx} min={mn} rnd={rnd}"
'''


def test_vars_extended():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-vars-"))
    try:
        make_bot(tmp, "varbot", {"cmd": VARS_SCENE})
        engine = Engine(tmp)
        r = engine.process({"id": "v1", "bot": "varbot", "user": "u", "text": "/vars"})
        check("vars: нет ошибки", "error" not in r, str(r)[:300])
        texts = [a.get("text", "") for a in r.get("actions", []) if a.get("type") == "text"]
        expected = [
            "x=8 y=10 neg=-4",
            "name=АНЯ",
            "total=2.5 mod=1 mul=10",
            'tags=["a", "b", "c", "d"] len=4 first=a joined=a-b-c-d',
            "obj=1 two 20 nv=20",
            "counter=16",
            "txt=hello мир sub=bcd",
            "and ok",
            "or ok",
            "not ok",
            "in ok",
            "not in ok",
            "json title=ok num=4",
            'back={"a": 1, "b": "two", "nested": {"c": [10, 20, 30]}}',
            "n=43",
            "arr has3",
            "round=3.14 max=7 min=3 rnd=1",
        ]
        for i, exp in enumerate(expected):
            got = texts[i] if i < len(texts) else None
            check(f"vars[{i}]: {exp[:40]}", got == exp, f"got={got!r}")
        check("vars: всего строк", len(texts) == len(expected), str(len(texts)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class _ApiHandler(BaseHTTPRequestHandler):
    def _send(self, code, payload, ctype="application/json"):
        if isinstance(payload, (bytes, bytearray)):
            raw = bytes(payload)
        elif isinstance(payload, str):
            raw = payload.encode("utf-8")
        else:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        suffix = "; charset=utf-8" if ctype.startswith("application/json") or ctype.startswith("text/") else ""
        self.send_response(code)
        self.send_header("Content-Type", ctype + suffix)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Api", "yes")
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
        path = urllib.parse.urlparse(self.path).path
        hdrs = {k.lower(): v for k, v in self.headers.items()}
        if path == "/json":
            self._send(200, {"name": "Аня", "items": [{"id": 1}, {"id": 2}]})
        elif path == "/echo":
            try:
                parsed = json.loads(body) if body else None
            except ValueError:
                parsed = None
            self._send(200, {"method": self.command, "headers": hdrs, "body": body, "json": parsed})
        elif path == "/method":
            self._send(200, {"method": self.command})
        elif path == "/file":
            self._send(200, b"\x89PNG\r\n\x1a\nDATA", "application/octet-stream")
        elif path == "/text":
            self._send(200, "просто текст", "text/plain")
        else:
            self._send(404, {"error": "not found"})

    do_GET = _handle
    do_POST = _handle
    do_PUT = _handle
    do_PATCH = _handle
    do_DELETE = _handle

    def log_message(self, *args):
        pass


HTTP_SCENE = r'''option trigger = "/net"
http get "http://127.0.0.1:__PORT__/json" -> resp
send "name={resp.json.name} first={resp.json.items.0.id} status={resp.status} ok={resp.ok}"
http get "http://127.0.0.1:__PORT__/json" headers { "X-Key": "K-{user}" } -> rh
send "api={rh.headers.x-api} echo={rh.json.name}"
http post "http://127.0.0.1:__PORT__/echo" json { name: "Аня", values: [1, 2], nested: { ok: true } } headers { "X-Token": "abc {user}" } timeout 5 -> r2
send "method={r2.json.method} token={r2.json.headers.x-token} jname={r2.json.json.name} nval={r2.json.json.nested.ok}"
http put "http://127.0.0.1:__PORT__/method" body "x=1" -> r3
http patch "http://127.0.0.1:__PORT__/method" -> r4
http delete "http://127.0.0.1:__PORT__/method" -> r5
send "methods={r3.json.method}/{r4.json.method}/{r5.json.method}"
http get "http://127.0.0.1:__PORT__/file" save "assets/download.bin" -> rf
send "saved={rf.rel} status={rf.status}"
http get "http://127.0.0.1:__PORT__/notfound" -> rerr
send "err_ok={rerr.ok} err_status={rerr.status} err_msg={rerr.json.error}"
http get "http://127.0.0.1:__PORT__/text" -> rt
send "text={rt.body} json={rt.json}"
'''


def test_http_extended():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-http2-"))
    server = HTTPServer(("127.0.0.1", 0), _ApiHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        scene = HTTP_SCENE.replace("__PORT__", str(port))
        make_bot(tmp, "netbot", {"cmd": scene})
        engine = Engine(tmp)
        r = engine.process({"id": "h2", "bot": "netbot", "user": "u", "text": "/net"})
        check("http2: нет ошибки", "error" not in r, str(r)[:300])
        texts = [a.get("text", "") for a in r.get("actions", []) if a.get("type") == "text"]
        expected = [
            "name=Аня first=1 status=200 ok=true",
            "api=yes echo=Аня",
            "method=POST token=abc u jname=Аня nval=true",
            "methods=PUT/PATCH/DELETE",
            "saved=Scenes/cmd/assets/download.bin status=200",
            "err_ok=false err_status=404 err_msg=not found",
            "text=просто текст json=",
        ]
        for i, exp in enumerate(expected):
            got = texts[i] if i < len(texts) else None
            check(f"http2[{i}]: {exp[:45]}", got == exp, f"got={got!r}")
        downloaded = tmp / "bots" / "work" / "netbot" / "Scenes" / "cmd" / "assets" / "download.bin"
        check("http2: файл сохранён", downloaded.is_file() and downloaded.read_bytes().startswith(b"\x89PNG"))
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


def test_user_storage():
    import engine.installer as inst

    tmp = Path(tempfile.mkdtemp(prefix="awbs-users-")).resolve()
    try:
        zbytes = _make_bot_zip()
        original = inst.download_github_zip
        inst.download_github_zip = lambda url, **kw: zbytes
        try:
            info = inst.install_bot(tmp / "bots", "https://github.com/test/repo")
        finally:
            inst.download_github_zip = original
        check("users: папка бота создана при установке", (tmp / "users" / info["id"]).is_dir(), str(info))

        make_bot(tmp, "secondbot", {"cmd": 'option trigger = "/hi"\nset seen += 1\nsend "seen={seen}"\n'})
        make_bot(tmp, BOT, {"start": START_SCENE, "Привет": HELLO_SCENE, "random": FALLBACK_SCENE})
        engine = Engine(tmp)

        r = engine.process({"id": "u1", "bot": "secondbot", "user": 136, "text": "/hi"})
        check("users: ответ сценария", any(a.get("text") == "seen=1" for a in r.get("actions", [])), str(r)[:300])
        user_dir = tmp / "users" / "secondbot" / "136"
        data_file = user_dir / "data.json"
        check("users: папка пользователя 136", user_dir.is_dir(), str(user_dir))
        check("users: data.json создан", data_file.is_file(), str(data_file))
        check("users: assets создана", (user_dir / "assets").is_dir(), str(user_dir))
        raw = json.loads(data_file.read_text(encoding="utf-8")) if data_file.is_file() else {}
        check("users: data.json содержит vars и сообщение", raw.get("vars", {}).get("seen") == 1 and raw.get("messages") == 1 and str(raw.get("user")) == "136", str(raw)[:300])
        check("users: times.json создан", (user_dir / "times.json").is_file())
        check("users: times.json не дублирует vars", "vars" not in json.loads((user_dir / "times.json").read_text(encoding="utf-8")))
        check("users: data.json не содержит frames/pending", "frames" not in raw and "pending" not in raw, str(raw)[:200])

        r2 = engine.process({"id": "u2", "bot": "secondbot", "user": 136, "text": "/hi"})
        check("users: второй вызов подхватил данные", any(a.get("text") == "seen=2" for a in r2.get("actions", [])), str(r2)[:300])
        raw2 = json.loads(data_file.read_text(encoding="utf-8"))
        check("users: messages вырос до 2", raw2.get("messages") == 2 and raw2.get("vars", {}).get("seen") == 2, str(raw2)[:300])

        engine.process({"id": "u3", "bot": "secondbot", "user": 8479, "text": "/hi"})
        check("users: другой пользователь отдельно", (tmp / "users" / "secondbot" / "8479" / "data.json").is_file())
        check("users: независимость пользователей", json.loads((tmp / "users" / "secondbot" / "8479" / "data.json").read_text(encoding="utf-8")).get("vars", {}).get("seen") == 1)

        engine.process({"id": "u4", "bot": BOT, "user": 136, "text": "/start"})
        check("users: у другого бота своя папка", (tmp / "users" / BOT / "136" / "data.json").is_file())
        check("users: данные ботов не смешиваются", "last" not in json.loads((tmp / "users" / BOT / "136" / "data.json").read_text(encoding="utf-8")).get("vars", {}))

        engine.process({"id": "u5", "bot": "secondbot", "user": "../evil", "text": "/hi"})
        check("users: санитизация id", (tmp / "users" / "secondbot" / "_evil" / "data.json").is_file())
        check("users: выход из users заблокирован", not (tmp / "users" / "evil").exists())

        space = engine.users.space("secondbot", 136)
        check("users: assets перечисляются", isinstance(space.list_assets(), list))
        src = tmp / "incoming.txt"
        src.write_text("файл пользователя", encoding="utf-8")
        added = space.add_asset(src, "incoming.txt")
        check("users: add_asset кладёт файл в assets", added.is_file() and added.parent == user_dir / "assets" and added.read_text(encoding="utf-8") == "файл пользователя")
        added2 = space.add_asset(src, "incoming.txt")
        check("users: одинаковые имена не затираются", added2.name == "incoming-1.txt" and added.is_file())
        check("users: список assets содержит файлы", {p.name for p in space.list_assets()} == {"incoming.txt", "incoming-1.txt"})
        check("users: list_users / list_bot_folders", set(engine.users.list_bot_folders()) >= {BOT, "secondbot", info["id"]} and set(engine.users.list_users("secondbot")) >= {"136", "8479"})

        upload = tmp / "upload.txt"
        upload.write_text("привет из чата", encoding="utf-8")
        engine.process({"id": "u6", "bot": "secondbot", "user": 8479, "text": "/hi", "files": [str(upload)]})
        uploaded = tmp / "users" / "secondbot" / "8479" / "assets" / "upload.txt"
        check("users: файл из files запроса скопирован в assets", uploaded.is_file() and uploaded.read_text(encoding="utf-8") == "привет из чата", str(uploaded))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_times_json():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-times-")).resolve()
    try:
        bot_dir = make_bot(tmp, BOT, {"start": START_SCENE, "Привет": HELLO_SCENE, "random": FALLBACK_SCENE})
        assets = bot_dir / "Scenes" / "start" / "assets"
        assets.mkdir(parents=True, exist_ok=True)
        (assets / "hello.txt").write_text("hello", encoding="utf-8")
        engine = Engine(tmp)
        r1 = engine.process({"id": "t1", "bot": BOT, "user": 136, "text": "Привет"})
        user_dir = tmp / "users" / BOT / "136"
        times_file = user_dir / "times.json"
        data_file = user_dir / "data.json"
        check("times: вопрос-ответ — pending в ответе", bool(r1.get("state", {}).get("pending")), str(r1)[:300])
        times = json.loads(times_file.read_text(encoding="utf-8")) if times_file.is_file() else {}
        data = json.loads(data_file.read_text(encoding="utf-8")) if data_file.is_file() else {}
        check("times: pending сохранён в times.json", times.get("pending", {}).get("var") == "name", str(times)[:300])
        check("times: vars в data.json соответствуют ответу", data.get("vars") == r1.get("state", {}).get("vars"), str(data)[:300])
        check("times: в data.json нет pending", "pending" not in data and "frames" not in data, str(data)[:300])
        r2 = engine.process({"id": "t2", "bot": BOT, "user": 136, "text": "Иван"})
        texts = [a.get("text", "") for a in r2.get("actions", []) if a.get("type") == "text"]
        check("times: нет ошибки после ответа", "error" not in r2, str(r2.get("error"))[:200])
        check("times: ответ после вопроса подхвачен", any("Привет, Иван!" in t for t in texts), str(texts)[:300])
        times2 = json.loads(times_file.read_text(encoding="utf-8"))
        data2 = json.loads(data_file.read_text(encoding="utf-8"))
        check("times: pending очищен после ответа", times2.get("pending") is None, str(times2)[:200])
        check("times: vars и data в data.json после ответа", data2.get("vars", {}).get("name") == "Иван" and data2.get("data", {}).get("name") == "Иван", str(data2)[:300])
        check("times: в times.json нет vars", "vars" not in times2, str(times2)[:200])

        legacy_dir = tmp / "users" / BOT / "555"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "data.json").write_text(
            json.dumps({"user": "555", "bot": BOT, "messages": 1, "vars": {"visitor": "555"}, "data": {}, "frames": [], "pending": {"var": "name"}}),
            encoding="utf-8",
        )
        engine.process({"id": "t3", "bot": BOT, "user": 555, "text": "/start"})
        times_legacy = json.loads((legacy_dir / "times.json").read_text(encoding="utf-8"))
        data_legacy = json.loads((legacy_dir / "data.json").read_text(encoding="utf-8"))
        check("times: миграция pending из data.json", "pending" not in data_legacy and "frames" not in data_legacy and times_legacy.get("pending") is None, str(times_legacy)[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


ASSETS_SCENE = r'''option trigger = "/assets"
send "assets={user_dir.assets}"
http get "http://127.0.0.1:__PORT__/file" save "assets/from_net.bin" -> rf
send "asset={rf.asset} status={rf.status}"
send "files={user_files}"
'''


def test_user_assets_http():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-users-http-")).resolve()
    server = HTTPServer(("127.0.0.1", 0), _ApiHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        scene = ASSETS_SCENE.replace("__PORT__", str(port))
        make_bot(tmp, "assetbot", {"cmd": scene})
        engine = Engine(tmp)
        r = engine.process({"id": "a1", "bot": "assetbot", "user": 8479, "text": "/assets"})
        check("assets: нет ошибки", "error" not in r, str(r)[:300])
        texts = [a.get("text", "") for a in r.get("actions", []) if a.get("type") == "text"]
        user_assets = tmp / "users" / "assetbot" / "8479" / "assets"
        check("assets: путь user_dir.assets в сценарии", bool(texts) and texts[0] == f"assets={user_assets}", str(texts[:1]))
        saved = user_assets / "from_net.bin"
        check("assets: файл из сети попал в assets пользователя", saved.is_file() and saved.read_bytes().startswith(b"\x89PNG"), str(saved))
        check("assets: asset указан в ответе", texts and f"asset={saved}" in texts[1] and "status=200" in texts[1], str(texts[1:2]))
        check("assets: user_files показывает файл", len(texts) > 2 and "from_net.bin" in texts[2], str(texts[2:3]))
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


def _bot_zip(files: dict) -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, text in files.items():
            zf.writestr("repo-main/" + path, text)
    return buf.getvalue()


DONATE_SCENE = r'''option trigger = "/donate"
lib_
{
    button("pay")_
    {
        name("Оплатить")
        type(donate)
        amount(10)
        описание("Поблагодарить автора")
    }
}
send "Поддержи бота" with button("pay")
'''


def test_donate_and_sparks():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-donate-")).resolve()
    try:
        donbot = make_bot(tmp, "donbot", {"cmd": DONATE_SCENE})
        (donbot / "creator.txt").write_text("creator_001", encoding="utf-8")
        make_bot(tmp, "sparkbot", {"cmd": 'option trigger = "/bonus"\nsparks 15\nsend "начислено"\n'})
        engine = Engine(tmp)

        r1 = engine.process({"id": "d1", "bot": "donbot", "user": 42, "text": "/donate"})
        buttons = [a for a in r1.get("actions", []) if a.get("type") == "button"]
        check("donate: кнопка с kind=donate и amount=10", len(buttons) == 1 and buttons[0].get("kind") == "donate" and buttons[0].get("amount") == 10 and buttons[0].get("id") == "pay", str(r1)[:300])
        check("donate: описание кнопки (для окна подтверждения)", buttons and buttons[0].get("description") == "Поблагодарить автора", str(buttons)[:200])

        r2 = engine.process({"id": "d2", "bot": "donbot", "user": 42, "text": "pay"})
        donate_actions = [a for a in r2.get("actions", []) if a.get("type") == "donate"]
        check("donate: нажатие даёт запрос donate", len(donate_actions) == 1, str(r2)[:400])
        act = donate_actions[0] if donate_actions else {}
        check(
            "donate: поля запроса (amount, user, creator, bot, time)",
            act.get("amount") == 10 and act.get("button") == "pay" and act.get("user") == 42
            and act.get("creator") == "creator_001" and act.get("bot") == "donbot" and isinstance(act.get("time"), int),
            str(act),
        )
        check("donate: описание попадает в запрос", act.get("description") == "Поблагодарить автора", str(act)[:200])
        don_file = tmp / "users" / "donbot" / "42" / "donations.json"
        dj = json.loads(don_file.read_text(encoding="utf-8")) if don_file.is_file() else {}
        check("donate: donations.json создан с записью", don_file.is_file() and len(dj.get("donations", [])) == 1 and dj["donations"][0].get("amount") == 10 and dj["donations"][0].get("creator") == "creator_001", str(dj)[:300])
        check("donate: notify в ответе", isinstance(r2.get("notify"), list) and r2["notify"] and r2["notify"][0].get("type") == "donate", str(r2.get("notify"))[:200])
        engine.process({"id": "d3", "bot": "donbot", "user": 42, "text": "pay"})
        dj2 = json.loads(don_file.read_text(encoding="utf-8"))
        check("donate: повторное нажатие добавляет запись", len(dj2.get("donations", [])) == 2, str(dj2)[:200])

        rs = engine.process({"id": "s1", "bot": "sparkbot", "user": 42, "text": "/bonus"})
        sp = [a for a in rs.get("actions", []) if a.get("type") == "sparks"]
        check("sparks: действие sparks 15 в actions", len(sp) == 1 and sp[0].get("amount") == 15 and sp[0].get("user") == 42 and sp[0].get("bot") == "sparkbot", str(rs)[:300])
        sp_file = tmp / "users" / "sparkbot" / "42" / "donations.json"
        sj = json.loads(sp_file.read_text(encoding="utf-8")) if sp_file.is_file() else {}
        check("sparks: запись в donations.json (notifications)", any(n.get("type") == "sparks" and n.get("amount") == 15 for n in sj.get("notifications", [])), str(sj)[:300])
        check("sparks: notify в ответе", isinstance(rs.get("notify"), list) and any(n.get("type") == "sparks" for n in rs["notify"]), str(rs.get("notify"))[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


WORKER_MAIN = '''from helper import shout


def run(value):
    return shout(str(value)) + "!"
'''

WORKER_HELPER = '''def shout(text):
    return text.upper()
'''

WORKER_SCENE = r'''option trigger = "/call"
worker "привет" -> res
send "res={res}"
'''

WORKER_SANDBOX = r'''import os
import subprocess


def run(value):
    results = []
    try:
        f = open("hack.txt", "w", encoding="utf-8")
        f.write("x")
        f.close()
        results.append("write_allowed")
    except Exception:
        results.append("write_denied")
    try:
        f = open(r"C:\Windows\win.ini", "r", encoding="utf-8", errors="ignore")
        f.read(10)
        f.close()
        results.append("read_outside_allowed")
    except Exception:
        results.append("read_outside_denied")
    try:
        subprocess.run(["cmd", "/c", "echo", "hi"], capture_output=True)
        results.append("subprocess_allowed")
    except Exception:
        results.append("subprocess_denied")
    try:
        fd = os.open("hack2.txt", os.O_CREAT | os.O_WRONLY)
        os.close(fd)
        results.append("os_open_allowed")
    except Exception:
        results.append("os_open_denied")
    try:
        import io
        f = io.FileIO("hack3.txt", "w")
        f.close()
        results.append("fileio_allowed")
    except Exception:
        results.append("fileio_denied")
    try:
        os.listdir(r"C:\\")
        results.append("listdir_allowed")
    except Exception:
        results.append("listdir_denied")
    return results
'''

WORKER_NET = '''import urllib.request


def run(value):
    with urllib.request.urlopen(value, timeout=5) as resp:
        return resp.read().decode("utf-8")
'''


class _PingHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"pong"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_worker():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-worker-")).resolve()
    try:
        bot_dir = make_bot(tmp, "wbot", {"cmd": WORKER_SCENE})
        wdir = bot_dir / "worker"
        wdir.mkdir(parents=True)
        (wdir / "main.py").write_text(WORKER_MAIN, encoding="utf-8")
        (wdir / "helper.py").write_text(WORKER_HELPER, encoding="utf-8")
        engine = Engine(tmp)
        r = engine.process({"id": "w1", "bot": "wbot", "user": 1, "text": "/call"})
        texts = [a.get("text", "") for a in r.get("actions", []) if a.get("type") == "text"]
        check("worker: результат из нескольких файлов", "error" not in r and texts and texts[0] == "res=ПРИВЕТ!", str(r)[:300])

        bot2 = make_bot(tmp, "wsbot", {"cmd": 'option trigger = "/t"\nworker "x" -> res\nsend "res={res}"\n'})
        w2 = bot2 / "worker"
        w2.mkdir(parents=True)
        (w2 / "main.py").write_text(WORKER_SANDBOX, encoding="utf-8")
        r2 = engine.process({"id": "w2", "bot": "wsbot", "user": 1, "text": "/t"})
        texts2 = [a.get("text", "") for a in r2.get("actions", []) if a.get("type") == "text"]
        joined = texts2[0] if texts2 else ""
        check("worker: запись файлов запрещена", "write_denied" in joined and "write_allowed" not in joined, joined[:200])
        check("worker: чтение вне папки запрещено", "read_outside_denied" in joined and "read_outside_allowed" not in joined, joined[:200])
        check("worker: subprocess запрещён", "subprocess_denied" in joined and "subprocess_allowed" not in joined, joined[:200])
        check("worker: os.open запись запрещён", "os_open_denied" in joined and "os_open_allowed" not in joined, joined[:300])
        check("worker: io.FileIO запись запрещён", "fileio_denied" in joined and "fileio_allowed" not in joined, joined[:300])
        check("worker: os.listdir вне папки запрещён", "listdir_denied" in joined and "listdir_allowed" not in joined, joined[:300])

        server = HTTPServer(("127.0.0.1", 0), _PingHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            bot3 = make_bot(tmp, "wnetbot", {"cmd": 'option trigger = "/net"\nworker "__URL__" -> res\nsend "net={res}"\n'.replace("__URL__", f"http://127.0.0.1:{port}/ping")})
            w3 = bot3 / "worker"
            w3.mkdir(parents=True)
            (w3 / "main.py").write_text(WORKER_NET, encoding="utf-8")
            r3 = engine.process({"id": "w3", "bot": "wnetbot", "user": 1, "text": "/net"})
            texts3 = [a.get("text", "") for a in r3.get("actions", []) if a.get("type") == "text"]
            check("worker: сеть (urllib) работает в песочнице", "error" not in r3 and texts3 and texts3[0] == "net=pong", str(r3)[:300])
        finally:
            server.shutdown()
            server.server_close()

        bot4 = make_bot(tmp, "wbadbot", {"cmd": 'option trigger = "/t"\nworker "x" -> res\nsend "res={res}"\n'})
        w4 = bot4 / "worker"
        w4.mkdir(parents=True)
        (w4 / "main.py").write_text("def run(value):\n    return 1 / 0\n", encoding="utf-8")
        r4 = engine.process({"id": "w4", "bot": "wbadbot", "user": 1, "text": "/t"})
        check("worker: ошибка воркера попадает в error", "error" in r4 and "worker" in r4.get("error", ""), str(r4)[:300])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_blocked_import_and_verified():
    import engine.installer as inst

    tmp = Path(tempfile.mkdtemp(prefix="awbs-block-")).resolve()
    try:
        (tmp / "verified-developer.json").write_text(json.dumps({"developers": ["creator_ok"]}), encoding="utf-8")
        bots_root = tmp / "bots"

        def worker_files(creator):
            return {
                "profile/id.txt": "blockbot\n",
                "profile/name.txt": "Block Bot\n",
                "creator.txt": creator + "\n",
                "Scenes/cmd/scene_data.awbs": 'option trigger = "/hi"\nsend "hi"\n',
                "worker/main.py": 'def run(v):\n    return v\n',
            }

        info = inst.install_bot_from_zip(bots_root, _bot_zip(worker_files("creator_bad")), "https://github.com/test/blockbot")
        check("block: бот с воркером уходит в blocked", info.get("blocked") is True and "worker" in info.get("components", []), str(info))
        check("block: в work его нет", not (bots_root / "work" / "blockbot").exists())
        check("block: лежит в bots\\blocked", (bots_root / "blocked" / "blockbot" / "profile" / "id.txt").is_file())
        check("block: ссылка в importers", (bots_root / "importers" / "blockbot.txt").is_file())
        engine = Engine(tmp)
        r = engine.process({"id": "b1", "bot": "blockbot", "user": 1, "text": "/hi"})
        check("block: движок не запускает заблокированного", "error" in r and "заблокирован" in r.get("error", ""), str(r)[:200])
        check("block: список blocked в реестре", [b.id for b in engine.registry.list_blocked()] == ["blockbot"], str([b.id for b in engine.registry.list_blocked()]))

        info2 = inst.install_bot_from_zip(bots_root, _bot_zip(worker_files("creator_ok")), "https://github.com/test/blockbot", force=True)
        check("block: verified-разработчик ставится в work", info2.get("blocked") is False and (bots_root / "work" / "blockbot" / "profile" / "id.txt").is_file(), str(info2))
        check("block: копия из blocked убрана", not (bots_root / "blocked" / "blockbot").exists())

        z3 = _bot_zip({
            "profile/id.txt": "donbot2\n",
            "creator.txt": "creator_bad\n",
            "Scenes/cmd/scene_data.awbs": DONATE_SCENE,
        })
        info3 = inst.install_bot_from_zip(bots_root, z3, "https://github.com/test/donbot2")
        check("block: донат-кнопка тоже блокируется", info3.get("blocked") is True and "donate" in info3.get("components", []), str(info3))

        z4 = _bot_zip({
            "profile/id.txt": "donbot3\n",
            "creator.txt": "creator_ok\n",
            "Scenes/cmd/scene_data.awbs": DONATE_SCENE,
        })
        info4 = inst.install_bot_from_zip(bots_root, z4, "https://github.com/test/donbot3")
        check("block: verified с донатом ставится в work", info4.get("blocked") is False and (bots_root / "work" / "donbot3").is_dir() and "donate" in info4.get("components", []), str(info4))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


DESC_SCENE = r'''option trigger = "/desc"
lib_
{
    button("info")_
    {
        name("Подробнее")
        type(description)
        описание("Показать подробности?")
        confirm("Да, показать")
        scene("next")
    }
    button("ask")_
    {
        name("Удалить")
        type(описание)
        описание("Удалить запись?")
        confirm("Удалить")
        cancel("Отмена")
    }
}
send "Нажми кнопку" with button("info"), button("ask")
'''


def test_description_button():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-desc-")).resolve()
    try:
        make_bot(tmp, "desbot", {"cmd": DESC_SCENE, "next": 'option trigger = "/next"\nsend "подробности"\n'})
        engine = Engine(tmp)
        r1 = engine.process({"id": "x1", "bot": "desbot", "user": 7, "text": "/desc"})
        buttons = [a for a in r1.get("actions", []) if a.get("type") == "button"]
        b1 = buttons[0] if len(buttons) > 0 else {}
        b2 = buttons[1] if len(buttons) > 1 else {}
        check("desc: две кнопки", len(buttons) == 2, str(r1)[:300])
        check("desc: кнопка type=description", b1.get("kind") == "description" and b1.get("id") == "info" and b1.get("name") == "Подробнее", str(b1))
        check(
            "desc: описание/подтверждение в кнопке",
            b1.get("description") == "Показать подробности?" and b1.get("confirm") == "Да, показать"
            and b1.get("scene") == "next" and b1.get("cancel") == "Отмена",
            str(b1),
        )
        check(
            "desc: кириллический type(описание) и описание()",
            b2.get("kind") == "description" and b2.get("description") == "Удалить запись?"
            and b2.get("confirm") == "Удалить" and b2.get("cancel") == "Отмена",
            str(b2),
        )

        r2 = engine.process({"id": "x2", "bot": "desbot", "user": 7, "text": "info"})
        acts = r2.get("actions", [])
        conf = acts[0] if acts else {}
        check("desc: нажатие даёт confirm", len(acts) == 1 and conf.get("type") == "confirm", str(r2)[:400])
        check(
            "desc: поля confirm",
            conf.get("button") == "info" and conf.get("description") == "Показать подробности?"
            and conf.get("confirm") == "Да, показать" and conf.get("cancel") == "Отмена"
            and conf.get("scene") == "next" and conf.get("user") == 7 and conf.get("bot") == "desbot",
            str(conf),
        )
        r3 = engine.process({"id": "x3", "bot": "desbot", "user": 7, "text": "next"})
        texts3 = [a.get("text", "") for a in r3.get("actions", []) if a.get("type") == "text"]
        check("desc: после подтверждения scene работает", texts3 == ["подробности"], str(texts3))

        r4 = engine.process({"id": "x4", "bot": "desbot", "user": 7, "text": "ask"})
        conf2 = (r4.get("actions") or [{}])[0]
        check(
            "desc: confirm без scene",
            conf2.get("type") == "confirm" and conf2.get("description") == "Удалить запись?"
            and conf2.get("confirm") == "Удалить" and conf2.get("cancel") == "Отмена" and not conf2.get("scene"),
            str(conf2),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_worker_error_retry():
    tmp = Path(tempfile.mkdtemp(prefix="awbs-werr-")).resolve()
    try:
        bot_dir = make_bot(tmp, "werrbot", {"cmd": 'option trigger = "/err"\nworker "x" -> res\nsend "after {res}"\n'})
        wdir = bot_dir / "worker"
        wdir.mkdir(parents=True)
        (wdir / "main.py").write_text("def run(value):\n    raise RuntimeError('boom')\n", encoding="utf-8")
        engine = Engine(tmp)
        r1 = engine.process({"id": "we1", "bot": "werrbot", "user": 1, "text": "/err"})
        check("worker error: ошибка в ответе", "error" in r1, str(r1)[:200])
        r2 = engine.process({"id": "we2", "bot": "werrbot", "user": 1, "text": "/err"})
        check(
            "worker error: повтор снова вызывает воркер",
            "error" in r2 and not any(a.get("type") == "text" for a in r2.get("actions", [])),
            str(r2)[:200],
        )
        check("worker error: после ошибки frames сброшены", not r2.get("state", {}).get("frames"), str(r2.get("state"))[:200])
        (wdir / "main.py").write_text("def run(value):\n    return 'ok'\n", encoding="utf-8")
        r3 = engine.process({"id": "we3", "bot": "werrbot", "user": 1, "text": "/err"})
        texts3 = [a.get("text", "") for a in r3.get("actions", []) if a.get("type") == "text"]
        check("worker error: после починки воркера ответ", "error" not in r3 and texts3 == ["after ok"], str(r3)[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for test in (
        test_parser,
        test_start,
        test_ask_and_data,
        test_stateless,
        test_errors,
        test_fallback,
        test_http_and_conditions,
        test_vars_extended,
        test_http_extended,
        test_user_storage,
        test_times_json,
        test_user_assets_http,
        test_donate_and_sparks,
        test_description_button,
        test_worker,
        test_worker_error_retry,
        test_blocked_import_and_verified,
        test_cli,
        test_user_id_echo,
        test_cli_bot_url,
        test_installer_parse,
        test_install_from_zip,
    ):
        print(f"== {test.__name__}")
        test()
    if FAILED:
        print(f"\nПРОВАЛЕНО: {len(FAILED)}")
        for name in FAILED:
            print(" -", name)
        raise SystemExit(1)
    print("\nВсе тесты прошли")
