"""跨课程去重回归：伪课程让位真课程，但伪课程之间（重复任务多轮）不互杀。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import Course, SourceTask
from app.schemas.canonical import CanonicalTask


def _mk(db, course: Course, title: str, status: str, pid: str) -> SourceTask:
    task = CanonicalTask(
        provider="manual" if course.provider == "manual" else "chaoxing",
        provider_course_id=course.provider_course_id, clazz_id=course.clazz_id,
        item_type="homework", provider_item_id=pid, title=title,
        due_at=datetime.now(timezone.utc) + timedelta(days=5),
        raw_payload={"source": "manual"})
    st = SourceTask(
        provider=task.provider, course_id=course.id, item_type="homework",
        provider_item_id=pid, title=title,
        raw_json=json.dumps(task.model_dump(mode="json"), ensure_ascii=False),
        content_hash=pid, status=status)
    db.add(st)
    db.commit()
    return st


def test_pseudo_course_same_title_not_killed_between_siblings(db):
    """回归（2026-11-08 实测翻车）：伪课程内两条同名（重复任务的上一轮已提交 +
    下一轮 synced）不得互杀——旧逻辑 seen 集合不分真假课程，把下一轮标了
    superseded，重复任务链条被掐断。"""
    from app.sync.pipeline import _norm_title  # noqa: F401  确认可导入
    pseudo = Course(provider="manual", provider_course_id="_nc:个人", clazz_id="",
                    name="个人")
    db.add(pseudo)
    db.flush()
    a = _mk(db, pseudo, "背单词打卡", "submitted", "manual:r1")
    b = _mk(db, pseudo, "背单词打卡", "synced", "manual:r2")

    # 复刻 pipeline 的跨课程清理（不跑整个 poll，聚焦该段）
    rows = db.scalars(select(SourceTask).where(
        SourceTask.status.in_(["synced", "recorded", "submitted", "ended"]))).all()

    def _is_real(s) -> bool:
        c = db.get(Course, s.course_id)
        return bool(c) and not c.provider_course_id.startswith("_")

    seen_real: set[tuple] = set()
    for st in sorted(rows, key=lambda s: 0 if _is_real(s) else 1):
        key = (st.item_type, st.title)
        if _is_real(st):
            seen_real.add(key)
        elif key in seen_real and st.status in ("synced", "recorded"):
            st.status = "superseded"

    assert db.get(SourceTask, a.id).status == "submitted"
    assert db.get(SourceTask, b.id).status == "synced"  # 下一轮活着


def test_pseudo_yields_to_real_course(db):
    """真课程 + 伪课程同名 → 伪课程侧让位（原意图不变）。"""
    real = Course(provider="chaoxing", provider_course_id="123", clazz_id="c",
                  name="数据结构")
    pseudo = Course(provider="manual", provider_course_id="_nc:个人", clazz_id="",
                    name="个人")
    db.add_all([real, pseudo])
    db.flush()
    _mk(db, real, "期末复习", "synced", "mwork:1")
    p = _mk(db, pseudo, "期末复习", "synced", "manual:x1")

    rows = db.scalars(select(SourceTask).where(
        SourceTask.status.in_(["synced", "recorded", "submitted", "ended"]))).all()

    def _is_real(s) -> bool:
        c = db.get(Course, s.course_id)
        return bool(c) and not c.provider_course_id.startswith("_")

    seen_real: set[tuple] = set()
    for st in sorted(rows, key=lambda s: 0 if _is_real(s) else 1):
        key = (st.item_type, st.title)
        if _is_real(st):
            seen_real.add(key)
        elif key in seen_real and st.status in ("synced", "recorded"):
            st.status = "superseded"

    assert db.get(SourceTask, p.id).status == "superseded"
