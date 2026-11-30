"""本机崩溃日志。

只写数据目录下的 ``crash.log``（不联网、不含聊天正文），用于试用者反馈问题时
回传尾部日志。写入失败一律静默，绝不因日志问题影响主流程。
"""

from __future__ import annotations

import datetime as dt
import sys
import threading
import traceback
from pathlib import Path

from app import config

MAX_BYTES = 512 * 1024
CLIENT_LIMIT = 8000


def log_path() -> Path:
    return config.data_dir() / "crash.log"


def _append(kind: str, text: str) -> None:
    try:
        path = log_path()
        if path.exists() and path.stat().st_size > MAX_BYTES:
            path.replace(path.with_name("crash.log.1"))
        stamp = dt.datetime.now().isoformat(timespec="seconds")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {kind}\n{text.rstrip()}\n---\n")
    except Exception:  # noqa: BLE001 - 日志写入失败不得影响业务
        pass


def log_exception(exc_type, exc, tb, where: str = "unhandled") -> None:
    try:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
    except Exception:  # noqa: BLE001
        text = f"{exc_type!r}: {exc!r}"
    _append(where, text)


def log_client_error(message: str, stack: str = "", url: str = "") -> None:
    text = f"message: {message[:2000]}\nurl: {url[:500]}\nstack:\n{(stack or '')[:CLIENT_LIMIT]}"
    _append("client-error", text)


def install() -> None:
    """挂上主线程/子线程的未捕获异常钩子（幂等）。"""

    def hook(exc_type, exc, tb):
        log_exception(exc_type, exc, tb, "main")
        sys.__excepthook__(exc_type, exc, tb)

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        log_exception(args.exc_type, args.exc_value, args.exc_traceback, f"thread:{args.thread.name if args.thread else '?'}")

    sys.excepthook = hook
    threading.excepthook = thread_hook