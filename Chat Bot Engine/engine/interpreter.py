from __future__ import annotations

import json
import random
import re
import time
from pathlib import Path

from .net import http_request
from .parser import AwbsSyntaxError
from .worker import WorkerError, run_worker

__all__ = ["Runtime", "AwbsRuntimeError"]

PLACEHOLDER_RE = re.compile(r"\{([\w][\w.\-]*)\}")
_MISSING = object()


class AwbsRuntimeError(Exception):
    pass


class Runtime:
    def __init__(self, engine, bot, state: dict, request: dict, user_space=None):
        self.engine = engine
        self.bot = bot
        self.state = state
        self.request = request
        self.actions: list[dict] = []
        self.notify: list[dict] = []
        self.user_space = user_space

        self.vars: dict = state.setdefault("vars", {})
        self.data: dict = state.setdefault("data", {})
        self.frames: list = state.setdefault("frames", [])
        self.pending = state.get("pending")

        self.bot_info = {
            "id": bot.id,
            "name": bot.name,
            "folder": bot.path.name,
            "path": str(bot.path),
            "mini_app": str(bot.mini_app_dir) if bot.has_mini_app else "",
        }
        self.user_info = {
            "assets": str(user_space.assets_dir) if user_space is not None else "",
            "dir": str(user_space.dir) if user_space is not None else "",
        }
        self.assets = self.user_info["assets"]

    def _frame_is_fallback(self) -> bool:
        return bool(self.frames) and bool(self.frames[-1].get("fallback"))

    def lookup(self, name: str):
        parts = [p for p in name.strip().split(".") if p != ""]
        if not parts:
            return _MISSING
        root, rest = parts[0], parts[1:]

        if root in ("data",):
            val, remaining = self.data, rest
        elif root in ("vars", "var"):
            val, remaining = self.vars, rest
        elif root in ("ChatBot", "chatbot", "request", "input", "main"):
            val, remaining = self.request, rest
        elif root == "bot":
            val, remaining = self.bot_info, rest
        elif root == "message":
            val, remaining = {
                "fallback": 1 if self._frame_is_fallback() else 0,
                "text": self.to_text(self.request.get("text") or ""),
            }, rest
        elif root == "user_dir":
            val, remaining = {"assets": self.assets, "dir": self.user_info["dir"]}, rest
        elif root == "user_assets":
            val, remaining = self.assets, rest
        elif root == "user_files":
            files = [str(p) for p in self.user_space.list_assets()] if self.user_space is not None else []
            val, remaining = files, rest
        else:
            val = _MISSING
            if root in self.vars:
                val = self.vars[root]
            elif root in self.request:
                val = self.request[root]
            elif root in self.data:
                val = self.data[root]
            elif root in self.bot_info:
                val = self.bot_info[root]
            if val is _MISSING:
                return _MISSING
            remaining = rest

        for key in remaining:
            if isinstance(val, dict) and key in val:
                val = val[key]
            elif isinstance(val, list) and key.lstrip("-").isdigit():
                index = int(key)
                if -len(val) <= index < len(val):
                    val = val[index]
                else:
                    return _MISSING
            else:
                return _MISSING
        return val

    def to_text(self, value) -> str:
        if value is _MISSING or value is None:
            return ""
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return str(value)

    def subst(self, text: str) -> str:
        if "{" not in text:
            return text

        def repl(m: re.Match) -> str:
            val = self.lookup(m.group(1))
            if val is _MISSING:
                return ""
            return self.to_text(val)

        return PLACEHOLDER_RE.sub(repl, text)

    def eval(self, expr: dict, scenario=None):
        t = expr["t"]
        if t == "str":
            return self.subst(expr["v"])
        if t == "num":
            return expr["v"]
        if t == "var":
            val = self.lookup(expr["name"])
            if val is _MISSING:
                if "." not in expr["name"]:
                    return expr["name"]
                return None
            return val
        if t == "list":
            return [self.eval(item, scenario) for item in expr["items"]]
        if t == "dict":
            return {key: self.eval(value, scenario) for key, value in expr["items"]}
        if t == "un":
            if expr["op"] == "not":
                return not self.truthy(self.eval(expr["operand"], scenario))
            if expr["op"] == "-":
                return -self._number(self.eval(expr["operand"], scenario), "-")
            raise AwbsRuntimeError(f"неизвестный оператор {expr['op']!r}")
        if t == "bin":
            return self.eval_bin(expr, scenario)
        if t == "call":
            args = [self.eval(arg, scenario) for arg in expr["args"]]
            return self.call_builtin(expr["name"], args)
        raise AwbsRuntimeError(f"неизвестное выражение {t!r}")

    @staticmethod
    def _is_number(value) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    def _number(self, value, op: str = ""):
        if self._is_number(value):
            return value
        text = self.to_text(value).strip()
        try:
            return int(text)
        except ValueError:
            pass
        try:
            return float(text)
        except ValueError:
            raise AwbsRuntimeError(f"операция {op!r}: не число: {self.to_text(value)!r}")

    def truthy(self, value) -> bool:
        if value is _MISSING or value is None:
            return False
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        if isinstance(value, (str, list, dict, tuple)):
            return len(value) > 0
        return bool(value)

    def arithmetic(self, left, op: str, right):
        if left is _MISSING:
            left = None
        if right is _MISSING:
            right = None
        if op == "+":
            if self._is_number(left) and self._is_number(right):
                return left + right
            if isinstance(left, list) and isinstance(right, list):
                return left + right
            if isinstance(left, dict) and isinstance(right, dict):
                merged = dict(left)
                merged.update(right)
                return merged
            return self.to_text(left) + self.to_text(right)
        if op == "*":
            if isinstance(left, str) and isinstance(right, int) and not isinstance(right, bool):
                return left * right
            if isinstance(right, str) and isinstance(left, int) and not isinstance(left, bool):
                return right * left
            if isinstance(left, list) and isinstance(right, int) and not isinstance(right, bool):
                return left * right
            if isinstance(right, list) and isinstance(left, int) and not isinstance(left, bool):
                return right * left
        a = self._number(left, op)
        b = self._number(right, op)
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            if b == 0:
                raise AwbsRuntimeError("деление на ноль")
            return a / b
        if op == "%":
            if b == 0:
                raise AwbsRuntimeError("деление на ноль")
            return a % b
        raise AwbsRuntimeError(f"неизвестный оператор {op!r}")

    def eval_bin(self, expr: dict, scenario=None):
        op = expr["op"]
        if op == "and":
            return self.truthy(self.eval(expr["left"], scenario)) and self.truthy(self.eval(expr["right"], scenario))
        if op == "or":
            return self.truthy(self.eval(expr["left"], scenario)) or self.truthy(self.eval(expr["right"], scenario))
        left = self.eval(expr["left"], scenario)
        right = self.eval(expr["right"], scenario)
        if op in ("==", "!=", ">", "<", ">=", "<=", "contains", "in"):
            return self.compare(left, op, right)
        return self.arithmetic(left, op, right)

    def compare(self, left, op: str, right) -> bool:
        if left is _MISSING:
            left = None
        if right is _MISSING:
            right = None
        if op == "in":
            if isinstance(right, dict):
                return self.to_text(left) in right
            if isinstance(right, (list, tuple)):
                return self.to_text(left) in [self.to_text(x) for x in right]
            return self.to_text(left) in self.to_text(right)
        if op == "contains":
            if isinstance(left, (list, tuple)):
                return self.to_text(right) in [self.to_text(x) for x in left]
            return self.to_text(right) in self.to_text(left)

        left_is_num = isinstance(left, (int, float)) and not isinstance(left, bool)
        right_is_num = isinstance(right, (int, float)) and not isinstance(right, bool)

        if op in ("==", "!="):
            if left_is_num and right_is_num:
                eq = left == right
            else:
                lt, rt = self.to_text(left), self.to_text(right)
                try:
                    eq = float(lt) == float(rt) if (lt and rt) else lt == rt
                except ValueError:
                    eq = lt == rt
            return eq if op == "==" else not eq

        lf = rf = None
        try:
            lf, rf = float(self.to_text(left)), float(self.to_text(right))
        except ValueError:
            pass
        if lf is not None and rf is not None:
            l, r = lf, rf
        else:
            l, r = self.to_text(left), self.to_text(right)
        if op == ">":
            return l > r
        if op == "<":
            return l < r
        if op == ">=":
            return l >= r
        if op == "<=":
            return l <= r
        raise AwbsRuntimeError(f"неизвестный оператор {op!r}")

    def eval_cond(self, cond, scenario) -> bool:
        return self.truthy(self.eval(cond, scenario))

    def call_builtin(self, name: str, args: list):
        fn = name.lower()
        count = len(args)

        def need(*variants):
            if count not in variants:
                raise AwbsRuntimeError(f"{name}(): неверное число аргументов ({count})")

        if fn == "len":
            need(1)
            value = args[0]
            if isinstance(value, (str, list, dict, tuple)):
                return len(value)
            return len(self.to_text(value))
        if fn == "upper":
            need(1)
            return self.to_text(args[0]).upper()
        if fn == "lower":
            need(1)
            return self.to_text(args[0]).lower()
        if fn == "trim":
            need(1)
            return self.to_text(args[0]).strip()
        if fn == "replace":
            need(3)
            return self.to_text(args[0]).replace(self.to_text(args[1]), self.to_text(args[2]))
        if fn == "split":
            need(1, 2)
            text = self.to_text(args[0])
            sep = self.to_text(args[1]) if count == 2 else " "
            if sep == "":
                return list(text)
            return text.split(sep)
        if fn == "join":
            need(1, 2)
            items = args[0] if isinstance(args[0], (list, tuple)) else [args[0]]
            sep = self.to_text(args[1]) if count == 2 else ""
            return sep.join(self.to_text(x) for x in items)
        if fn == "substr":
            need(2, 3)
            text = self.to_text(args[0])
            start = int(self._number(args[1], fn))
            if start < 0:
                start = max(0, len(text) + start)
            if count == 3:
                length = int(self._number(args[2], fn))
                if length < 0:
                    return text[start:length]
                return text[start:start + length]
            return text[start:]
        if fn == "get":
            need(2, 3)
            container, key = args[0], args[1]
            default = args[2] if count == 3 else ""
            if isinstance(container, dict):
                text_key = self.to_text(key)
                if text_key in container:
                    return container[text_key]
                return default
            if isinstance(container, (list, tuple)):
                try:
                    index = int(self._number(key, fn))
                except AwbsRuntimeError:
                    return default
                if -len(container) <= index < len(container):
                    return container[index]
                return default
            return default
        if fn == "keys":
            need(1)
            return list(args[0].keys()) if isinstance(args[0], dict) else []
        if fn == "values":
            need(1)
            return list(args[0].values()) if isinstance(args[0], dict) else []
        if fn == "append":
            if count < 2:
                raise AwbsRuntimeError(f"{name}(): нужно минимум 2 аргумента")
            base = args[0] if isinstance(args[0], list) else ([] if args[0] in (None, "", _MISSING) else [args[0]])
            return base + list(args[1:])
        if fn == "number":
            need(1)
            return self._number(args[0], name)
        if fn == "text":
            need(1)
            return self.to_text(args[0])
        if fn == "json":
            need(1)
            try:
                return json.loads(self.to_text(args[0]))
            except Exception as exc:
                raise AwbsRuntimeError(f"json(): {exc}")
        if fn == "tojson":
            need(1)
            return json.dumps(args[0], ensure_ascii=False)
        if fn == "now":
            need(0)
            return int(time.time())
        if fn == "random":
            need(0, 1, 2)
            if count == 0:
                return round(random.random(), 6)
            if count == 1:
                return random.randint(0, int(self._number(args[0], name)))
            a = self._number(args[0], name)
            b = self._number(args[1], name)
            if isinstance(a, int) and isinstance(b, int):
                return random.randint(a, b)
            return random.uniform(a, b)
        if fn == "round":
            need(1, 2)
            digits = int(self._number(args[1], name)) if count == 2 else 0
            value = round(self._number(args[0], name), digits)
            return int(value) if digits == 0 else value
        if fn in ("min", "max"):
            if count < 2:
                raise AwbsRuntimeError(f"{name}(): нужно минимум 2 аргумента")
            numbers = [self._number(a, name) for a in args]
            return min(numbers) if fn == "min" else max(numbers)
        raise AwbsRuntimeError(f"неизвестная функция {name!r}")

    def _scenario_for(self, name: str):
        try:
            return self.bot.get_scenario_by_target(name)
        except AwbsRuntimeError:
            raise
        except Exception as exc:
            raise AwbsRuntimeError(str(exc))

    def build_object(self, obj: dict, scenario) -> dict:
        kind = obj["kind"]
        action: dict = {"type": kind, "id": obj["name"]}
        for key, expr in obj.get("props", {}).items():
            val = self.eval(expr, scenario)
            val = "" if val is _MISSING else val
            if key == "описание":
                key = "description"
            if kind == "button":
                if key == "type":
                    value = self.to_text(val)
                    if value.casefold() in ("описание", "desc", "confirm"):
                        value = "description"
                    elif value.casefold() == "донат":
                        value = "donate"
                    action["kind"] = value
                else:
                    action[key] = val if not isinstance(val, str) else self.subst(val)
            else:
                action[key] = val if not isinstance(val, str) else self.subst(val)
        if kind == "button" and "name" not in action:
            action["name"] = obj["name"]
        if kind == "button" and str(action.get("kind", "")).casefold() == "description":
            if "text" not in action and "description" in action:
                action["text"] = action["description"]
            if "text" not in action:
                action["text"] = action.get("name") or obj["name"]
            if "confirm" not in action:
                action["confirm"] = "Подтвердить"
            if "cancel" not in action:
                action["cancel"] = "Отмена"
        return action

    def attach_buttons(self, with_list, scenario):
        for item in with_list or []:
            name = item["name"]
            obj = scenario.objects.get(name)
            if obj is None:
                raise AwbsRuntimeError(
                    f"объект {name!r} не описан в lib_ сценария {scenario.trigger!r}"
                )
            self.actions.append(self.build_object(obj, scenario))

    def resolve_file(self, raw_path: str, scenario) -> dict:
        if not raw_path:
            raise AwbsRuntimeError("send_file: пустой путь к файлу")
        p = Path(raw_path)
        if not p.is_absolute():
            p = scenario.dir / p
        p = p.resolve()
        if not p.exists():
            raise AwbsRuntimeError(f"send_file: файл не найден: {p}")
        try:
            rel = p.relative_to(self.bot.path).as_posix()
        except ValueError:
            rel = p.as_posix()
        return {"type": "file", "path": str(p), "rel": rel}

    def _current_scenario(self, frame):
        sc = self.bot.get_scenario_by_target(frame["scene"])
        if sc.error:
            raise AwbsRuntimeError(f"ошибка в сценарии {sc.trigger!r}: {sc.error}")
        return sc

    def push_block(self, frame: dict, branch: str):
        stmt_idx = frame["idx"] - 1
        self.frames.append(
            {
                "scene": frame["scene"],
                "path": frame["path"] + [[stmt_idx, branch]],
                "idx": 0,
            }
        )

    def exec_stmt(self, stmt: dict, scenario, frame: dict):
        t = stmt["type"]

        if t == "set":
            value = self.eval(stmt["expr"], scenario)
            op = stmt.get("op", "=")
            if op != "=":
                current = self.vars.get(stmt["var"])
                if current is None:
                    if isinstance(value, list):
                        current = []
                    elif isinstance(value, dict):
                        current = {}
                    elif self._is_number(value):
                        current = 0
                    else:
                        current = ""
                value = self.arithmetic(current, op[0], value)
            self.vars[stmt["var"]] = value
            return

        if t == "send":
            text = self.to_text(self.eval(stmt["expr"], scenario))
            self.actions.append({"type": "text", "text": text})
            self.attach_buttons(stmt.get("with"), scenario)
            return

        if t == "send_file":
            raw = self.to_text(self.eval(stmt["expr"], scenario))
            self.actions.append(self.resolve_file(raw, scenario))
            self.attach_buttons(stmt.get("with"), scenario)
            return

        if t == "ask":
            text = self.to_text(self.eval(stmt["expr"], scenario))
            self.actions.append({"type": "text", "text": text})
            self.pending = {"var": stmt["var"]}
            self.state["pending"] = self.pending
            return

        if t == "if":
            if self.eval_cond(stmt["cond"], scenario):
                if stmt["body"]:
                    self.push_block(frame, "body")
            elif stmt.get("else"):
                self.push_block(frame, "else")
            return

        if t == "goto":
            target = self.to_text(self.eval(stmt["target"], scenario)).strip()
            new_sc = self._scenario_for(target)
            if new_sc.error:
                raise AwbsRuntimeError(f"ошибка в сценарии {new_sc.trigger!r}: {new_sc.error}")
            if stmt.get("data"):
                for key, expr in stmt["data"]:
                    val = self.eval(expr, scenario)
                    self.data[key] = None if val is _MISSING else val
            self.frames.clear()
            self.frames.append({"scene": new_sc.trigger, "path": [], "idx": 0})
            return

        if t == "http":
            url = self.to_text(self.eval(stmt["url"], scenario)).strip()
            body = self.eval(stmt["body"], scenario) if stmt.get("body") is not None else None
            json_body = self.eval(stmt["json"], scenario) if stmt.get("json") is not None else None
            headers = self.eval(stmt["headers"], scenario) if stmt.get("headers") is not None else None
            if not isinstance(headers, dict):
                headers = None
            timeout = None
            if stmt.get("timeout") is not None:
                timeout = float(self._number(self.eval(stmt["timeout"], scenario), "timeout"))
            save_path = None
            if stmt.get("save") is not None:
                raw_path = self.to_text(self.eval(stmt["save"], scenario)).strip()
                if raw_path:
                    p = Path(raw_path)
                    if not p.is_absolute():
                        p = scenario.dir / p
                    save_path = p.resolve()
            kwargs = {"body": body, "json_body": json_body, "headers": headers, "save_path": save_path}
            if timeout is not None:
                kwargs["timeout"] = timeout
            resp = http_request(stmt["method"], url, **kwargs)
            if save_path is not None and resp.get("file"):
                try:
                    resp["rel"] = Path(resp["file"]).resolve().relative_to(self.bot.path).as_posix()
                except ValueError:
                    resp["rel"] = Path(resp["file"]).as_posix()
                if self.user_space is not None:
                    try:
                        resp["asset"] = str(self.user_space.add_asset(Path(resp["file"])))
                    except OSError:
                        pass
            self.vars[stmt["var"]] = resp
            return

        if t == "sparks":
            amount = self.eval(stmt["expr"], scenario)
            self.actions.append(
                {"type": "sparks", "amount": amount, "user": self.request.get("user"), "bot": self.bot.id, "creator": self.bot.creator}
            )
            self.notify.append(
                {"type": "sparks", "amount": amount, "user": self.request.get("user"), "bot": self.bot.id, "creator": self.bot.creator}
            )
            return

        if t == "worker":
            value = self.eval(stmt["expr"], scenario)
            try:
                self.vars[stmt["var"]] = run_worker(self.bot, value)
            except WorkerError as exc:
                raise AwbsRuntimeError(str(exc))
            return

        if t == "stop":
            self.frames.clear()
            return

        raise AwbsRuntimeError(f"неизвестная инструкция {t!r}")

    def run(self) -> tuple[bool, str | None]:
        text = self.to_text(self.request.get("text") or "").strip()

        if self.pending:
            var = self.pending.get("var")
            if var:
                self.vars[var] = text
            self.pending = None
            self.state["pending"] = None
        elif not self.frames:
            try:
                described = self.bot.find_description_button(text)
                if described is not None:
                    desc_scene, desc_obj = described
                    button = self.build_object(desc_obj, desc_scene)
                    button_id = button.get("id")
                    action = dict(button)
                    action["type"] = "confirm"
                    action["button"] = button_id
                    action["kind"] = "description"
                    action["description"] = self.to_text(
                        button.get("description") or button.get("text") or button.get("name") or ""
                    )
                    action.setdefault("confirm", "Подтвердить")
                    action.setdefault("cancel", "Отмена")
                    action["user"] = self.request.get("user")
                    action["bot"] = self.bot.id
                    self.actions.append(action)
                    return True, None
            except AwbsRuntimeError as exc:
                return False, str(exc)
            except Exception as exc:
                return False, f"внутренняя ошибка движка: {exc}"
            try:
                donate = self.bot.find_donate_button(text)
                if donate is not None:
                    donate_scene, donate_obj = donate
                    action = self.build_object(donate_obj, donate_scene)
                    button_id = action.get("id")
                    action["type"] = "donate"
                    action["button"] = button_id
                    action["user"] = self.request.get("user")
                    action["bot"] = self.bot.id
                    action["creator"] = self.bot.creator
                    action["time"] = int(time.time())
                    if "amount" not in action:
                        action["amount"] = 0
                    self.actions.append(action)
                    record = {k: action.get(k) for k in ("button", "name", "amount", "user", "creator", "bot", "time")}
                    record["type"] = "donate"
                    if self.user_space is not None:
                        self.user_space.add_donation(record)
                    self.notify.append(record)
                    return True, None
            except AwbsRuntimeError as exc:
                return False, str(exc)
            except Exception as exc:
                return False, f"внутренняя ошибка движка: {exc}"
            scenario, is_fallback = self.bot.resolve_message(text)
            if scenario is None:
                return False, f"сценарий для команды {text!r} не найден"
            if scenario.error:
                return False, f"ошибка в сценарии {scenario.trigger!r}: {scenario.error}"
            frame: dict = {"scene": scenario.trigger, "path": [], "idx": 0}
            if is_fallback:
                frame["fallback"] = True
            self.frames.append(frame)

        try:
            while self.frames:
                frame = self.frames[-1]
                scenario = self._current_scenario(frame)
                stmts = scenario.get_block(frame["path"])
                if frame["idx"] >= len(stmts):
                    self.frames.pop()
                    continue
                stmt = stmts[frame["idx"]]
                frame["idx"] += 1
                self.exec_stmt(stmt, scenario, frame)
                if self.pending:
                    break
        except AwbsSyntaxError as exc:
            return False, str(exc)
        except AwbsRuntimeError as exc:
            return False, str(exc)
        except Exception as exc:
            return False, f"внутренняя ошибка движка: {exc}"

        return True, None
