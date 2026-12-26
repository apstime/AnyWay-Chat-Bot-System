from __future__ import annotations

__all__ = ["new_state", "normalize_state"]


def new_state() -> dict:
    return {"vars": {}, "data": {}, "frames": [], "pending": None}


def normalize_state(value) -> dict:
    state = new_state()
    if not isinstance(value, dict):
        return state
    if isinstance(value.get("vars"), dict):
        state["vars"] = value["vars"]
    if isinstance(value.get("data"), dict):
        state["data"] = value["data"]
    if isinstance(value.get("frames"), list):
        state["frames"] = value["frames"]
    if isinstance(value.get("pending"), dict):
        state["pending"] = value["pending"]
    return state
