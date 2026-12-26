from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

__all__ = ["http_request", "DEFAULT_TIMEOUT"]

DEFAULT_TIMEOUT = 10
USER_AGENT = "AnyWayBotEngine/1.0"


def _has_header(headers: dict, name: str) -> bool:
    return any(str(key).lower() == name for key in headers)


def http_request(
    method: str,
    url: str,
    body=None,
    json_body=None,
    headers=None,
    timeout: float = DEFAULT_TIMEOUT,
    save_path=None,
) -> dict:
    method = (method or "get").lower()
    result = {
        "ok": False,
        "status": 0,
        "body": "",
        "json": None,
        "headers": {},
        "error": "",
        "url": url,
    }
    if not url:
        result["error"] = "пустой URL"
        return result

    req_headers = {"User-Agent": USER_AGENT}
    if isinstance(headers, dict):
        for key, value in headers.items():
            req_headers[str(key)] = str(value)

    data = None
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        if not _has_header(req_headers, "content-type"):
            req_headers["Content-Type"] = "application/json; charset=utf-8"
    elif body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            if not _has_header(req_headers, "content-type"):
                req_headers["Content-Type"] = "application/json; charset=utf-8"
        else:
            data = str(body).encode("utf-8")
            if not _has_header(req_headers, "content-type"):
                req_headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"
    elif method in ("post", "put", "patch"):
        data = b""

    try:
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method.upper())
        with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
            raw = resp.read()
            status = int(getattr(resp, "status", None) or resp.getcode())
            text = raw.decode("utf-8", errors="replace")
            parsed = None
            if text.strip():
                try:
                    parsed = json.loads(text)
                except ValueError:
                    parsed = None
            resp_headers = {}
            try:
                for key, value in resp.headers.items():
                    resp_headers[str(key).lower()] = str(value)
            except Exception:
                pass
            result.update(
                {
                    "ok": 200 <= status < 400,
                    "status": status,
                    "body": text,
                    "json": parsed,
                    "headers": resp_headers,
                    "error": "",
                }
            )
            if save_path is not None:
                path = Path(save_path)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                result["file"] = str(path)
            return result
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read()
        except Exception:
            raw = b""
        text = raw.decode("utf-8", errors="replace")
        parsed = None
        if text.strip():
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
        result.update({"ok": False, "status": int(exc.code), "body": text, "json": parsed, "error": str(exc)})
        return result
    except Exception as exc:
        result["error"] = str(exc)
        return result
