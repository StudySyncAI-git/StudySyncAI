"""专注会话统计（FR-9）：北京时区分日、热度分档、连续打卡 streak、增删查。"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from app.focus_service import (
    delete_session,
    level_of,
    record_session,
    sessions_page,
    stats_payload,
)
from app.models import utcnow

BJ = timezone(timedelta(hours=8))


def _bj_today() -> datetime.date:
    return utcnow().replace(tzinfo=UTC).astimezone(BJ).date()


def _ms_at(d: datetime.date, h: int = 12, m: int = 0) -> int:
    """北京日期某时刻 → epoch 毫秒。"""
    return int(datetime(d.year, d.month, d.day, h, m,
                        tzinfo=BJ).timestamp() * 1000)


def test_level_buckets():
    assert [level_of(x) for x in (0, 1, 29, 30, 59, 60, 119, 120, 300)] \
        == [0, 1, 1, 2, 2, 3, 3, 4, 4]


def test_today_week_total(db):
    record_session(db, duration_min=25)
    record_session(db, duration_min=40)
    s = stats_payload(db)
    assert s["today_min"] == 65
    assert s["week_min"] == 65
    assert s["total_min"] == 65
    assert s["sessions"] == 2
    assert s["active_days"] == 1
    assert s["streak"] == 1
    assert len(s["heatmap"]) == 182
    assert s["heatmap"][-1]["minutes"] == 65
    assert s["heatmap"][-1]["level"] == 3
    assert s["heatmap"][-1]["sessions"] == 2


def test_bj_day_boundary(db):
    """北京今天 00:30（= UTC 昨天 16:30）的深夜学习必须归入北京今天。"""
    t = _bj_today()
    record_session(db, duration_min=30, started_ms=_ms_at(t, 0, 30))
    s = stats_payload(db)
    assert s["today_min"] == 30
    assert s["heatmap"][-1]["minutes"] == 30
    assert s["heatmap"][-2]["minutes"] == 0  # UTC 同日 ≠ 北京日


def test_streak_survives_empty_today(db):
    """今天还没学：连续天数从昨天起算，不被归零（打卡产品惯例）。"""
    t = _bj_today()
    for i in (1, 2, 3):
        record_session(db, duration_min=20, started_ms=_ms_at(t - timedelta(days=i)))
    s = stats_payload(db)
    assert s["today_min"] == 0
    assert s["streak"] == 3


def test_best_streak_skips_gap(db):
    base = _bj_today() - timedelta(days=10)
    for off in (0, 1, 3, 4):  # 两天连续 × 2 段，中间断一天
        record_session(db, duration_min=15, started_ms=_ms_at(base + timedelta(days=off)))
    s = stats_payload(db)
    assert s["best_streak"] == 2
    assert s["streak"] == 0  # 最近一天（今天-6）无记录


def test_sessions_page_and_delete(db):
    fs = record_session(db, duration_min=45, note="线代复习")
    p = sessions_page(db)
    assert p["total"] == 1
    assert p["items"][0]["duration_min"] == 45
    assert p["items"][0]["note"] == "线代复习"
    assert p["items"][0]["started_at"].endswith("Z")
    assert delete_session(db, fs.id) is True
    assert stats_payload(db)["sessions"] == 0
    assert delete_session(db, fs.id) is False
