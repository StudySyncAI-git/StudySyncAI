"""重复任务（recurrence）+ 自定义提醒档位（reminder_minutes）测试。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from app.models import SourceTask, UserSetting
from app.schemas.canonical import CanonicalTask
from app.sync.recurrence import advance, spawn_for_task, sweep
from app.sync.reminders import stage_label, stages_for


def _mk_task(db, due_at: datetime | None, recurrence: str = "daily",
             reminder_minutes: str = "", status: str = "synced") -> SourceTask:
    _mk_task.seq = getattr(_mk_task, "seq", 0)  # type: ignore[attr-defined]
    """直接造一条手动任务（含 raw_json，绕开 push 以聚焦 recurrence 逻辑）。"""
    from sqlalchemy import select

    from app.models import Course

    c = db.scalar(select(Course).where(Course.provider == "manual",
                                       Course.provider_course_id == "_nc:个人"))
    if c is None:
        c = Course(provider="manual", provider_course_id="_nc:个人", clazz_id="",
                   name="个人")
        db.add(c)
        db.flush()
    _mk_task.seq += 1  # type: ignore[attr-defined]
    pid = f"manual:test{_mk_task.seq:03d}"  # type: ignore[attr-defined]
    task = CanonicalTask(
        provider="manual", provider_course_id="_nc:个人", clazz_id="",
        item_type="homework", provider_item_id=pid,
        title="背单词", due_at=due_at,
        raw_payload={"source": "manual"})
    st = SourceTask(
        provider="manual", course_id=c.id, item_type="homework",
        provider_item_id=pid, title=task.title,
        raw_json=json.dumps(task.model_dump(mode="json"), ensure_ascii=False),
        content_hash="h1", status=status, recurrence=recurrence,
        reminder_minutes=reminder_minutes)
    db.add(st)
    db.commit()
    return st


# ---------------- advance（周期推进与钳制）----------------

def test_advance_month_clamps_day():
    d = datetime(2026, 1, 31, 18, 0, tzinfo=timezone.utc)
    assert advance(d, "monthly").day == 28  # 2026 年 2 月
    assert (advance(d, "monthly").year, advance(d, "monthly").month) == (2026, 2)


def test_advance_yearly_leap():
    d = datetime(2024, 2, 29, tzinfo=timezone.utc)
    assert advance(d, "yearly") == datetime(2025, 2, 28, tzinfo=timezone.utc)
    assert advance(d, "yearly", 4) == datetime(2028, 2, 29, tzinfo=timezone.utc)


def test_advance_weekly_daily():
    d = datetime(2026, 11, 8, 9, 0, tzinfo=timezone.utc)
    assert advance(d, "daily") == d + timedelta(days=1)
    assert advance(d, "weekly") == d + timedelta(weeks=1)


# ---------------- 生成下一轮 ----------------

def test_spawn_next_on_complete(db, fake_graph):
    due = datetime.now(timezone.utc) - timedelta(hours=2)  # 本轮已过期
    st = _mk_task(db, due)
    st.status = "submitted"
    db.commit()

    new_id = spawn_for_task(db, st, fake_graph)
    assert new_id is not None
    new_st = db.get(SourceTask, new_id)
    # 下一轮在本轮截止 + 1 天，且必在未来（错过即跳过）
    raw_due = datetime.fromisoformat(json.loads(new_st.raw_json)["due_at"])
    assert raw_due > datetime.now(timezone.utc) + timedelta(hours=20)
    # 继承周期与提醒配置
    assert new_st.recurrence == "daily"
    # 已在 To Do 建待办
    assert len(fake_graph.created) == 1


def test_spawn_idempotent(db, fake_graph):
    st = _mk_task(db, datetime.now(timezone.utc) - timedelta(days=1))
    st.status = "submitted"
    db.commit()
    assert spawn_for_task(db, st, fake_graph) is not None
    assert spawn_for_task(db, st, fake_graph) is None  # 第二次幂等跳过
    assert len(fake_graph.created) == 1
    assert db.get(UserSetting, f"rc:{st.id}") is not None


def test_sweep_skips_non_recurring(db, fake_graph):
    st = _mk_task(db, datetime.now(timezone.utc), recurrence="")
    st.status = "submitted"
    db.commit()
    assert sweep(db, fake_graph) == 0
    assert fake_graph.created == []


# ---------------- 自定义提醒档位 ----------------

def test_stages_for_custom_and_default(db):
    st = _mk_task(db, None, reminder_minutes="[45,1440]")
    stages = stages_for(st)
    assert [s for s, _ in stages] == ["1440m", "45m"]
    assert stages[0][1] == timedelta(days=1)
    # 空 → 全局默认
    st2 = _mk_task(db, None, reminder_minutes="")
    assert [s for s, _ in stages_for(st2)] == ["3h", "2h", "1h", "15m"]
    # 坏数据 → 退回默认（不抛）
    st3 = _mk_task(db, None, reminder_minutes="not-json")
    assert stages_for(st3) == stages_for(st2)


def test_stage_label():
    assert stage_label("3h") == "3 小时"
    assert stage_label("15m") == "15 分钟"
    assert stage_label("180m") == "3 小时"
    assert stage_label("45m") == "45 分钟"
    assert stage_label("weird") == "weird"
