"""FR-3.11 已提交过滤：不建待办 + 后续提交自动完成。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import SourceTask, TodoTask
from app.schemas.canonical import CanonicalCourse, CanonicalTask
from app.sync.engine import SyncEngine

UTC = timezone.utc
COURSE = CanonicalCourse(provider="chaoxing", provider_course_id="1", clazz_id="a",
                         name="高数")


def _task(item_id="examlist:abc", submitted=False) -> CanonicalTask:
    due = datetime.now(UTC) + timedelta(days=1)
    return CanonicalTask(
        provider="chaoxing", provider_course_id="1", clazz_id="a",
        item_type="quiz", provider_item_id=item_id, title="第二章章测",
        due_at=due, exam_start_at=due, exam_end_at=due + timedelta(hours=2),
        raw_payload={"submitted": submitted,
                     "submit_state": "已交" if submitted else "未交"})


def test_submitted_never_creates_todo(db, fake_graph):
    r = SyncEngine(db, fake_graph, "").push(COURSE, _task(submitted=True))
    assert r.action == "skipped" and "已提交" in r.detail
    assert len(fake_graph.created) == 0
    st = db.scalars(select(SourceTask)).one()
    assert st.status == "submitted"


def test_unsubmitted_creates_normally(db, fake_graph):
    SyncEngine(db, fake_graph, "").push(COURSE, _task(submitted=False))
    assert len(fake_graph.created) == 1
    st = db.scalars(select(SourceTask)).one()
    assert st.status == "synced"


def test_later_submission_completes_todo(db, fake_graph):
    SyncEngine(db, fake_graph, "").push(COURSE, _task(submitted=False))
    st = db.scalars(select(SourceTask)).one()
    engine = SyncEngine(db, fake_graph, "")
    r = engine.mark_submitted(st)
    assert r.action == "skipped"
    tid, patch = fake_graph.updated[-1]
    assert patch["status"] == "completed" and patch["isReminderOn"] is False
    m = db.scalars(select(TodoTask)).one()
    assert m.remote_status == "completed" and st.status == "submitted"
    # 幂等：重复调用不产生第二次 update
    n = len(fake_graph.updated)
    engine.mark_submitted(st)
    assert len(fake_graph.updated) == n
