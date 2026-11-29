from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.repo import contacts as rc
from app.repo import followups as rf
from app.repo import messages as rm
from app.repo import sources as rs
from app.repo import timeline as rt


def _seed_messages(cid: int, stamps: list[str]) -> None:
    with db.connect() as conn:
        sid = rs.create_source(conn, "chat", "t.csv")
        rm.insert_messages(conn, cid, sid, [(ts, "them", "内容") for ts in stamps])


def test_backfill_uses_latest_message(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "回填对象")
    _seed_messages(cid, ["2024-01-01T10:00:00", "2025-06-30T21:00:00"])
    with db.connect() as conn:
        assert rf.refresh_last_contact(conn) == 1
        row = conn.execute(
            "select last_contact_at from contacts where id = ?", (cid,)
        ).fetchone()
    assert row["last_contact_at"] == "2025-06-30T21:00:00"


def test_backfill_does_not_overwrite_later_manual_touch(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "手动优先")
        conn.execute(
            "update contacts set last_contact_at = ? where id = ?",
            ("2026-11-01T09:00:00", cid),
        )
        conn.commit()
    _seed_messages(cid, ["2025-01-01T10:00:00"])
    with db.connect() as conn:
        assert rf.refresh_last_contact(conn, cid) == 0
        row = conn.execute(
            "select last_contact_at from contacts where id = ?", (cid,)
        ).fetchone()
    assert row["last_contact_at"] == "2026-11-01T09:00:00"


def test_backfill_recomputes_next_due_for_cycled_contact(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "有周期")
        conn.execute(
            "update contacts set follow_cycle_days = 7 where id = ?", (cid,)
        )
        conn.commit()
    _seed_messages(cid, ["2026-01-10T08:00:00"])
    with db.connect() as conn:
        rf.refresh_last_contact(conn, cid)
        row = conn.execute(
            "select next_due_at from contacts where id = ?", (cid,)
        ).fetchone()
    expected = (datetime(2026, 1, 10, 8, 0) + timedelta(days=7)).isoformat(
        timespec="seconds"
    )
    assert row["next_due_at"] == expected


def test_csv_import_sets_last_contact(tmp_data, tmp_path):
    db.init_db()
    csv_file = tmp_data / "uploads" / "聊天.csv"
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    csv_file.write_text(
        "时间,发送人,内容\n2025-03-01 10:00:00,对方,你好\n2025-03-02 11:30:00,我,在吗\n",
        encoding="utf-8",
    )
    client = TestClient(app)
    preview = client.post("/api/import/preview", json={"path": str(csv_file)}).json()
    body = client.post(
        "/api/import/commit",
        json={
            "path": str(csv_file),
            "mapping": preview["mapping"],
            "contact_id": None,
            "contact_name": "导入回填",
        },
    ).json()
    contact = client.get(f"/api/contacts/{body['contact_id']}").json()
    assert contact["last_contact_at"].startswith("2025-03-02")


def test_events_endpoint_returns_notes_and_touches(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "事件对象")
        rt.add_note(conn, cid, "见面聊了换工作")
    client = TestClient(app)
    client.post(f"/api/contacts/{cid}/touch", json={"channel": "微信", "note": "聊了半小时"})
    items = client.get(f"/api/contacts/{cid}/events").json()["items"]
    titles = [item["title"] for item in items]
    assert "手动记录" in titles
    assert "微信" in titles

def test_birthdays_soon_parses_chinese_dates(tmp_data):
    from app.repo import facts as rf

    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "过生日的人")
    soon = (datetime.now() + timedelta(days=3)).date()
    value = f"{soon.month}月{soon.day}日"
    _add_fact(cid, "生日", value)
    with db.connect() as conn:
        hits = rf_birthdays(conn)
    assert [h["id"] for h in hits] == [cid]
    assert hits[0]["days"] == 3


def test_quiet_contacts_excludes_recent(tmp_data):
    db.init_db()
    with db.connect() as conn:
        old = rc.create_contact(conn, "很久没聊")
        fresh = rc.create_contact(conn, "刚聊过")
        old_ts = (datetime.now() - timedelta(days=200)).isoformat(timespec="seconds")
        conn.execute(
            "update contacts set last_contact_at = ? where id in (?, ?)",
            (old_ts, old, old),
        )
        conn.execute(
            "update contacts set last_contact_at = ? where id = ?",
            (datetime.now().isoformat(timespec="seconds"), fresh),
        )
        conn.commit()
        rows = rf_quiet(conn)
    assert [r["id"] for r in rows] == [old]
    assert rows[0]["days"] >= 199


def _add_fact(cid: int, field: str, value: str) -> None:
    from app.repo import facts as rf

    with db.connect() as conn:
        rf.insert_fact(
            conn,
            cid,
            field,
            value,
            0.9,
            "原句",
            datetime.now().isoformat(timespec="seconds"),
            "active",
        )


def rf_birthdays(conn):
    from app.repo import followups as f

    return f.birthdays_soon(conn)


def rf_quiet(conn):
    from app.repo import followups as f

    return f.quiet_contacts(conn)
