from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_DIR = HERE.parent / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
BOT = "official test"
FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = ""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILED.append(name)


def make_engine_root(tmp: Path) -> Path:
    from client_core import DEFAULT_ENGINE_DIR

    root = tmp / "engine"
    shutil.copytree(DEFAULT_ENGINE_DIR / "bots", root / "bots", ignore=shutil.ignore_patterns(".git", "__pycache__"))
    return root


def make_core():
    if str(APP_DIR) not in sys.path:
        sys.path.insert(0, str(APP_DIR))
    from client_core import TestCore

    tmp = Path(tempfile.mkdtemp(prefix="awbs-ui-")).resolve()
    return TestCore(engine_dir=make_engine_root(tmp)), tmp


def test_core_and_console_logic():
    from console_client import ConsoleClient

    core, tmp = make_core()
    try:
        out: list[str] = []
        client = ConsoleClient(core=core, out=lambda *a: out.append(" ".join(str(x) for x in a)))
        check("core: бот найден", any(b.id == BOT for b in core.bots()), str([b.id for b in core.bots()]))
        client.bot_id = BOT
        client.user = "console-test"

        r = client.send_text("/start")
        text = "\n".join(out)
        check("console: id в ответе", r.get("id") == r.get("id") and "id ответа" in text, text[:200])
        check("console: эхо user в ответе", r.get("user") == "console-test", str(r)[:200])
        check("console: приветствие", "Привет, console-test!" in text, text[:300])
        check("console: файл", "hello.txt" in text and "[файл]" in text, text[:400])
        check("console: кнопки", "Привет" in text and "Перейти" in text and "кнопка" in text, text[:400])
        check("console: 4 кнопки", len(client.buttons) == 4, str(len(client.buttons)))

        out.clear()
        client.press("1")
        text = "\n".join(out)
        check("console: кнопка Привет -> ask", "Как тебя зовут?" in text, text[:300])

        out.clear()
        r = client.send_text("Иван")
        text = "\n".join(out)
        check("console: ответ после ask", "Привет, Иван!" in text, text[:300])
        check("console: имя в data после goto", "представлялся: Иван" in text, text[:400])

        out.clear()
        client.press("2")
        text = "\n".join(out)
        check("console: кнопка info -> confirm", "Показать подробности?" in text and "подтверждение" in text, text[:300])

        out.clear()
        client.send_text("/start")
        out.clear()
        client.press("4")
        text = "\n".join(out)
        check("console: opensite выводит ссылку", "https://disk.yandex.ru/" in text, text[:200])

        out.clear()
        client.handle_command("/reset")
        out.clear()
        client.send_text("/start")
        text = "\n".join(out)
        check("console: reset очищает data", "представлялся" not in text, text[:300])

        out.clear()
        prompts: list[str] = []
        client.ask = lambda prompt: prompts.append(prompt) or "n"
        client.press("3")
        text = "\n".join(out)
        check("console: донат отменён", "Оплата отменена" in text and "[донат]" not in text, text[:300])
        check("console: в запросе доната описание и сумма", any("Поблагодарить автора" in p and "10" in p for p in prompts), str(prompts[:1]))

        out.clear()
        prompts.clear()
        client.ask = lambda prompt: prompts.append(prompt) or "y"
        client.press("3")
        text = "\n".join(out)
        check("console: донат подтверждён", "[донат] 10" in text and "Оплатить" in text, text[:300])
        don_file = tmp / "engine" / "users" / BOT / "console-test" / "donations.json"
        donations = json.loads(don_file.read_text(encoding="utf-8")).get("donations", []) if don_file.is_file() else []
        check("console: донат записан один раз", len(donations) == 1, str(donations)[:300])

        out.clear()
        client.handle_command("/file C:\\no\\such\\file.txt")
        client.handle_command("/bot no-such-bot")
        text = "\n".join(out)
        check("console: ошибки файла и бота", "не найден" in text, text[:300])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_console_subprocess():
    script = APP_DIR / "console_client.py"
    commands = "/user subtest\n/reset\n/start\n/press 1\nИван\n/press 2\n/exit\n"
    tmp = Path(tempfile.mkdtemp(prefix="awbs-ui-cmd-")).resolve()
    root = make_engine_root(tmp)
    env = dict(**__import__("os").environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["AWBS_ENGINE_ROOT"] = str(root)
    try:
        proc = subprocess.run(
            [sys.executable, str(script)],
            input=commands,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            env=env,
        )
        out = proc.stdout or ""
        check("subprocess: код выхода 0", proc.returncode == 0, (proc.stderr or "")[-400:])
        check("subprocess: /start", "Привет, subtest!" in out, out[:300])
        check("subprocess: /press 1 -> ask", "Как тебя зовут?" in out, out[-400:])
        check("subprocess: ответ Иван", "Привет, Иван!" in out, out[-400:])
        check("subprocess: opensite", "https://disk.yandex.ru/" in out, out[-200:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_gui():
    try:
        import tkinter as tk
    except Exception as exc:
        print(f"  skip GUI: tkinter недоступен ({exc})")
        return
    try:
        import test_client as tc_module
        from test_client import TestApp
    except Exception as exc:
        check("gui: импорт", False, str(exc))
        return
    core, tmp = make_core()
    root = None
    try:
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError as exc:
            print(f"  skip GUI: нет дисплея ({exc})")
            return
        app = TestApp(root, core=core)
        root.update_idletasks()
        app.user_var.set("gui-test")

        app.send_text("/start")
        root.update()
        chat = app.chat.get("1.0", "end")
        check("gui: приветствие", "Привет, gui-test!" in chat, chat[:200])
        check("gui: файл в чате", "hello.txt" in chat, chat[:300])
        labels = []
        for child in app.buttons_frame.winfo_children():
            try:
                labels.append(child.cget("text"))
            except Exception:
                pass
        check("gui: кнопки", "Привет" in labels and "Перейти" in labels, str(labels))

        app._press_button(app.buttons[0])
        root.update()
        chat = app.chat.get("1.0", "end")
        check("gui: кнопка Привет -> ask", "Как тебя зовут?" in chat, chat[-200:])

        app.send_text("Иван")
        root.update()
        chat = app.chat.get("1.0", "end")
        check("gui: ответ после ask", "Привет, Иван!" in chat, chat[-200:])
        check("gui: имя в data", "представлялся: Иван" in chat, chat[-300:])

        app._on_reset()
        root.update()
        app.send_text("/start")
        root.update()
        chat = app.chat.get("1.0", "end")
        check("gui: reset", "представлялся" not in chat, chat[:300])

        calls: list[dict] = []
        original_ask = tc_module.ask_confirm

        def deny(parent, action):
            calls.append(action)
            return False

        def allow(parent, action):
            calls.append(action)
            return True

        try:
            tc_module.ask_confirm = deny
            app._press_button(app.buttons[2])
            root.update()
            chat = app.chat.get("1.0", "end")
            check("gui: донат отменён без отправки", "[донат]" not in chat, chat[-200:])
            check(
                "gui: окно доната с описанием и суммой",
                bool(calls) and "Поблагодарить автора" in str(calls[0].get("description")) and "10" in str(calls[0].get("description")),
                str(calls[:1]),
            )

            tc_module.ask_confirm = allow
            app._press_button(app.buttons[2])
            root.update()
            chat = app.chat.get("1.0", "end")
            check("gui: донат подтверждён", "[донат] 10" in chat, chat[-200:])
            don_file = tmp / "engine" / "users" / BOT / "gui-test" / "donations.json"
            donations = json.loads(don_file.read_text(encoding="utf-8")).get("donations", []) if don_file.is_file() else []
            check("gui: донат записан один раз", len(donations) == 1, str(donations)[:300])
        finally:
            tc_module.ask_confirm = original_ask
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for test in (test_core_and_console_logic, test_console_subprocess, test_gui):
        print(f"== {test.__name__}")
        test()
    if FAILED:
        print(f"\nПРОВАЛЕНО: {len(FAILED)}")
        for name in FAILED:
            print(" -", name)
        raise SystemExit(1)
    print("\nВсе тесты интерфейса прошли")
