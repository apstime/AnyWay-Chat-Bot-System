from __future__ import annotations

import re
from pathlib import Path

__all__ = [
    "AwbsSyntaxError",
    "Token",
    "tokenize",
    "parse",
    "parse_file",
    "build_scenario",
    "load_scenario",
    "Scenario",
]


class AwbsSyntaxError(Exception):
    def __init__(self, message: str, line: int | None = None):
        self.line = line
        super().__init__(f"строка {line}: {message}" if line else message)


class Token:
    __slots__ = ("kind", "value", "line")

    def __init__(self, kind: str, value, line: int):
        self.kind = kind
        self.value = value
        self.line = line

    def __repr__(self) -> str:
        return f"Token({self.kind}, {self.value!r}, line={self.line})"


_TWO_CHAR_OPS = ("->", "==", "!=", ">=", "<=", "+=", "-=", "*=", "/=")
_ONE_CHAR_OPS = set("{}()[],.:=<>+-*/%")
_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}


def tokenize(src: str) -> list[Token]:
    tokens: list[Token] = []
    i, n, line = 0, len(src), 1
    while i < n:
        c = src[i]
        if c in " \t\r":
            i += 1
            continue
        if c == "\n":
            line += 1
            i += 1
            continue
        if c == "#":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c == '"':
            start_line = line
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                ch = src[i]
                if ch == "\\":
                    if i + 1 >= n:
                        raise AwbsSyntaxError("незавершённая строка", start_line)
                    buf.append(_ESCAPES.get(src[i + 1], src[i + 1]))
                    i += 2
                    continue
                if ch == '"':
                    i += 1
                    closed = True
                    break
                if ch == "\n":
                    line += 1
                buf.append(ch)
                i += 1
            if not closed:
                raise AwbsSyntaxError("незавершённая строка", start_line)
            tokens.append(Token("str", "".join(buf), start_line))
            continue
        if c.isdigit():
            j = i
            while j < n and src[j].isdigit():
                j += 1
            is_float = j + 1 < n and src[j] == "." and src[j + 1].isdigit()
            if is_float:
                j += 1
                while j < n and src[j].isdigit():
                    j += 1
            tokens.append(Token("num", float(src[i:j]) if is_float else int(src[i:j]), line))
            i = j
            continue
        if c.isalpha() or c == "_":
            j = i
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            tokens.append(Token("ident", src[i:j], line))
            i = j
            continue
        two = src[i : i + 2]
        if two in _TWO_CHAR_OPS:
            tokens.append(Token("op", two, line))
            i += 2
            continue
        if c in _ONE_CHAR_OPS:
            tokens.append(Token("op", c, line))
            i += 1
            continue
        raise AwbsSyntaxError(f"неожиданный символ {c!r}", line)
    tokens.append(Token("eof", "", line))
    return tokens


KEYWORDS = {
    "Use",
    "option",
    "lib",
    "set",
    "send",
    "send_file",
    "ask",
    "if",
    "else",
    "goto",
    "data",
    "http",
    "stop",
    "with",
    "body",
    "contains",
    "not",
    "and",
    "or",
    "in",
    "json",
    "headers",
    "timeout",
    "save",
    "sparks",
    "worker",
}


class _Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    def peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def at(self, kind: str, value=None) -> bool:
        tok = self.peek()
        return tok.kind == kind and (value is None or tok.value == value)

    def advance(self) -> Token:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def accept(self, kind: str, value=None) -> Token | None:
        if self.at(kind, value):
            return self.advance()
        return None

    def expect(self, kind: str, value=None) -> Token:
        tok = self.peek()
        if tok.kind == kind and (value is None or tok.value == value):
            return self.advance()
        want = value if value is not None else kind
        raise AwbsSyntaxError(
            f"ожидалось {want!r}, а получено {tok.value!r} ({tok.kind})", tok.line
        )

    def parse_expr(self) -> dict:
        return self.parse_or()

    def parse_or(self) -> dict:
        left = self.parse_and()
        while self.at("ident", "or"):
            tok = self.advance()
            right = self.parse_and()
            left = {"t": "bin", "op": "or", "left": left, "right": right, "line": tok.line}
        return left

    def parse_and(self) -> dict:
        left = self.parse_not()
        while self.at("ident", "and"):
            tok = self.advance()
            right = self.parse_not()
            left = {"t": "bin", "op": "and", "left": left, "right": right, "line": tok.line}
        return left

    def parse_not(self) -> dict:
        if self.at("ident", "not"):
            tok = self.advance()
            return {"t": "un", "op": "not", "operand": self.parse_not(), "line": tok.line}
        return self.parse_comparison()

    def parse_comparison(self) -> dict:
        left = self.parse_additive()
        tok = self.peek()
        op = None
        if tok.kind == "op" and tok.value in ("==", "!=", ">", "<", ">=", "<="):
            op = self.advance().value
        elif tok.kind == "ident" and tok.value in ("contains", "in"):
            op = self.advance().value
        if op is None:
            return left
        right = self.parse_additive()
        return {"t": "bin", "op": op, "left": left, "right": right, "line": tok.line}

    def parse_additive(self) -> dict:
        left = self.parse_term()
        while self.peek().kind == "op" and self.peek().value in ("+", "-"):
            tok = self.advance()
            right = self.parse_term()
            left = {"t": "bin", "op": tok.value, "left": left, "right": right, "line": tok.line}
        return left

    def parse_term(self) -> dict:
        left = self.parse_unary()
        while self.peek().kind == "op" and self.peek().value in ("*", "/", "%"):
            tok = self.advance()
            right = self.parse_unary()
            left = {"t": "bin", "op": tok.value, "left": left, "right": right, "line": tok.line}
        return left

    def parse_unary(self) -> dict:
        tok = self.peek()
        if tok.kind == "op" and tok.value == "-":
            self.advance()
            return {"t": "un", "op": "-", "operand": self.parse_unary(), "line": tok.line}
        if tok.kind == "op" and tok.value == "+":
            self.advance()
            return self.parse_unary()
        return self.parse_primary()

    def parse_primary(self) -> dict:
        tok = self.peek()
        if tok.kind == "str":
            self.advance()
            return {"t": "str", "v": tok.value, "line": tok.line}
        if tok.kind == "num":
            self.advance()
            return {"t": "num", "v": tok.value, "line": tok.line}
        if tok.kind == "op" and tok.value == "(":
            self.advance()
            expr = self.parse_expr()
            self.expect("op", ")")
            return expr
        if tok.kind == "op" and tok.value == "[":
            self.advance()
            items: list[dict] = []
            if not self.at("op", "]"):
                items.append(self.parse_expr())
                while self.accept("op", ","):
                    if self.at("op", "]"):
                        break
                    items.append(self.parse_expr())
            self.expect("op", "]")
            return {"t": "list", "items": items, "line": tok.line}
        if tok.kind == "op" and tok.value == "{":
            self.advance()
            pairs: list[list] = []
            if not self.at("op", "}"):
                while True:
                    key_tok = self.peek()
                    if key_tok.kind in ("ident", "str"):
                        self.advance()
                        key = str(key_tok.value)
                    elif key_tok.kind == "num":
                        self.advance()
                        key = str(key_tok.value)
                    else:
                        raise AwbsSyntaxError(f"ожидался ключ, а получено {key_tok.value!r}", key_tok.line)
                    self.expect("op", ":")
                    pairs.append([key, self.parse_expr()])
                    if not self.accept("op", ","):
                        break
                    if self.at("op", "}"):
                        break
            self.expect("op", "}")
            return {"t": "dict", "items": pairs, "line": tok.line}
        if tok.kind == "ident":
            self.advance()
            name = tok.value
            if self.at("op", "("):
                self.advance()
                args: list[dict] = []
                if not self.at("op", ")"):
                    args.append(self.parse_expr())
                    while self.accept("op", ","):
                        if self.at("op", ")"):
                            break
                        args.append(self.parse_expr())
                self.expect("op", ")")
                return {"t": "call", "name": name, "args": args, "line": tok.line}
            while self.at("op", ".") and self.peek(1).kind in ("ident", "num"):
                self.advance()
                part = self.advance()
                name += "." + str(part.value)
            return {"t": "var", "name": name, "line": tok.line}
        raise AwbsSyntaxError(f"ожидалось значение, а получено {tok.value!r}", tok.line)

    def parse_block(self) -> list[dict]:
        self.expect("op", "{")
        body: list[dict] = []
        while not self.at("op", "}"):
            if self.at("eof"):
                raise AwbsSyntaxError("не закрыта фигурная скобка", self.peek().line)
            body.append(self.parse_statement())
        self.expect("op", "}")
        return body

    def parse_object(self) -> dict:
        kind_tok = self.expect("ident")
        self.expect("op", "(")
        name = self.expect("str").value
        self.expect("op", ")")
        self.expect("ident", "_")
        self.expect("op", "{")
        props: dict = {}
        while not self.at("op", "}"):
            if self.at("eof"):
                raise AwbsSyntaxError("не закрыт объект", self.peek().line)
            key_tok = self.expect("ident")
            self.expect("op", "(")
            args: list[dict] = []
            if not self.at("op", ")"):
                args.append(self.parse_expr())
                while self.accept("op", ","):
                    args.append(self.parse_expr())
            self.expect("op", ")")
            if len(args) == 1:
                props[key_tok.value] = args[0]
            else:
                props[key_tok.value] = {"t": "list", "items": args, "line": key_tok.line}
        self.expect("op", "}")
        return {
            "type": "object",
            "kind": kind_tok.value,
            "name": name,
            "props": props,
            "line": kind_tok.line,
        }

    def parse_with(self) -> list[dict]:
        items: list[dict] = []
        while True:
            kind = self.expect("ident").value
            if self.at("op", "("):
                self.advance()
                name = self.expect("str").value
                self.expect("op", ")")
                items.append({"kind": kind, "name": name})
            else:
                items.append({"kind": None, "name": kind})
            if not self.accept("op", ","):
                break
        return items

    def parse_data_block(self) -> list[tuple[str, dict]]:
        self.expect("op", "{")
        entries: list[tuple[str, dict]] = []
        while not self.at("op", "}"):
            key_tok = self.peek()
            if key_tok.kind in ("ident", "str"):
                self.advance()
                key = str(key_tok.value)
            else:
                raise AwbsSyntaxError(f"ожидался ключ, а получено {key_tok.value!r}", key_tok.line)
            self.expect("op", ":")
            val = self.parse_expr()
            entries.append((key, val))
            if not self.accept("op", ","):
                break
        self.expect("op", "}")
        return entries

    def _looks_like_object(self) -> bool:
        return (
            self.peek().kind == "ident"
            and self.peek(1).kind == "op"
            and self.peek(1).value == "("
            and self.peek(2).kind == "str"
            and self.peek(3).kind == "op"
            and self.peek(3).value == ")"
            and self.peek(4).kind == "ident"
            and self.peek(4).value == "_"
        )

    def parse_if(self) -> dict:
        tok = self.expect("ident", "if")
        cond = self.parse_expr()
        body = self.parse_block()
        else_body = None
        if self.at("ident", "else"):
            self.advance()
            if self.at("ident", "if"):
                else_body = [self.parse_if()]
            else:
                else_body = self.parse_block()
        return {
            "type": "if",
            "cond": cond,
            "body": body,
            "else": else_body,
            "line": tok.line,
        }

    def parse_statement(self) -> dict:
        tok = self.peek()
        if tok.kind != "ident":
            raise AwbsSyntaxError(
                f"ожидалась инструкция, а получено {tok.value!r}", tok.line
            )

        name = tok.value

        if name == "Use":
            self.advance()
            self.expect("op", ".")
            cls = self.expect("ident").value
            return {"type": "use", "class": cls, "line": tok.line}

        if name == "option":
            self.advance()
            key = self.expect("ident").value
            self.expect("op", "=")
            val = self.parse_expr()
            return {"type": "option", "key": key, "value": val, "line": tok.line}

        if name in ("lib", "lib_"):
            self.advance()
            self.expect("op", "{")
            objects: list[dict] = []
            while not self.at("op", "}"):
                if self.at("eof"):
                    raise AwbsSyntaxError("не закрыт блок lib_", tok.line)
                objects.append(self.parse_object())
            self.expect("op", "}")
            return {"type": "lib", "objects": objects, "line": tok.line}

        if name == "set":
            self.advance()
            var = self.expect("ident").value
            op_tok = self.peek()
            if op_tok.kind != "op" or op_tok.value not in ("=", "+=", "-=", "*=", "/="):
                raise AwbsSyntaxError("ожидалось =, +=, -=, *= или /=", op_tok.line)
            self.advance()
            expr = self.parse_expr()
            return {"type": "set", "var": var, "op": op_tok.value, "expr": expr, "line": tok.line}

        if name == "send":
            self.advance()
            expr = self.parse_expr()
            with_list = None
            if self.accept("ident", "with"):
                with_list = self.parse_with()
            return {"type": "send", "expr": expr, "with": with_list, "line": tok.line}

        if name == "send_file":
            self.advance()
            expr = self.parse_expr()
            with_list = None
            if self.accept("ident", "with"):
                with_list = self.parse_with()
            return {
                "type": "send_file",
                "expr": expr,
                "with": with_list,
                "line": tok.line,
            }

        if name == "ask":
            self.advance()
            expr = self.parse_expr()
            self.expect("op", "->")
            var = self.expect("ident").value
            return {"type": "ask", "expr": expr, "var": var, "line": tok.line}

        if name == "if":
            return self.parse_if()

        if name == "goto":
            self.advance()
            target = self.parse_expr()
            data = None
            if self.accept("ident", "data"):
                data = self.parse_data_block()
            return {"type": "goto", "target": target, "data": data, "line": tok.line}

        if name == "http":
            self.advance()
            method = self.expect("ident").value
            if method not in ("get", "post", "put", "patch", "delete"):
                raise AwbsSyntaxError(
                    f"неизвестный метод http {method!r} (ожидалось get, post, put, patch или delete)",
                    tok.line,
                )
            stmt = {
                "type": "http",
                "method": method,
                "url": self.parse_expr(),
                "body": None,
                "json": None,
                "headers": None,
                "timeout": None,
                "save": None,
                "var": None,
                "line": tok.line,
            }
            while self.peek().kind == "ident" and self.peek().value in ("body", "json", "headers", "timeout", "save"):
                key = self.advance().value
                stmt[key] = self.parse_expr()
            self.expect("op", "->")
            stmt["var"] = self.expect("ident").value
            return stmt

        if name == "sparks":
            self.advance()
            expr = self.parse_expr()
            return {"type": "sparks", "expr": expr, "line": tok.line}

        if name == "worker":
            self.advance()
            expr = self.parse_expr()
            self.expect("op", "->")
            var = self.expect("ident").value
            return {"type": "worker", "expr": expr, "var": var, "line": tok.line}

        if name == "stop":
            self.advance()
            return {"type": "stop", "line": tok.line}

        if name == "else":
            raise AwbsSyntaxError("else без if", tok.line)

        if self._looks_like_object():
            return self.parse_object()

        raise AwbsSyntaxError(f"неизвестная инструкция {name!r}", tok.line)

    def parse_program(self) -> list[dict]:
        program: list[dict] = []
        while not self.at("eof"):
            program.append(self.parse_statement())
        return program


def parse(src: str) -> list[dict]:
    return _Parser(tokenize(src)).parse_program()


def parse_file(path: str | Path) -> list[dict]:
    return parse(Path(path).read_text(encoding="utf-8-sig"))


def _literal(expr: dict):
    t = expr["t"]
    if t in ("str", "num"):
        return expr["v"]
    if t == "var":
        return expr["name"]
    return None


class Scenario:

    def __init__(
        self,
        trigger: str,
        folder_name: str,
        directory: Path,
        script_path: Path,
        options: dict,
        objects: dict,
        uses: list,
        body: list,
        error: str | None = None,
    ):
        self.trigger = trigger
        self.folder_name = folder_name
        self.dir = directory
        self.script_path = script_path
        self.options = options
        self.objects = objects
        self.uses = uses
        self.body = body
        self.error = error

    def get_block(self, path) -> list:
        stmts = self.body
        for idx, branch in path:
            stmt = stmts[idx]
            stmts = stmt.get(branch) or []
        return stmts

    def __repr__(self) -> str:
        return f"Scenario({self.trigger!r}, {self.dir.name!r})"


def build_scenario(
    directory: Path, script_path: Path, ast: list[dict], default_trigger: str | None = None
) -> Scenario:
    options: dict = {}
    objects: dict = {}
    uses: list = []
    body: list = []
    for stmt in ast:
        t = stmt["type"]
        if t == "option":
            options[stmt["key"]] = _literal(stmt["value"])
        elif t == "use":
            uses.append(stmt["class"])
        elif t == "lib":
            for obj in stmt["objects"]:
                objects[obj["name"]] = obj
        elif t == "object":
            objects[stmt["name"]] = stmt
        else:
            body.append(stmt)
    trigger_val = options.get("trigger") or default_trigger or directory.name
    return Scenario(
        trigger=str(trigger_val),
        folder_name=directory.name,
        directory=directory,
        script_path=script_path,
        options=options,
        objects=objects,
        uses=uses,
        body=body,
    )


def load_scenario(directory: Path, script_path: Path) -> Scenario:
    ast = parse_file(script_path)
    return build_scenario(directory, script_path, ast)
