"""链路 2：应用锁集成。

覆盖：未解锁 → 业务接口 423 → 解锁恢复；锁定态下静态/SPA 路由仍可访问（锁屏组件需要）；
自动超时锁定；错误 PIN 连续 5 次后的 30 秒封锁；禁用锁的接口顺序约束。
"""

from __future__ import annotations

import time

from app import db
from app.api import lock as lock_api


def test_lock_blocks_business_api_and_unlock_restores(client, seed):
    seed()
    assert client.get("/api/contacts").status_code == 200
    assert client.get("/api/lock/status").json() == {
        "enabled": False,
        "locked": False,
        "timeout_minutes": 5,
    }

    setup = client.post("/api/lock/setup", json={"pin": "4321", "timeout_minutes": 5})
    assert setup.status_code == 200, setup.text
    assert setup.json() == {"enabled": True, "locked": False, "timeout_minutes": 5}

    locked = client.post("/api/lock/lock")
    assert locked.status_code == 200
    assert locked.json()["locked"] is True

    # 业务接口统一 423，并带可展示的提示
    blocked = client.get("/api/contacts")
    assert blocked.status_code == 423
    assert blocked.json() == {"detail": "应用已锁定，请先解锁"}
    assert client.get("/api/data/stats").status_code == 423
    assert client.get("/api/meta").status_code == 423
    assert client.get("/api/export").status_code == 423

    # 豁免接口仍可用，否则前端连解锁界面都拿不到状态
    assert client.get("/api/lock/status").json()["locked"] is True
    assert client.get("/api/health").json() == {"status": "ok"}

    # 错误 PIN 不解锁
    bad = client.post("/api/lock/unlock", json={"pin": "0000"})
    assert bad.status_code == 400
    assert bad.json()["detail"] == "PIN 不正确"
    assert client.get("/api/contacts").status_code == 423

    ok = client.post("/api/lock/unlock", json={"pin": "4321"})
    assert ok.status_code == 200
    assert ok.json() == {"ok": True, "locked": False}
    assert client.get("/api/contacts").status_code == 200
    assert client.get("/api/lock/status").json()["locked"] is False

    # 锁定态下 SPA 与静态资源仍应可访问（打开锁屏界面所需），不返回 423
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert 'id="root"' in page.text

    # 再锁一次，验证深链接同样走 SPA 兜底而不是 423
    client.post("/api/lock/lock")
    deep_link = client.get("/contacts/1")
    assert deep_link.status_code == 200
    assert 'id="root"' in deep_link.text
    # 但深链接页面里要的数据请求被挡
    assert client.get("/api/contacts/1").status_code == 423


def test_auto_lock_after_timeout_window(client):
    assert client.post("/api/lock/setup", json={"pin": "123456", "timeout_minutes": 1}).status_code == 200
    allowed = client.get("/api/contacts")
    assert allowed.status_code == 200
    # 直接把「最后一次活动时间」拨到 61 秒前，模拟空闲超时（不改源码，只动内存状态）
    lock_api._state["last"] = time.monotonic() - 61
    expired = client.get("/api/contacts")
    assert expired.status_code == 423
    assert client.get("/api/lock/status").json()["locked"] is True
    # 超时后正确 PIN 仍可解锁
    assert client.post("/api/lock/unlock", json={"pin": "123456"}).json()["locked"] is False
    assert client.get("/api/contacts").status_code == 200


def test_five_wrong_pins_then_blocked_for_30_seconds(client):
    assert client.post("/api/lock/setup", json={"pin": "9876"}).status_code == 200
    client.post("/api/lock/lock")

    codes = [client.post("/api/lock/unlock", json={"pin": "1111"}).status_code for _ in range(4)]
    assert codes == [400, 400, 400, 400]
    fifth = client.post("/api/lock/unlock", json={"pin": "1111"})
    assert fifth.status_code == 429
    assert "30 秒后再试" in fifth.json()["detail"]

    # 封锁期内即使 PIN 正确也拒绝，且剩余等待时间可读
    blocked = client.post("/api/lock/unlock", json={"pin": "9876"})
    assert blocked.status_code == 429
    assert "秒后再试" in blocked.json()["detail"]
    assert lock_api._state["blocked_until"] > time.monotonic()
    assert client.get("/api/contacts").status_code == 423


def test_disable_requires_unlock_then_correct_pin(client):
    assert client.post("/api/lock/setup", json={"pin": "2468"}).status_code == 200
    client.post("/api/lock/lock")

    # 锁定态下 disable 本身也被锁住：必须先解锁
    assert client.post("/api/lock/disable", json={"pin": "2468"}).status_code == 423

    assert client.post("/api/lock/unlock", json={"pin": "2468"}).status_code == 200
    wrong = client.post("/api/lock/disable", json={"pin": "1357"})
    assert wrong.status_code == 400
    assert wrong.json()["detail"] == "PIN 不正确"

    disabled = client.post("/api/lock/disable", json={"pin": "2468"})
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False
    assert client.get("/api/contacts").status_code == 200

    # 存储层也清干净了，重启后不会又变回锁定
    with db.connect() as conn:
        assert conn.execute(
            "select count(*) from settings where key in ('lock_pin', 'lock_timeout_minutes')"
        ).fetchone()[0] == 0


def test_setup_validates_pin_and_timeout(client):
    bad_pin = client.post("/api/lock/setup", json={"pin": "12ab", "timeout_minutes": 5})
    assert bad_pin.status_code == 400
    assert "4–8 位数字" in bad_pin.json()["detail"]

    bad_timeout = client.post("/api/lock/setup", json={"pin": "1234", "timeout_minutes": 0})
    assert bad_timeout.status_code == 400
    assert "1–120" in bad_timeout.json()["detail"]

    # 已设置后再改 PIN 必须提供正确的 current_pin
    assert client.post("/api/lock/setup", json={"pin": "1234"}).status_code == 200
    no_current = client.post("/api/lock/setup", json={"pin": "5678"})
    assert no_current.status_code == 400
    assert no_current.json()["detail"] == "当前 PIN 不正确"
    changed = client.post(
        "/api/lock/setup", json={"pin": "5678", "current_pin": "1234", "timeout_minutes": 10}
    )
    assert changed.status_code == 200
    assert changed.json()["timeout_minutes"] == 10
    # 新 PIN 生效，旧 PIN 失效
    client.post("/api/lock/lock")
    assert client.post("/api/lock/unlock", json={"pin": "1234"}).status_code == 400
    assert client.post("/api/lock/unlock", json={"pin": "5678"}).json()["locked"] is False