"""同步引擎核心行为测试：幂等创建、变更更新不新建、公告过滤、课程粒度。"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Course, TodoTask
from app.providers.mock import MockProvider
from app.sync.engine import SyncEngine, compute_reminder


def _push_all(db: Session, graph: Any, bump: bool = False):
    engine = SyncEngine(db, graph, "StudySync")
    provider = MockProvider(bump_due=bump)
    results = []
    for course in provider.fetch_courses():
        for task in provider.fetch_tasks(course):
            results.append((task, engine.push(course, task)))
    return results


def _n(db: Session, model) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def test_create_once_then_idempotent(db, fake_graph):
    _push_all(db, fake_graph)
    _push_all(db, fake_graph)   # 完全相同的数据再推两轮
    _push_all(db, fake_graph)
    assert len(fake_graph.created) == 6      # 2 门课 × (2 作业 + 1 考试)，仅创建一次
    assert len(fake_graph.updated) == 0
    assert _n(db, TodoTask) == 6


def test_due_change_updates_not_duplicates(db, fake_graph):
    _push_all(db, fake_graph, bump=False)    # hw-002 截止 = +3 天
    _push_all(db, fake_graph, bump=True)     # hw-002 延期到 +6 天（模拟老师改时间）
    assert len(fake_graph.created) == 6      # 无新建
    assert len(fake_graph.updated) == 2      # 每门课 1 条 hw-002 被 PATCH
    assert _n(db, TodoTask) == 6             # 映射仍 6 条，零重复
    _, patch = fake_graph.updated[0]         # FR-3.10：截止与提醒双写
    assert "dueDateTime" in patch and "reminderDateTime" in patch


def test_notice_never_reaches_todo(db, fake_graph):
    results = _push_all(db, fake_graph)
    notice_results = [r for t, r in results if t.item_type == "notice"]
    assert all(r.action == "skipped" for r in notice_results)
    assert all("[通知]" not in payload.get("title", "")
               for _, payload in fake_graph.created)


def test_course_clazz_granularity(db, fake_graph):
    _push_all(db, fake_graph)
    db.add_all([
        Course(provider="x", provider_course_id="9999", clazz_id="A", name="课"),
        Course(provider="x", provider_course_id="9999", clazz_id="B", name="课"),
    ])
    db.commit()
    rows = db.execute(select(Course).where(Course.provider_course_id == "9999")).all()
    assert len(rows) == 2                     # 同 courseid 不同 clazz = 两个教学班


def test_reminder_rule():
    due = datetime(2026, 11, 10, 23, 55)
    assert compute_reminder("homework", due) + timedelta(hours=24) == due
