from __future__ import annotations

import os
import sys
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from client_core import TestCore
from confirm_dialog import ask_confirm

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except Exception as exc:
    print("tkinter недоступен: " + str(exc))
    print("Используйте консольную версию: py console_client.py")
    raise SystemExit(1)


def open_path(path: str | Path):
    p = Path(path)
    if not p.exists():
        return False
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))
        else:
            webbrowser.open(p.resolve().as_uri())
        return True
    except Exception:
        return False


class TestApp:
    def __init__(self, root: tk.Tk, core: TestCore | None = None):
        self.root = root
        self.core = core or TestCore()
        self.bots = []
        self.bot_by_label = {}
        self.files: list[str] = []
        self.buttons: list[dict] = []
        self._link_counter = 0

        root.title("AnyWay Chat Bot System — тест бота")
        root.geometry("880x660")
        root.minsize(640, 460)

        self._build()
        self._load_bots()

    def _build(self):
        root = self.root

        top = ttk.Frame(root, padding=(10, 8, 10, 4))
        top.pack(fill="x")
        ttk.Label(top, text="Бот:").pack(side="left")
        self.bot_var = tk.StringVar()
        self.bot_box = ttk.Combobox(top, textvariable=self.bot_var, state="readonly", width=30)
        self.bot_box.pack(side="left", padx=(4, 12))
        self.bot_box.bind("<<ComboboxSelected>>", lambda _e: self._on_bot_change())

        ttk.Label(top, text="Пользователь:").pack(side="left")
        self.user_var = tk.StringVar(value="tester")
        ttk.Entry(top, textvariable=self.user_var, width=16).pack(side="left", padx=(4, 12))

        ttk.Button(top, text="Сбросить сессию", command=self._on_reset).pack(side="left")
        self.miniapp_btn = ttk.Button(top, text="Mini app", command=self._open_miniapp, state="disabled")
        self.miniapp_btn.pack(side="left", padx=(8, 0))

        self.scenes_frame = ttk.Frame(root, padding=(10, 0, 10, 4))
        self.scenes_frame.pack(fill="x")

        chat_wrap = ttk.Frame(root, padding=(10, 4))
        chat_wrap.pack(fill="both", expand=True)
        self.chat = tk.Text(
            chat_wrap,
            wrap="word",
            state="disabled",
            padx=10,
            pady=8,
            font=("Segoe UI", 10),
            bg="#f7f9fc",
            relief="flat",
            borderwidth=0,
        )
        scroll = ttk.Scrollbar(chat_wrap, orient="vertical", command=self.chat.yview)
        self.chat.configure(yscrollcommand=scroll.set)
        self.chat.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.chat.tag_configure("user", justify="right", foreground="#0b57d0")
        self.chat.tag_configure("bot", foreground="#111827")
        self.chat.tag_configure("meta", foreground="#6b7280", font=("Segoe UI", 8))
        self.chat.tag_configure("error", foreground="#b91c1c")
        self.chat.tag_configure("system", foreground="#047857")

        self.buttons_frame = ttk.Frame(root, padding=(10, 2, 10, 2))
        self.buttons_frame.pack(fill="x")

        attach_row = ttk.Frame(root, padding=(10, 2))
        attach_row.pack(fill="x")
        self.attach_label = ttk.Label(attach_row, text="Файлы не прикреплены", foreground="#6b7280")
        self.attach_label.pack(side="left")
        ttk.Button(attach_row, text="Очистить", command=self._clear_files).pack(side="right")

        bottom = ttk.Frame(root, padding=(10, 6, 10, 10))
        bottom.pack(fill="x")
        ttk.Button(bottom, text="Файл…", command=self._pick_files).pack(side="left")
        self.entry = ttk.Entry(bottom, font=("Segoe UI", 10))
        self.entry.pack(side="left", fill="x", expand=True, padx=8)
        self.entry.bind("<Return>", lambda _e: self._on_send())
        ttk.Button(bottom, text="Отправить", command=self._on_send).pack(side="left")

    def _load_bots(self):
        self.bots = self.core.bots()
        labels = []
        self.bot_by_label = {}
        for bot in self.bots:
            label = f"{bot.name} ({bot.id})"
            labels.append(label)
            self.bot_by_label[label] = bot
        self.bot_box["values"] = labels
        if labels:
            self.bot_box.current(0)
            self._on_bot_change()
        else:
            self._append("Боты не найдены в Chat Bot Engine\\bots", "error")

    def _current_bot(self):
        return self.bot_by_label.get(self.bot_var.get())

    def _on_bot_change(self):
        for child in self.scenes_frame.winfo_children():
            child.destroy()
        bot = self._current_bot()
        if bot is None:
            self.miniapp_btn.configure(state="disabled")
            return
        self.miniapp_btn.configure(state="normal" if bot.has_mini_app else "disabled")
        for scenario in bot.load_scenarios():
            text = scenario.trigger + (" (ошибка)" if scenario.error else "")
            btn = ttk.Button(
                self.scenes_frame,
                text=text,
                command=lambda trigger=scenario.trigger: self.send_text(trigger),
            )
            btn.pack(side="left", padx=(0, 6), pady=2)

    def _open_miniapp(self):
        bot = self._current_bot()
        if bot is None or not bot.has_mini_app:
            return
        index = bot.mini_app_dir / "index.html"
        if index.is_file():
            webbrowser.open(index.resolve().as_uri())

    def _append(self, text: str, tag: str = "bot"):
        self.chat.configure(state="normal")
        self.chat.insert(tk.END, text + "\n", tag)
        self.chat.configure(state="disabled")
        self.chat.see(tk.END)

    def _append_file(self, action: dict):
        rel = action.get("rel") or action.get("path") or ""
        path = action.get("path") or ""
        name = rel.split("/")[-1] if rel else Path(path).name
        self._link_counter += 1
        link_tag = f"filelink_{self._link_counter}"
        self.chat.configure(state="normal")
        self.chat.insert(tk.END, "Бот: 📎 ", "bot")
        self.chat.insert(tk.END, f"{name} — открыть", ("bot", link_tag))
        self.chat.insert(tk.END, "\n", "bot")
        self.chat.tag_configure(link_tag, foreground="#2563eb", underline=True)
        self.chat.tag_bind(link_tag, "<Button-1>", lambda _e, p=path: open_path(p))
        self.chat.tag_bind(link_tag, "<Enter>", lambda _e: self.chat.configure(cursor="hand2"))
        self.chat.tag_bind(link_tag, "<Leave>", lambda _e: self.chat.configure(cursor=""))
        self.chat.configure(state="disabled")
        self.chat.see(tk.END)

    def _clear_buttons(self):
        self.buttons = []
        for child in self.buttons_frame.winfo_children():
            child.destroy()

    def _show_response(self, response: dict):
        self._clear_buttons()
        for action in response.get("actions") or []:
            kind = action.get("type")
            if kind == "text":
                self._append("Бот: " + str(action.get("text", "")), "bot")
            elif kind == "file":
                self._append_file(action)
            elif kind == "button":
                self.buttons.append(action)
                label = action.get("name") or action.get("id") or "Кнопка"
                btn = ttk.Button(
                    self.buttons_frame,
                    text=label,
                    command=lambda a=action: self._press_button(a),
                )
                btn.pack(side="left", padx=(0, 6), pady=2)
            elif kind == "confirm":
                if ask_confirm(self.root, action):
                    scene = action.get("scene")
                    if scene:
                        self.send_text(str(scene))
            elif kind == "donate":
                self._append("Бот: [донат] " + str(action.get("amount", 0)) + " — " + str(action.get("name") or action.get("button") or ""), "bot")
            elif kind == "sparks":
                self._append("Бот: [спарки] +" + str(action.get("amount", 0)), "bot")
            else:
                self._append(f"Бот: [{kind}] {action}", "meta")
        if response.get("error"):
            self._append("Ошибка: " + str(response["error"]), "error")
        if response.get("id") is not None:
            self._append("id: " + str(response.get("id")), "meta")

    def send_text(self, text: str, files=None):
        text = (text or "").strip()
        files = list(self.files if files is None else files)
        if not text and not files:
            return None
        bot = self._current_bot()
        if bot is None:
            self._append("Ошибка: нет доступных ботов", "error")
            return None
        user = (self.user_var.get() or "").strip() or "tester"
        self._append("Вы: " + (text or "(файл)"), "user")
        if files:
            names = ", ".join(Path(f).name for f in files)
            self._append("  Прикреплено: " + names, "meta")
        self.files = []
        self._update_attach_label()
        response = self.core.send(bot.id, user, text, files, prefix="gui")
        self._show_response(response)
        return response

    def _press_button(self, action: dict):
        kind = action.get("kind")
        if kind == "opensite":
            url = action.get("url")
            if url:
                webbrowser.open(url)
            return None
        if kind == "donate":
            name = action.get("name") or "Оплата"
            desc = str(action.get("description") or action.get("text") or "")
            amount = action.get("amount", 0)
            message = (desc + "\n\n" if desc else "") + "Оплатить " + str(amount) + "?"
            if not ask_confirm(self.root, {
                "name": name,
                "description": message,
                "confirm": action.get("confirm") or "Оплатить",
                "cancel": action.get("cancel") or "Отмена",
            }):
                return None
        command = self.core.button_command(action)
        if command:
            return self.send_text(str(command))
        return None

    def _on_send(self):
        text = self.entry.get().strip()
        if not text and not self.files:
            return "break"
        self.entry.delete(0, tk.END)
        self.send_text(text)
        return "break"

    def _on_reset(self):
        bot = self._current_bot()
        user = (self.user_var.get() or "").strip() or "tester"
        if bot is not None:
            self.core.reset(bot.id, user)
        self._clear_buttons()
        self.files = []
        self._update_attach_label()
        self.chat.configure(state="normal")
        self.chat.delete("1.0", tk.END)
        self.chat.configure(state="disabled")
        self._append(f"Сессия {bot.id if bot else ''}|{user} сброшена. Отправьте команду, например /start.", "system")

    def _pick_files(self):
        paths = filedialog.askopenfilenames(title="Прикрепить файлы")
        if paths:
            self.files = list(paths)
            self._update_attach_label()

    def _clear_files(self):
        self.files = []
        self._update_attach_label()

    def _update_attach_label(self):
        if not self.files:
            self.attach_label.configure(text="Файлы не прикреплены")
        else:
            names = ", ".join(Path(f).name for f in self.files)
            self.attach_label.configure(text="Прикреплено: " + names)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    root = tk.Tk()
    app = TestApp(root)
    root.entry = app.entry
    app.entry.focus_set()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
