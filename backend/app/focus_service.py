"""专注统计（FR-9）：日聚合、热度分档、连续打卡 streak、热力图数据。

设计要点：
- DB 存 naive UTC；用户视角按北京时间（Asia/Shanghai）分日——学生深夜
  11 点半学习，按 UTC 分日会被算进"昨天下午"的格子里，热力图就失真了。
- 数据量小（每天几条会话），直接 Python 聚合，避开 SQL 日期函数的时区坑。
- streak：今天还没学不打断连续（从昨天起算），这是打卡类产品的惯例，
  否则每天早上 streak 归零很挫败。
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.models import Course, FocusSession, utcnow

BJ = ZoneInfo("Asia/Shanghai")
MAX_DAYS = 366


def _bj_date(dt_utc: datetime) -> date:
    return dt_utc.replace(tzinfo=timezone.utc).astimezone(BJ).date()


def level_of(minutes: int) -> int:
    """热度分档 0~4（GitHub Contribution 风格：空 + 4 档递深）。"""
    if minutes <= 0:
        return 0
    if minutes < 30:
        return 1
    if minutes < 60:
        return 2
    if minutes < 120:
        return 3
    return 4


def _daily(db) -> tuple[dict[str, int], dict[str, int]]:
    """→ (北京日期 → 分钟数, 北京日期 → 会话数)。"""
    mins: dict[str, int] = {}
    cnts: dict[str, int] = {}
    for started_at, dur in db.execute(
            select(FocusSession.started_at, FocusSession.duration_min)).all():
        k = _bj_date(started_at).isoformat()
        mins[k] = mins.get(k, 0) + int(dur)
        cnts[k] = cnts.get(k, 0) + 1
    return mins, cnts


def _streak_from(daily: dict[str, int], start: date) -> int:
    n = 0
    while daily.get(start.isoformat(), 0) > 0:
        n += 1
        start -= timedelta(days=1)
    return n


def _best_streak(daily: dict[str, int]) -> int:
    best = run = 0
    prev: date | None = None
    for k in sorted(daily):
        if daily[k] <= 0:
            continue
        d = date.fromisoformat(k)
        run = run + 1 if (prev is not None and (d - prev).days == 1) else 1
        best = max(best, run)
        prev = d
    return best


def stats_payload(db, days: int = 182) -> dict:
    days = max(7, min(days, MAX_DAYS))
    mins, cnts = _daily(db)
    today = datetime.now(BJ).date()
    cells: list[dict] = []
    week_min = 0
    for i in range(days - 1, -1, -1):
        d = today - timedelta(days=i)
        m = mins.get(d.isoformat(), 0)
        if i < 7:
            week_min += m
        cells.append({"date": d.isoformat(), "minutes": m,
                      "sessions": cnts.get(d.isoformat(), 0),
                      "level": level_of(m)})
    streak = _streak_from(mins, today)
    if streak == 0 and mins.get(today.isoformat(), 0) == 0:
        streak = _streak_from(mins, today - timedelta(days=1))
    total_sessions = db.scalar(
        select(func.count()).select_from(FocusSession)) or 0
    return {
        "today_min": mins.get(today.isoformat(), 0),
        "week_min": week_min,
        "total_min": sum(mins.values()),
        "sessions": total_sessions,
        "active_days": sum(1 for v in mins.values() if v > 0),
        "streak": streak,
        "best_streak": max(_best_streak(mins), streak),
        "days": days,
        "heatmap": cells,
    }


def record_session(db, *, duration_min: int, started_ms: int | None = None,
                   course_id: int | None = None, note: str = "") -> FocusSession:
    """started_ms：epoch 毫秒（前端补录用，北京时间戳原样转 UTC）。"""
    started = (datetime.fromtimestamp(started_ms / 1000, tz=timezone.utc)
               .replace(tzinfo=None) if started_ms else utcnow())
    fs = FocusSession(started_at=started, duration_min=duration_min,
                      course_id=course_id or None,
                      note=(note or "").strip()[:200])
    db.add(fs)
    db.commit()
    return fs


def delete_session(db, sid: int) -> bool:
    fs = db.get(FocusSession, sid)
    if fs is None:
        return False
    db.delete(fs)
    db.commit()
    return True


def sessions_page(db, page: int = 1, page_size: int = 20) -> dict:
    page, page_size = max(1, page), max(1, min(page_size, 100))
    total = db.scalar(select(func.count()).select_from(FocusSession)) or 0
    rows = db.execute(
        select(FocusSession)
        .order_by(FocusSession.started_at.desc(), FocusSession.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    cids = {r.course_id for r in rows if r.course_id}
    cmap = {c.id: c.name for c in db.scalars(
        select(Course).where(Course.id.in_(cids))).all()} if cids else {}
    return {
        "items": [{
            "id": r.id,
            "started_at": r.started_at.isoformat() + "Z",
            "duration_min": r.duration_min,
            "course": cmap.get(r.course_id, "") if r.course_id else "",
            "note": r.note or "",
        } for r in rows],
        "total": total, "page": page,
        "pages": max(1, math.ceil(total / page_size)),
    }
