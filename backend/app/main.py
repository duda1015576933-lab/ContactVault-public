import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import db, diagnostics
from app.extract import tasks as extract_tasks
from app.repo import followups as repo_followups
from app.wechat import importer as wechat_importer
from app.api import (
    audio,
    contacts,
    data,
    demo,
    extract,
    followups,
    imports,
    lock,
    model,
    notes,
    privacy,
    search,
    wechat,
)

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}
DIST = Path(
    os.environ.get("CONTACTVAULT_DIST")
    or Path(__file__).resolve().parents[2] / "frontend" / "dist"
)

logger = logging.getLogger(__name__)


async def startup_sweep() -> None:
    """启动阶段一次性清扫 work/v4 下超过 30 分钟的孤儿密钥/解密目录。

    对应交付要求「启动即清扫」（进程被强杀时 finally / atexit 都不会执行）。
    文件遍历与 rmtree 在 Windows 上可能因句柄未释放或杀软扫描变慢，因此丢到
    线程池执行，避免阻塞事件循环；任何异常只记 WARNING，绝不阻断应用启动。
    阈值沿用 importer._sweep_stale_workdirs 的默认值（30 分钟），此处不再传入。
    """
    try:
        await anyio.to_thread.run_sync(wechat_importer._sweep_stale_workdirs)
    except Exception:  # noqa: BLE001 - 清扫失败不得阻止应用启动
        logger.warning("启动清扫 work/v4 孤儿目录失败，已忽略", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    with db.connect() as conn:
        repo_followups.refresh_last_contact(conn)
    extract_tasks.mark_interrupted()
    extract_tasks.purge_old()
    # 启动即清扫：只在进程启动时执行一次，请求路径里不做任何清扫
    await startup_sweep()
    yield


app = FastAPI(title="ContactVault", lifespan=lifespan)


LOCK_EXEMPT = {"/api/lock/status", "/api/lock/unlock", "/api/health"}

# 未捕获异常/线程异常写入本机 crash.log（安装期或运行期都生效）
diagnostics.install()


class ClientErrorBody(BaseModel):
    message: str
    stack: str = ""
    url: str = ""


@app.exception_handler(Exception)
async def log_unhandled(request: Request, exc: Exception):
    diagnostics.log_exception(type(exc), exc, exc.__traceback__, f"http:{request.url.path}")
    return JSONResponse(
        status_code=500, content={"detail": "服务内部错误，详见本机数据目录下的 crash.log"}
    )


@app.middleware("http")
async def require_unlock(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in LOCK_EXEMPT:
        conn = db.connect()
        try:
            if lock.is_locked(conn):
                return JSONResponse(
                    status_code=423, content={"detail": "应用已锁定，请先解锁"}
                )
            lock.touch(conn)
        finally:
            conn.close()
    return await call_next(request)


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = request.headers.get("host", "")
    hostname = host.rsplit(":", 1)[0].strip("[]")
    if hostname not in ALLOWED_HOSTS:
        return JSONResponse(status_code=403, content={"detail": "仅允许本机访问"})
    return await call_next(request)


app.include_router(contacts.router)
app.include_router(search.router)
app.include_router(imports.router)
app.include_router(wechat.router)
app.include_router(notes.router)
app.include_router(privacy.router)
app.include_router(lock.router)
app.include_router(extract.router)
app.include_router(followups.router)
app.include_router(audio.router)
app.include_router(model.router)
app.include_router(demo.router)
app.include_router(data.router)


@app.post("/api/diagnostics/client-error")
def client_error(body: ClientErrorBody):
    diagnostics.log_client_error(body.message, body.stack, body.url)
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"status": "ok"}


if DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=str(DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "接口不存在"})
        if full_path:
            candidate = (DIST / full_path).resolve()
            if candidate.is_file() and DIST.resolve() in candidate.parents:
                return FileResponse(candidate)
        return FileResponse(
            DIST / "index.html",
            headers={"Cache-Control": "no-store, must-revalidate"},
        )

else:

    @app.get("/")
    def no_ui():
        return JSONResponse(
            status_code=404,
            content={"detail": "前端未构建，请先在 frontend 目录执行 npm run build"},
        )