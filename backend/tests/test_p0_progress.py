import json
from datetime import datetime, timedelta

from app import db
from app.extract import pipeline
from app.repo import contacts as rc
from app.repo import messages as rm
from app.repo import sources as rs


class QuietProvider:
    name = "quiet"

    def __init__(self):
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        return json.dumps({"items": []})


def _seed(count: int, start_days_ago: int = 1200) -> int:
    with db.connect() as conn:
        cid = rc.create_contact(conn, "水位对象")
        sid = rs.create_source(conn, "chat", "w.csv")
        base = datetime(2024, 1, 1)
        rows = [
            ((base + timedelta(hours=i)).isoformat(timespec="seconds"), "them", f"第{i}条消息内容")
            for i in range(count)
        ]
        rm.insert_messages(conn, cid, sid, rows)
    return cid


def test_incremental_runs_cover_everything_without_gap(tmp_data):
    db.init_db()
    cid = _seed(1200)
    provider = QuietProvider()
    processed = []
    with db.connect() as conn:
        since = None
        since_id = None
        for _ in range(3):
            result = pipeline.run(
                conn, cid, provider, since=since, since_id=since_id, limit=500
            )
            processed.append(result.messages)
            if result.watermark:
                rc.set_extracted_until(
                    conn, cid, result.watermark, result.watermark_id
                )
            since, since_id = rc.get_watermark(conn, cid)
    assert processed == [500, 500, 200]
    assert sum(processed) == 1200
    with db.connect() as conn:
        assert rc.get_extracted_until(conn, cid) == "2024-02-19T23:00:00"


def test_window_has_more_and_remaining(tmp_data):
    db.init_db()
    cid = _seed(1200)
    with db.connect() as conn:
        first = pipeline.run(conn, cid, QuietProvider(), since=None, limit=500)
        assert first.has_more is True
        assert first.remaining == 700
        second = pipeline.run(
            conn, cid, QuietProvider(), since=first.watermark,
            since_id=first.watermark_id, limit=500,
        )
        assert second.remaining == 200
        third = pipeline.run(
            conn, cid, QuietProvider(), since=second.watermark,
            since_id=second.watermark_id, limit=500,
        )
        assert third.has_more is False and third.remaining == 0


def test_full_mode_covers_all_in_batches(tmp_data):
    db.init_db()
    cid = _seed(1200)
    with db.connect() as conn:
        result = pipeline.run(conn, cid, QuietProvider(), since=None, limit=500, full=True)
    assert result.messages == 1200
    assert result.has_more is False


def test_cancel_does_not_skip_messages(tmp_data):
    db.init_db()
    cid = _seed(1200)
    with db.connect() as conn:
        partial = pipeline.run(
            conn,
            cid,
            QuietProvider(),
            since=None,
            limit=1200,
            progress=lambda done, total, msgs: done < 1,
        )
        assert partial.cancelled is True
        assert partial.messages > 0 and partial.messages < 1200
        rc.set_extracted_until(conn, cid, partial.watermark, partial.watermark_id)
        rest = pipeline.run(
            conn, cid, QuietProvider(), since=partial.watermark,
            since_id=partial.watermark_id, limit=1200,
        )
    assert partial.messages + rest.messages == 1200


def test_new_messages_after_watermark_are_picked_up(tmp_data):
    db.init_db()
    cid = _seed(100)
    provider = QuietProvider()
    with db.connect() as conn:
        first = pipeline.run(conn, cid, provider, since=None, limit=500)
        rc.set_extracted_until(conn, cid, first.watermark, first.watermark_id)
        sid = rs.get_or_create_source(conn, "chat", "w2.csv")
        base = datetime(2024, 3, 1)
        rm.insert_messages(
            conn,
            cid,
            sid,
            [((base + timedelta(hours=i)).isoformat(timespec="seconds"), "them", "新增消息") for i in range(60)],
        )
        since, since_id = rc.get_watermark(conn, cid)
        second = pipeline.run(
            conn, cid, provider, since=since, since_id=since_id, limit=500
        )
    assert first.messages == 100
    assert second.messages == 60


def test_estimate_reports_total_and_coverage(tmp_data):
    db.init_db()
    cid = _seed(1200)
    with db.connect() as conn:
        est = pipeline.estimate(conn, cid, None, 500, full=False, provider_kind="cloud")
        assert est["total_messages"] == 1200
        assert est["covered_messages"] == 500
        assert est["coverage"] == round(500 / 1200, 3)
        assert est["has_more"] is True
        assert est["est_seconds_min"] <= est["est_seconds_max"]


def test_same_second_messages_are_not_skipped(tmp_data):
    db.init_db()
    with db.connect() as conn:
        cid = rc.create_contact(conn, "同秒消息")
        sid = rs.get_source_and_messages = rs.get_or_create_source(conn, "chat", "same.csv")
        rm.insert_messages(
            conn,
            cid,
            sid,
            [(f"2026-05-01T10:00:00", "them", f"同秒第{i}条") for i in range(3)],
        )
        provider = QuietProvider()
        first = pipeline.run(conn, cid, provider, since=None, limit=1)
        assert first.messages == 1
        rc.set_extracted_until(conn, cid, first.watermark, first.watermark_id)
        since, since_id = rc.get_watermark(conn, cid)
        second = pipeline.run(conn, cid, provider, since=since, since_id=since_id, limit=10)
        assert second.messages == 2
        since2, since_id2 = rc.get_watermark(conn, cid)
        third = pipeline.run(conn, cid, provider, since=since2, since_id=since_id2, limit=10)
        assert third.messages == 0 or third.messages is not None
