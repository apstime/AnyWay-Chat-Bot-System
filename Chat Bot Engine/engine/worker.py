from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

__all__ = ["WorkerError", "WORKER_DIRNAME", "WORKER_TIMEOUT", "run_worker", "has_worker"]

WORKER_DIRNAME = "worker"
WORKER_TIMEOUT = 20.0

_SANDBOX = r'''
import importlib.util
import io
import json
import os
import sys

try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_worker_dir = os.path.realpath(sys.argv[1])
sys.dont_write_bytecode = True


def _norm(path):
    try:
        return os.path.normcase(os.path.realpath(os.fspath(path)))
    except Exception:
        return ""


_allowed = set()
for _p in (sys.prefix, sys.base_prefix, sys.exec_prefix, os.path.dirname(os.__file__), _worker_dir):
    if _p:
        _allowed.add(os.path.normcase(os.path.realpath(_p)))

_blocked_events = {
    "os.system", "os.spawn", "os.exec", "os.posix_spawn", "subprocess.Popen",
    "ctypes.dlopen", "ctypes.dlsym", "os.remove", "os.rename", "os.mkdir", "os.rmdir",
    "os.chmod", "os.chown", "os.truncate", "os.utime", "os.link", "os.symlink",
    "os.chdir", "os.putenv",
}


def _in_allowed(path):
    return any(path == root or path.startswith(root + os.sep) for root in _allowed)


def _hook(event, args):
    if event == "open":
        path, mode, flags = args[0], args[1], args[2]
        if isinstance(path, int):
            return
        target = _norm(path)
        writing = False
        if isinstance(mode, str) and any(ch in mode for ch in "wax+"):
            writing = True
        if isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            writing = True
        if writing:
            raise PermissionError("worker: запись файлов запрещена")
        if not _in_allowed(target):
            raise PermissionError("worker: доступ к файлам вне папки воркера запрещён")
    elif event in _blocked_events:
        raise PermissionError("worker: операция запрещена: " + event)
    elif event in ("os.listdir", "os.scandir"):
        raw = args[0] if args else "."
        target = _norm(raw if raw is not None else ".")
        if not _in_allowed(target):
            raise PermissionError("worker: просмотр каталогов запрещён")


def _run():
    sys.addaudithook(_hook)
    sys.path.insert(0, _worker_dir)
    entry = os.path.join(_worker_dir, "main.py")
    spec = importlib.util.spec_from_file_location("worker_main", entry)
    module = importlib.util.module_from_spec(spec)
    capture = io.StringIO()
    real_stdout = sys.stdout
    sys.stdout = capture
    try:
        spec.loader.exec_module(module)
        raw = sys.stdin.buffer.read().decode("utf-8")
        value = json.loads(raw) if raw.strip() else None
        runner = getattr(module, "run", None) or getattr(module, "main", None)
        if not callable(runner):
            raise RuntimeError("worker: в main.py нет функции run(value)")
        result = runner(value)
    finally:
        sys.stdout = real_stdout
    data = "__AWBS_RESULT__" + json.dumps(result, ensure_ascii=False)
    sys.stdout.buffer.write(data.encode("utf-8"))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        _run()
    except Exception as exc:
        sys.stderr.write("worker: " + str(exc) + "\n")
        sys.exit(1)
'''


class WorkerError(Exception):
    pass


def has_worker(bot) -> bool:
    return (Path(bot.path) / WORKER_DIRNAME / "main.py").is_file()


def run_worker(bot, value, timeout: float = WORKER_TIMEOUT):
    worker_dir = Path(bot.path) / WORKER_DIRNAME
    main_file = worker_dir / "main.py"
    if not main_file.is_file():
        raise WorkerError("worker: не найден воркер (worker\\main.py)")
    try:
        payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise WorkerError(f"worker: значение не сериализуется в JSON: {exc}")

    with tempfile.TemporaryDirectory(prefix="awbs-worker-") as tmp:
        sandbox = Path(tmp) / "_sandbox.py"
        sandbox.write_text(_SANDBOX, encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(sandbox), str(worker_dir)],
                input=payload,
                capture_output=True,
                timeout=timeout,
                cwd=tmp,
            )
        except subprocess.TimeoutExpired:
            raise WorkerError(f"worker: превышено время ожидания ({timeout} с)")
        except OSError as exc:
            raise WorkerError(f"worker: не удалось запустить: {exc}")

    out = proc.stdout.decode("utf-8", errors="replace")
    err = proc.stderr.decode("utf-8", errors="replace").strip()
    marker = "__AWBS_RESULT__"
    result_line = None
    for line in out.splitlines():
        if line.startswith(marker):
            result_line = line[len(marker):]
    if result_line is None:
        detail = err.splitlines()[-1] if err else f"код выхода {proc.returncode}"
        raise WorkerError(f"worker: нет ответа ({detail})")
    try:
        return json.loads(result_line)
    except ValueError as exc:
        raise WorkerError(f"worker: ответ не JSON: {exc}")
