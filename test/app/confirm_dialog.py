from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class ConfirmDialog(tk.Toplevel):
    def __init__(self, parent, title: str, message: str, confirm_text: str = "Подтвердить", cancel_text: str = "Отмена"):
        super().__init__(parent)
        self.result = False
        self.title(title or "Подтверждение")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())
        self.bind("<Return>", lambda _e: self._ok())

        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)

        ttk.Label(body, text=title or "Подтверждение", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(body, text=message or "", wraplength=420, justify="left").pack(anchor="w", pady=(8, 16))

        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text=confirm_text or "Подтвердить", command=self._ok).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text=cancel_text or "Отмена", command=self._cancel).pack(side="right")

        self.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.winfo_height()) // 2)
        self.geometry(f"+{x}+{y}")
        self.focus_force()

    def _ok(self):
        self.result = True
        self.destroy()

    def _cancel(self):
        self.result = False
        self.destroy()


def ask_confirm(parent, action: dict) -> bool:
    title = action.get("name") or "Подтверждение"
    message = action.get("description") or action.get("text") or title
    confirm_text = action.get("confirm") or "Подтвердить"
    cancel_text = action.get("cancel") or "Отмена"
    dialog = ConfirmDialog(parent, title, message, confirm_text, cancel_text)
    parent.wait_window(dialog)
    return dialog.result
