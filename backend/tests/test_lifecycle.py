"""V0.4 生命周期测试：撤回三策略 / 自然结束 / 失败重试 / 对账。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import SourceTask, SyncRecord, TodoTask
from app.providers.mock import MockProvider
from app.schemas.canonical import CanonicalCourse, CanonicalTask
from app.sync.engine import SyncEngine

UTC = timezone.utc
COURSE = CanonicalCourse(provider="mock", provider_course_id="1", clazz_id="a",
                         name="测试课程")


def _task(item_id="hw-1", due_days=3) -> CanonicalTask:
    return CanonicalTask(
        provider="mock", provider_course_id="1", clazz_id="a",
        item_type="homework", provider_item_id=item_id,
        title="某作业", due_at=datetime.now(UTC) + timedelta(days=due_days))


def _pushed(db, fake_graph, item_id="hw-1") -> SourceTask:
    engine = SyncEngine(db, fake_graph, "")
    engine.push(COURSE, _task(item_id))
    return db.scalars(select(SourceTask).where(
        SourceTask.provider_item_id == item_id)).one()


# ---------------- 撤回 ----------------

def test_withdrawn_mark_completed(db, fake_graph):
    st = _pushed(db, fake_graph)
    engine = SyncEngine(db, fake_graph, "")
    r = engine.handle_withdrawn(st, "mark_completed")
    assert r.action == "skipped"
    tid, patch = fake_graph.updated[-1]
    assert patch["status"] == "completed" and "[已撤回]" in patch["title"]
    assert patch["isReminderOn"] is False
    assert st.status == "withdrawn"


def test_withdrawn_delete_strategy(db, fake_graph):
    st = _pushed(db, fake_graph, "hw-2")
    engine = SyncEngine(db, fake_graph, "")
    engine.handle_withdrawn(st, "delete_todo")
    assert len(fake_graph.deleted) == 1
    assert st.status == "withdrawn"


def test_withdrawn_keep_strategy(db, fake_graph):
    st = _pushed(db, fake_graph, "hw-3")
    n_updates = len(fake_graph.updated)
    SyncEngine(db, fake_graph, "").handle_withdrawn(st, "keep")
    assert len(fake_graph.updated) == n_updates   # 不动 To Do
    assert st.status == "withdrawn"


def test_close_ended_no_tag(db, fake_graph):
    st = _pushed(db, fake_graph, "hw-4")
    SyncEngine(db, fake_graph, "").close_ended(st)
    _, patch = fake_graph.updated[-1]
    assert patch["status"] == "completed" and "[已撤回]" not in patch.get("title", "")


# ---------------- 失败重试 ----------------

def test_retry_backoff_and_success(db, fake_graph):
    fake_graph.fail_next = True
    engine = SyncEngine(db, fake_graph, "")
    r = engine.push(COURSE, _task("hw-5"))
    assert r.action == "error"
    rec = db.scalars(select(SyncRecord).where(
        SyncRecord.status == "failed")).one()
    assert rec.next_retry_at is not None          # 失败即排定退避

    rec.next_retry_at = datetime.utcnow() - timedelta(minutes=1)  # 模拟到期
    db.commit()
    stats = SyncEngine(db, fake_graph, "").retry_failed()
    assert stats["resolved"] == 1                 # 网络恢复 → 重试成功
    assert len(fake_graph.created) == 1           # 只创建一次，无重复
    assert rec.status == "resolved"


def test_retry_exhausted_to_manual(db, fake_graph):
    fake_graph.fail_next = True
    engine = SyncEngine(db, fake_graph, "")
    engine.push(COURSE, _task("hw-6"))
    st = db.scalars(select(SourceTask).where(
        SourceTask.provider_item_id == "hw-6")).one()
    rec = db.scalars(select(SyncRecord).where(
        SyncRecord.status == "failed")).one()
    rec.attempt = 6                               # 已超退避次数
    rec.next_retry_at = datetime.utcnow() - timedelta(minutes=1)
    fake_graph.fail_next = True                   # 本次重试仍然失败
    db.commit()
    stats = SyncEngine(db, fake_graph, "").retry_failed()
    assert stats["exhausted"] == 1
    assert st.status == "retry_exhausted"         # 转人工
    assert rec.next_retry_at is None


# ---------------- 对账 ----------------

def test_reconcile_respects_remote_delete(db, fake_graph):
    st = _pushed(db, fake_graph, "hw-7")
    m = db.scalars(select(TodoTask).where(
        TodoTask.source_task_id == st.id)).one()
    fake_graph.tasks.pop(m.ms_task_id)            # 用户在 To Do 端删除
    stats = SyncEngine(db, fake_graph, "").reconcile(mode="full")
    assert stats["deleted"] == 1
    assert m.remote_status == "deleted" and m.status == "orphaned"
    # 尊重用户操作：不复活（不再创建）
    assert len(fake_graph.created) == 1


def test_reconcile_detects_remote_complete(db, fake_graph):
    st = _pushed(db, fake_graph, "hw-8")
    m = db.scalars(select(TodoTask).where(
        TodoTask.source_task_id == st.id)).one()
    fake_graph.tasks[m.ms_task_id]["status"] = "completed"  # 用户手动勾选完成
    stats = SyncEngine(db, fake_graph, "").reconcile(mode="full")
    assert stats["completed"] == 1
    assert m.remote_status == "completed"
