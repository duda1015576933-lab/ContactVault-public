from datetime import date, timedelta

from fastapi.testclient import TestClient

from pathlib import Path

from app import config, db
from app.extract import tasks
from app.main import app
from app.repo import contacts as rc
from app.repo import followups as rfu
from app.repo import messages as rm
from app.repo import sources as rs


def _client() -> TestClient:
    return TestClient(app)


def _cid(name: str) -> int:
    with db.connect() as conn:
        return rc.create_contact(conn, name)


def _msg(cid: int, ts: str, sender: str, text: str) -> None:
    with db.connect() as conn:
        sid = rs.get_or_create_source(conn, "chat", "r.csv")
        rm.insert_messages(conn, cid, sid, [(ts, sender, text)])
        rfu.refresh_last_contact(conn, cid)


def test_quiet_total_counts_all_not_just_page(tmp_data):
    db.init_db()
    old = (date.today() - timedelta(days=200)).isoformat() + "T10:00:00"
    for index in range(20):
        _msg(_cid(f"久未{index}"), old, "them", "hi")
    body = _client().get("/api/today").json()
    assert len(body["quiet"]) == 12
    assert body["quiet_total"] == 20
    assert body["quiet_limit"] == 12
    assert body["quiet_days"] == 90


def test_cycle_can_be_cleared_and_default_pref_applies(tmp_data):
    db.init_db()
    cid = _cid("周期测试")
    _msg(cid, "2026-01-01T10:00:00", "them", "hi")
    client = _client()
    assert client.put(f"/api/contacts/{cid}/cycle?days=14").json()["follow_cycle_days"] == 14
    assert client.put(f"/api/contacts/{cid}/cycle").json()["follow_cycle_days"] is None
    with db.connect() as conn:
        row = conn.execute(
            "select follow_cycle_days from contacts where id = ?", (cid,)
        ).fetchone()
    assert row["follow_cycle_days"] is None

    assert client.put("/api/settings/preferences", json={"default_cycle_days": 45}).status_code == 200
    result = client.post(f"/api/contacts/{cid}/touch", json={"channel": "微信"}).json()
    assert result["cycle_days"] == 45


def test_undo_touch_restores_previous_contact(tmp_data):
    db.init_db()
    cid = _cid("撤销测试")
    _msg(cid, "2026-01-01T10:00:00", "them", "hi")
    client = _client()
    result = client.post(f"/api/contacts/{cid}/touch", json={"channel": "微信"}).json()
    assert result["last_contact_at"].startswith("20")
    undone = client.post(
        f"/api/contacts/{cid}/touch/undo",
        json={
            "previous": result["previous"],
            "followup_id": result["followup_id"],
            "event_id": result["event_id"],
        },
    )
    assert undone.status_code == 200
    contact = client.get(f"/api/contacts/{cid}").json()
    assert contact["last_contact_at"] == "2026-01-01T10:00:00"
    with db.connect() as conn:
        assert conn.execute(
            "select count(*) from timeline_events where contact_id = ?", (cid,)
        ).fetchone()[0] == 0


def test_rename_primary_name_and_reject_duplicate(tmp_data):
    db.init_db()
    first = _cid("20261127-122940-")
    second = _cid("另一个人")
    client = _client()
    assert client.patch(f"/api/contacts/{first}", json={"primary_name": "测试聊天记录"}).status_code == 200
    assert client.get(f"/api/contacts/{first}").json()["primary_name"] == "测试聊天记录"
    assert client.patch(f"/api/contacts/{first}", json={"primary_name": "另一个人"}).status_code == 409
    assert client.patch(f"/api/contacts/{first}", json={"primary_name": " "}).status_code == 400
    assert second


def test_upload_keeps_original_name_and_unique_path(tmp_data):
    db.init_db()
    client = _client()
    first = client.post(
        "/api/import/upload?name=%E6%B5%8B%E8%AF%95%E8%81%8A%E5%A4%A9%E8%AE%B0%E5%BD%95.csv",
        content="时间,发送人,内容\n".encode("utf-8"),
    ).json()
    second = client.post(
        "/api/import/upload?name=%E6%B5%8B%E8%AF%95%E8%81%8A%E5%A4%A9%E8%AE%B0%E5%BD%95.csv",
        content="时间,发送人,内容\n".encode("utf-8"),
    ).json()
    assert first["name"].endswith(".csv")
    assert first["stem"] == "测试聊天记录"
    assert first["path"] != second["path"]
    assert "测试聊天记录" in first["path"]
    assert Path(first["path"]).parent == (config.data_dir() / "uploads").resolve()


def test_batch_queue_marks_tasks(tmp_data, monkeypatch):
    db.init_db()
    ids = []
    for index in range(3):
        cid = _cid(f"批量{index}")
        _msg(cid, "2026-01-01T10:00:00", "them", "hi")
        ids.append(cid)
    started = []

    def fake_start(contact_id, since, limit, choice=None, full=False, allow_fallback=True, since_id=None):
        started.append(contact_id)
        return {"id": f"t{contact_id}", "duplicate": False}

    monkeypatch.setattr(tasks, "start", fake_start)
    body = _client().post("/api/extract/batch", json={"ids": ids}).json()
    assert body["started"] == 3
    assert started == ids


def test_search_reports_contact_total_and_supports_sort(tmp_data):
    db.init_db()
    alice = _cid("搜索甲")
    bob = _cid("搜索乙")
    _msg(alice, "2024-01-01T10:00:00", "them", "一起去爬山")
    _msg(bob, "2026-01-01T10:00:00", "them", "爬山很好玩")
    client = _client()
    body = client.get("/api/search?q=爬山").json()
    assert body["total"] == 2
    assert body["contact_count"] == 2
    relevance = client.get("/api/search?q=爬山&sort=relevance").json()
    assert relevance["contact_count"] == 2


def test_messages_offset_and_around(tmp_data):
    db.init_db()
    cid = _cid("消息定位")
    for index in range(30):
        _msg(cid, f"2026-01-{index + 1:02d}T10:00:00", "them", f"m{index}")
    client = _client()
    page = client.get(f"/api/contacts/{cid}/messages?limit=10").json()
    assert len(page["items"]) == 10
    assert page["items"][0]["text"] == "m29"
    assert page["next_offset"] == 10
    anchor = page["items"][3]
    around = client.get(
        f"/api/contacts/{cid}/messages?limit=20&around_id={anchor['id']}"
    ).json()
    assert anchor["id"] in [item["id"] for item in around["items"]]


def test_preferences_roundtrip_and_quiet_days(tmp_data):
    db.init_db()
    old = (date.today() - timedelta(days=120)).isoformat() + "T10:00:00"
    _msg(_cid("阈值测试"), old, "them", "hi")
    client = _client()
    assert client.put("/api/settings/preferences", json={"quiet_days": 200}).json()["quiet_days"] == 200
    body = client.get("/api/today").json()
    assert body["quiet_total"] == 0
    assert client.put("/api/settings/preferences", json={"quiet_days": 3}).status_code == 400


def test_reset_requires_confirm_and_clears_archive(tmp_data):
    db.init_db()
    cid = _cid("待清空")
    _msg(cid, "2026-01-01T10:00:00", "them", "hi")
    client = _client()
    assert client.post("/api/data/reset", json={"confirm": "no"}).status_code == 400
    assert client.post("/api/data/reset", json={"confirm": "清空全部数据"}).status_code == 200
    assert client.get("/api/contacts").json()["total"] == 0


def test_cycle_bulk_sets_and_clears(tmp_data):
    db.init_db()
    ids = [_cid("批量周期甲"), _cid("批量周期乙")]
    client = _client()
    assert client.put("/api/contacts/cycle-bulk", json={"ids": ids, "days": 60}).json()["updated"] == 2
    assert client.put("/api/contacts/cycle-bulk", json={"ids": ids, "days": None}).json()["updated"] == 2
    with db.connect() as conn:
        assert all(
            row["follow_cycle_days"] is None
            for row in conn.execute(
                "select follow_cycle_days from contacts where id in (?, ?)", ids
            )
        )


def test_brief_marks_message_and_manual_time_separately(tmp_data):
    db.init_db()
    cid = _cid("简报口径")
    _msg(cid, "2026-01-01T10:00:00", "them", "hi")
    client = _client()
    client.post(f"/api/contacts/{cid}/touch", json={"channel": "微信"})
    summary = client.get(f"/api/contacts/{cid}/brief").json()["summary"]
    assert summary["message_at"] == "2026-01-01T10:00:00"
    assert summary["contact_source"] == "manual"
    assert summary["contact_at"] != summary["message_at"]


def test_default_cycle_falls_back_to_30(tmp_data):
    db.init_db()
    with db.connect() as conn:
        assert rfu.default_cycle(conn) == 30

def test_contact_payload_includes_archived_flag(tmp_data):
    db.init_db()
    cid = _cid("归档字段")
    client = _client()
    client.patch(f"/api/contacts/{cid}", json={"archived": 1})
    body = client.get(f"/api/contacts/{cid}").json()
    assert body["archived"] == 1
    client.patch(f"/api/contacts/{cid}", json={"archived": 0})
    body = client.get(f"/api/contacts/{cid}").json()
    assert body["archived"] == 0
