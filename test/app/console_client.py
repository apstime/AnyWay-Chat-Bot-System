from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from client_core import TestCore

KNOWN_COMMANDS = {
    "/bots", "/bot", "/user", "/file", "/files", "/clear",
    "/press", "/reset", "/help", "/exit",
}

HELP = """Команды:
  /bots            — список ботов
  /bot <id>        — выбрать бота
  /user <id>       — выбрать пользователя
  /file <путь>     — прикрепить файл к следующему сообщению
  /files           — показать прикреплённые файлы
  /clear           — очистить прикреплённые файлы
  /press <N>       — нажать кнопку N из последнего ответа
  /reset           — сбросить сессию пользователя
  /help            — эта справка
  /exit            — выход
Текст без «/» отправляется боту как сообщение."""


class ConsoleClient:
    def __init__(self, core: TestCore | None = None, out=None):
        self.core = core or TestCore()
        self.out = out or (lambda *a: print(*a))
        self.ask = input
        self.bot_id = ""
        self.user = "tester"
        self.files: list[str] = []
        self.buttons: list[dict] = []
        bots = self.core.bots()
        if bots:
            self.bot_id = bots[0].id

    def _p(self, *args):
        self.out(" ".join(str(a) for a in args))

    def show_response(self, response: dict):
        actions = response.get("actions") or []
        self.buttons = []
        for action in actions:
            kind = action.get("type")
            if kind == "text":
                self._p("Бот: " + str(action.get("text", "")))
            elif kind == "file":
                rel = action.get("rel") or action.get("path")
                self._p(f"  [файл] {rel} ({action.get('path')})")
            elif kind == "button":
                self.buttons.append(action)
                self._p(f"  [{len(self.buttons)}] кнопка: {self.core.describe_button(action)}")
            elif kind == "confirm":
                self._p(f"  [подтверждение] {action.get('name') or action.get('id')}: {action.get('description') or action.get('text') or ''}")
                if action.get("scene"):
                    self._p(f"  (после подтверждения — команда: {action.get('scene')})")
            elif kind == "donate":
                self._p(f"  [донат] {action.get('amount')} — {action.get('name') or action.get('button') or ''} (создатель: {action.get('creator')})")
            elif kind == "sparks":
                self._p(f"  [спарки] +{action.get('amount')}")
            else:
                self._p(f"  [{kind}] {action}")
        if response.get("error"):
            self._p("Ошибка: " + str(response["error"]))
        self._p("  (id ответа: " + str(response.get("id")) + ")")

    def send_text(self, text: str, files=None):
        text = (text or "").strip()
        files = list(self.files if files is None else files)
        self._p("Вы: " + (text or "(файл)"))
        response = self.core.send(self.bot_id, self.user, text, files)
        self.files = []
        self.show_response(response)
        return response

    def press(self, number):
        try:
            n = int(str(number).strip())
        except ValueError:
            self._p("Нужен номер кнопки: /press 1")
            return None
        if not (1 <= n <= len(self.buttons)):
            self._p(f"Нет кнопки {n}. Доступно кнопок: {len(self.buttons)}")
            return None
        action = self.buttons[n - 1]
        kind = action.get("kind")
        if kind == "opensite":
            url = action.get("url", "")
            self._p(f"Кнопка «{action.get('name') or action.get('id')}» — ссылка: {url}")
            return None
        if kind == "donate":
            name = action.get("name") or "Оплата"
            desc = action.get("description") or action.get("text") or ""
            amount = action.get("amount", 0)
            prompt = f"  [донат] {name}: {desc} — {amount}. Подтвердить оплату? (y/n): "
            try:
                answer = self.ask(prompt)
            except (EOFError, KeyboardInterrupt):
                answer = ""
            if str(answer).strip().lower() not in ("y", "yes", "д", "да"):
                self._p("  Оплата отменена")
                return None
        command = self.core.button_command(action)
        if command:
            return self.send_text(str(command))
        self._p("У кнопки нет действия")
        return None

    def handle_command(self, line: str) -> bool:
        parts = line.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        if cmd == "/exit":
            return False
        if cmd == "/help":
            self._p(HELP)
            return True
        if cmd == "/bots":
            bots = self.core.bots()
            if not bots:
                self._p("Боты не найдены в Chat Bot Engine\\bots")
            for bot in bots:
                self._p(f"  {bot.id} — {bot.name}")
            return True
        if cmd == "/bot":
            bot = self.core.get_bot(arg)
            if bot is None:
                self._p(f"Бот {arg!r} не найден")
            else:
                self.bot_id = bot.id
                self.files = []
                self.buttons = []
                self._p(f"Бот: {bot.name} ({bot.id})")
            return True
        if cmd == "/user":
            if arg:
                self.user = arg
            self._p(f"Пользователь: {self.user}")
            return True
        if cmd == "/file":
            if not arg:
                self._p("Укажите путь: /file D:\\file.txt")
                return True
            p = arg.strip('"').strip("'")
            path = Path(p)
            if not path.is_file():
                self._p(f"Файл не найден: {p}")
                return True
            self.files.append(str(path.resolve()))
            self._p("Прикреплено: " + str(path.resolve()))
            return True
        if cmd == "/files":
            if not self.files:
                self._p("Прикреплённых файлов нет")
            for f in self.files:
                self._p("  " + f)
            return True
        if cmd == "/clear":
            self.files = []
            self._p("Прикреплённые файлы очищены")
            return True
        if cmd == "/press":
            self.press(arg)
            return True
        if cmd == "/reset":
            self.core.reset(self.bot_id, self.user)
            self.buttons = []
            self.files = []
            self._p(f"Сессия {self.bot_id}|{self.user} сброшена")
            return True
        self._p(f"Неизвестная команда {cmd}. /help — справка")
        return True

    def run(self, stream=None) -> int:
        stream = stream or sys.stdin
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
        self._p(f"AnyWay Chat Bot System — консольный тест. Бот: {self.bot_id or 'не найден'}, пользователь: {self.user}")
        self._p("/help — команды, /exit — выход")
        while True:
            try:
                if stream is sys.stdin:
                    line = input("Вы> ")
                else:
                    line = stream.readline()
                    if line == "":
                        break
                    line = line.rstrip("\n")
            except (EOFError, KeyboardInterrupt):
                break
            line = line.strip()
            if not line:
                continue
            if line.startswith("/") and line.split(maxsplit=1)[0].lower() in KNOWN_COMMANDS:
                if not self.handle_command(line):
                    break
            else:
                self.send_text(line)
        return 0


if __name__ == "__main__":
    raise SystemExit(ConsoleClient().run())
