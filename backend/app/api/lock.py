from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.contacts import get_conn
from app.repo import settings as rs

router = APIRouter(prefix="/api/lock", tags=["lock"])

PIN_KEY = "lock_pin"
TIMEOUT_KEY = "lock_timeout_minutes"
DEFAULT_TIMEOUT = 5
MIN_TIMEOUT = 1
MAX_TIMEOUT = 120
PIN_PATTERN = re.compile(r"^\d{4,8}$")

_state = {
    "initialized": False,
    "enabled": False,
    "locked": False,
    "timeout": DEFAULT_TIMEOUT,
    "last": time.monotonic(),
    "fails": 0,
    "blocked_until": 0.0,
}


class SetupBody(BaseModel):
    pin: str
    timeout_minutes: int = DEFAULT_TIMEOUT
    current_pin: str | None = None


class UnlockBody(BaseModel):
    pin: str


class DisableBody(BaseModel):
    pin: str


def reset() -> None:
    """恢复备份或测试时丢掉内存里的锁状态。"""
    _state.update(
        initialized=False,
        enabled=False,
        locked=False,
        timeout=DEFAULT_TIMEOUT,
        last=time.monotonic(),
        fails=0,
        blocked_until=0.0,
    )


def _hash_pin(pin: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, 200_000)
    return json.dumps({"salt": salt.hex(), "hash": digest.hex(), "iter": 200_000})


def _verify_pin(pin: str, raw: str) -> bool:
    try:
        data = json.loads(raw)
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            pin.encode(),
            bytes.fromhex(data["salt"]),
            int(data.get("iter", 200_000)),
        )
        return hmac.compare_digest(digest.hex(), data["hash"])
    except (ValueError, KeyError, TypeError):
        return False


def _load(conn: sqlite3.Connection) -> None:
    raw = rs.get_setting(conn, PIN_KEY)
    timeout_raw = rs.get_setting(conn, TIMEOUT_KEY)
    try:
        timeout = int(timeout_raw) if timeout_raw is not None else DEFAULT_TIMEOUT
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    _state["enabled"] = raw is not None
    _state["timeout"] = min(MAX_TIMEOUT, max(MIN_TIMEOUT, timeout))
    _state["locked"] = raw is not None
    _state["last"] = time.monotonic()
    _state["initialized"] = True


def ensure(conn: sqlite3.Connection) -> None:
    if not _state["initialized"]:
        _load(conn)


def is_locked(conn: sqlite3.Connection) -> bool:
    ensure(conn)
    if not _state["enabled"]:
        return False
    if _state["locked"]:
        return True
    if time.monotonic() - _state["last"] > _state["timeout"] * 60:
        _state["locked"] = True
    return _state["locked"]


def touch(conn: sqlite3.Connection) -> None:
    ensure(conn)
    if _state["enabled"] and not _state["locked"]:
        _state["last"] = time.monotonic()


def _status() -> dict:
    return {
        "enabled": _state["enabled"],
        "locked": _state["locked"],
        "timeout_minutes": _state["timeout"],
    }


@router.get("/status")
def status(conn: sqlite3.Connection = Depends(get_conn)):
    ensure(conn)
    if _state["enabled"] and not _state["locked"]:
        if time.monotonic() - _state["last"] > _state["timeout"] * 60:
            _state["locked"] = True
    return _status()


@router.post("/setup")
def setup(body: SetupBody, conn: sqlite3.Connection = Depends(get_conn)):
    if not PIN_PATTERN.match(body.pin):
        raise HTTPException(status_code=400, detail="PIN 需要 4–8 位数字")
    if not (MIN_TIMEOUT <= int(body.timeout_minutes) <= MAX_TIMEOUT):
        raise HTTPException(status_code=400, detail="自动锁定时间需在 1–120 分钟之间")
    ensure(conn)
    raw = rs.get_setting(conn, PIN_KEY)
    if raw is not None:
        if not body.current_pin or not _verify_pin(body.current_pin, raw):
            raise HTTPException(status_code=400, detail="当前 PIN 不正确")
    rs.set_setting(conn, PIN_KEY, _hash_pin(body.pin))
    rs.set_setting(conn, TIMEOUT_KEY, str(int(body.timeout_minutes)))
    _state.update(
        enabled=True,
        locked=False,
        timeout=int(body.timeout_minutes),
        last=time.monotonic(),
        fails=0,
        blocked_until=0.0,
    )
    return _status()


@router.post("/unlock")
def unlock(body: UnlockBody, conn: sqlite3.Connection = Depends(get_conn)):
    ensure(conn)
    if not _state["enabled"]:
        return {"ok": True, "locked": False}
    now = time.monotonic()
    if _state["blocked_until"] > now:
        wait = int(_state["blocked_until"] - now) + 1
        raise HTTPException(status_code=429, detail=f"尝试次数过多，请 {wait} 秒后再试")
    raw = rs.get_setting(conn, PIN_KEY) or ""
    if not _verify_pin(body.pin, raw):
        _state["fails"] += 1
        if _state["fails"] >= 5:
            _state["fails"] = 0
            _state["blocked_until"] = now + 30
            raise HTTPException(status_code=429, detail="尝试次数过多，请 30 秒后再试")
        raise HTTPException(status_code=400, detail="PIN 不正确")
    _state.update(locked=False, last=now, fails=0, blocked_until=0.0)
    return {"ok": True, "locked": False}


@router.post("/lock")
def lock_now(conn: sqlite3.Connection = Depends(get_conn)):
    ensure(conn)
    if _state["enabled"]:
        _state["locked"] = True
    return _status()


@router.post("/disable")
def disable(body: DisableBody, conn: sqlite3.Connection = Depends(get_conn)):
    ensure(conn)
    raw = rs.get_setting(conn, PIN_KEY)
    if raw is None:
        return _status()
    if not _verify_pin(body.pin, raw):
        raise HTTPException(status_code=400, detail="PIN 不正确")
    rs.set_setting(conn, PIN_KEY, "")
    conn.execute("delete from settings where key in (?, ?)", (PIN_KEY, TIMEOUT_KEY))
    conn.commit()
    _state.update(enabled=False, locked=False, fails=0, blocked_until=0.0)
    return _status()