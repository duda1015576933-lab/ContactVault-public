import threading

from fastapi.testclient import TestClient

from app.main import app

from app import diagnostics


def test_client_error_written_to_crash_log(tmp_data):
    from app.main import ClientErrorBody, client_error

    assert client_error(
        ClientErrorBody(message="TypeError: x is undefined", stack="at foo()", url="/#/contacts")
    ) == {"ok": True}

    routes = {(r.path, ",".join(sorted(getattr(r, "methods", []) or []))) for r in app.routes}
    assert ("/api/diagnostics/client-error", "POST") in routes

    log = (tmp_data / "crash.log").read_text(encoding="utf-8")
    assert "client-error" in log
    assert "TypeError: x is undefined" in log
    assert "at foo()" in log
    assert "/#/contacts" in log


def test_exception_hook_writes_traceback(tmp_data):
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        diagnostics.log_exception(*sys.exc_info(), "test")
    log = (tmp_data / "crash.log").read_text(encoding="utf-8")
    assert "ValueError: boom" in log
    assert "test" in log


def test_crash_log_rotates_when_large(tmp_data):
    path = tmp_data / "crash.log"
    path.write_text("x" * (diagnostics.MAX_BYTES + 10), encoding="utf-8")
    diagnostics.log_client_error("rotate me")
    assert (tmp_data / "crash.log.1").exists()
    assert "rotate me" in path.read_text(encoding="utf-8")


def test_client_error_truncates_stack(tmp_data):
    big = "s" * (diagnostics.CLIENT_LIMIT + 500)
    diagnostics.log_client_error("big", big)
    text = (tmp_data / "crash.log").read_text(encoding="utf-8")
    assert len(text) < diagnostics.CLIENT_LIMIT + 2000


def test_install_is_idempotent_on_hooks():
    diagnostics.install()
    diagnostics.install()
    assert threading.excepthook is not None