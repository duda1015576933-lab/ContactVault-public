from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Depends

from app.api.contacts import get_conn
from app.repo import contacts as rc
from app.repo import facts as rf
from app.repo import followups as rfu
from app.repo import messages as rm
from app.repo import sources as rs
from app.repo import timeline as rt

router = APIRouter(prefix="/api/demo", tags=["demo"])

DEMO_NAME = "许文舟（示例）"
DEMO_TAG = "示例"

MESSAGES = [
    ("2025-03-08T20:12:00", "them", "在吗？上次说的那家店我去了"),
    ("2025-03-08T20:14:00", "me", "怎么样，好吃吗"),
    ("2025-03-08T20:15:00", "them", "好吃，就是我不吃香菜，点菜的时候差点翻车"),
    ("2025-04-02T12:30:00", "them", "我在杭州一家做跨境电商的公司上班，最近忙到飞起"),
    ("2025-04-02T12:33:00", "me", "跨境电商挺卷的吧"),
    ("2025-04-02T12:35:00", "them", "卷，但是能学到东西，先干着"),
    ("2025-05-20T19:02:00", "them", "我养了只橘猫叫年糕，胖到抱不动"),
    ("2025-06-11T21:40:00", "them", "下个月准备搬到滨江那边，通勤能省一个小时"),
    ("2025-06-11T21:42:00", "me", "需要帮忙搬吗"),
    ("2025-06-11T21:44:00", "them", "不用啦，找了搬家公司"),
    ("2025-07-19T10:05:00", "them", "周末基本都在打羽毛球，你要来吗"),
    ("2025-07-19T10:07:00", "me", "我不会打"),
    ("2025-07-19T10:08:00", "them", "可以学，我们这边缺人凑双打"),
    ("2025-09-02T22:10:00", "them", "我老家在温州，回去就是吃海鲜"),
    ("2025-09-02T22:12:00", "me", "温州海鲜确实便宜"),
    ("2025-10-30T18:20:00", "them", "11 月 8 号我生日，别忘了我哈哈"),
    ("2025-10-30T18:22:00", "me", "记下了，想要什么"),
    ("2025-10-30T18:25:00", "them", "别送贵的，我最近在断舍离"),
    ("2026-01-06T09:12:00", "them", "新年第一个项目上线了，连续加了两周班"),
    ("2026-01-06T09:15:00", "me", "辛苦了，注意身体"),
    ("2026-03-14T20:40:00", "them", "最近在学做面包，失败了三次"),
    ("2026-03-14T20:42:00", "me", "失败三次也算有进步"),
    ("2026-04-22T13:00:00", "them", "我准备明年去读个在职研究生，先攒学费"),
    ("2026-04-22T13:05:00", "me", "这个方向挺好"),
]

FACTS = [
    ("家乡", "温州", 0.95, "2025-09-02T22:10:00", "我老家在温州"),
    ("所在城市", "杭州（2025 年 7 月搬到滨江）", 0.9, "2025-06-11T21:40:00", "下个月准备搬到滨江那边"),
    ("公司", "杭州一家跨境电商公司", 0.9, "2025-04-02T12:30:00", "我在杭州一家做跨境电商的公司上班"),
    ("饮食忌口", "不吃香菜", 0.95, "2025-03-08T20:15:00", "就是我不吃香菜"),
    ("宠物", "橘猫「年糕」", 0.9, "2025-05-20T19:02:00", "我养了只橘猫叫年糕"),
    ("活动偏好", "打羽毛球（双打）", 0.9, "2025-07-19T10:08:00", "我们这边缺人凑双打"),
    ("知识偏好", "在职研究生方向", 0.8, "2026-04-22T13:00:00", "准备明年去读个在职研究生"),
    ("生日", "11 月 8 日", 0.95, "2025-10-30T18:20:00", "11 月 8 号我生日"),
]


def _existing(conn: sqlite3.Connection) -> int | None:
    row = conn.execute(
        "select id from contacts where primary_name = ? and archived = 0 limit 1", (DEMO_NAME,)
    ).fetchone()
    return int(row["id"]) if row else None


@router.post("/seed")
def seed(conn: sqlite3.Connection = Depends(get_conn)):
    existing = _existing(conn)
    if existing is not None:
        return {"contact_id": existing, "created": False}

    contact_id = rc.create_contact(conn, DEMO_NAME)
    conn.execute(
        "update contacts set tags_json = ?, tier = 'unknown', is_demo = 1 where id = ?",
        (json.dumps([DEMO_TAG], ensure_ascii=False), contact_id),
    )
    conn.commit()

    source_id = rs.get_or_create_source(conn, "demo", "内置示例")
    rm.insert_messages(conn, contact_id, source_id, MESSAGES)
    for field, value, confidence, ts, quote in FACTS:
        rf.insert_fact(conn, contact_id, field, value, confidence, quote, ts, "active")
    rt.add_note(conn, contact_id, "示例记录：见面聊过羽毛球和面包，别送贵重礼物。")
    rfu.refresh_last_contact(conn, contact_id)
    return {"contact_id": contact_id, "created": True}


@router.delete("/seed")
def remove(conn: sqlite3.Connection = Depends(get_conn)):
    existing = _existing(conn)
    if existing is None:
        return {"deleted": False}
    rc.delete_contact(conn, existing, purge_messages=True)
    return {"deleted": True}
