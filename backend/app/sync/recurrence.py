"""重复任务（学微软 To Do）：完成即生成下一轮实例。

策略（本地管理，不用 Graph 服务端 recurrence——防双生成）：
  每个带周期的任务完成（submitted/ended）后，按「本轮截止时间 + 一个周期」
  生成新实例（新 SourceTask + 新 To Do 待办）；已错过的轮次直接跳到未来。
  UserSetting rc:{id} 记录已生成的轮次截止时间 → 幂等，重启/重复巡检不重生成。
  撤销完成（reopen）时清 marker，再次完成会重新生成（符合 To Do 直觉）。
"""
from __future__ import annotations

import calendar
import json
import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Course, SourceTask, UserSetting, utcnow

log = logging.getLogger("sync.recurrence")

RECURRENCE_LABEL = {"daily": "每天", "weekly": "每周",
                    "monthly": "每月", "yearly": "每年"}
MAX_ADVANCE = 500  # 跳过错过的轮次上限（防死循环；500 年/周足够）


def advance(dt: datetime, unit: str, n: int = 1) -> datetime:
    """按周期推进（月末/闰年钳制：1-31 +1月 → 2-28/29，2-29 +1年 → 2-28）。"""
    if unit == "daily":
        return dt + timedelta(days=n)
    if unit == "weekly":
        return dt + timedelta(weeks=n)
    if unit == "monthly":
        y = dt.year + (dt.month - 1 + n) // 12
        m = (dt.month - 1 + n) % 12 + 1
        return dt.replace(year=y, month=m,
                          day=min(dt.day, calendar.monthrange(y, m)[1]))
    if unit == "yearly":
        day = dt.day
        if (dt.month, dt.day) == (2, 29):
            day = 29 if calendar.isleap(dt.year + n) else 28
        return dt.replace(year=dt.year + n, day=day)
    raise ValueError(f"未知周期 {unit}")


def _due_of(st: SourceTask) -> datetime | None:
    """raw_json.due_at → aware UTC（存的是 isoformat，可能带或不带 tz）。"""
    try:
        raw = json.loads(st.raw_json or "{}").get("due_at")
        if not raw:
            return None
        d = datetime.fromisoformat(str(raw))
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def _next_due(st: SourceTask, now: datetime) -> datetime:
    """下一轮截止：本轮截止 + 周期；无截止时间则从完成时刻起算；跳过已错过轮次。"""
    base = _due_of(st) or now
    nxt = advance(base, st.recurrence)
    hops = 0
    while nxt <= now and hops < MAX_ADVANCE:
        nxt = advance(nxt, st.recurrence)
        hops += 1
    return nxt


def spawn_for_task(db: Session, st: SourceTask, graph=None) -> int | None:
    """为一个已完成的有周期任务生成下一轮（已生成过则跳过）。返回新任务 id。

    无论 To Do 是否连接都生成：graph=None 时新任务仅入库（recorded），
    在任务列表可见，不影响本地追踪。
    """
    if st.recurrence not in RECURRENCE_LABEL or \
            st.status not in ("submitted", "ended"):
        return None
    marker_key = f"rc:{st.id}"
    cur_due = _due_of(st)
    cur_sig = cur_due.isoformat() if cur_due else ""
    marker = db.get(UserSetting, marker_key)
    if marker is not None and marker.value == cur_sig:
        return None  # 本轮已生成过（幂等）

    from app.schemas.canonical import CanonicalCourse, CanonicalTask
    from app.sync.engine import SyncEngine

    s = None
    try:
        from app.core.config import get_settings
        s = get_settings()
    except Exception:  # noqa: BLE001  无配置环境（测试）也能走引擎
        pass
    engine = SyncEngine(db, graph, s.todo_list_name if s else "StudySync")

    now = datetime.now(timezone.utc)
    nxt = _next_due(st, now)
    try:
        old = json.loads(st.raw_json or "{}")
    except (ValueError, TypeError, json.JSONDecodeError):
        old = {}
    course = db.get(Course, st.course_id)
    course_name = course.name if course else "手动添加"
    task = CanonicalTask(
        provider=st.provider,
        provider_course_id=course.provider_course_id if course else f"_nc:{course_name}",
        clazz_id=course.clazz_id if course else "",
        item_type=st.item_type,          # type: ignore[arg-type]
        provider_item_id=f"manual:{uuid4().hex[:12]}",
        title=st.title[:60],
        description=old.get("description"),
        url=old.get("url"),
        due_at=nxt,
        importance="high" if st.item_type == "exam" else "normal",  # type: ignore[arg-type]
        raw_payload={"source": "manual", "recurrence_of": st.id})
    r = engine.push(
        CanonicalCourse(
            provider=st.provider,
            provider_course_id=task.provider_course_id,
            clazz_id=task.clazz_id, name=course_name),
        task)
    new_id = None
    if r.source_task_id:
        new_st = db.get(SourceTask, r.source_task_id)
        if new_st is not None:
            # 继承周期与自定义提醒，形成链条
            new_st.recurrence = st.recurrence
            new_st.reminder_minutes = st.reminder_minutes or ""
            new_id = new_st.id
    db.merge(UserSetting(key=marker_key, value=cur_sig, updated_at=utcnow()))
    db.commit()
    log.info("重复任务生成下一轮：%s → 截止 %s（新任务 #%s）",
             st.title[:40], nxt.astimezone().strftime("%m-%d %H:%M"), new_id)
    return new_id


def sweep(db: Session, graph=None) -> int:
    """巡检（调度器每分钟）：所有已完成且未生成过下一轮的有周期任务。"""
    n = 0
    rows = db.scalars(select(SourceTask).where(
        SourceTask.recurrence.in_(list(RECURRENCE_LABEL)),
        SourceTask.status.in_(["submitted", "ended"]))).all()
    for st in rows:
        try:
            if spawn_for_task(db, st, graph) is not None:
                n += 1
        except Exception:  # noqa: BLE001  单个失败不拖垮整轮巡检
            log.exception("生成下一轮失败：%s", st.title[:40])
    return n
