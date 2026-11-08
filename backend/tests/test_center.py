"""任务中心聚合（FR-8 V1.2）：local/todo/both 三模式。"""
from __future__ import annotations

import json

import app.sync.center as center_mod
from app.models import Course, SourceTask, TodoTask
from app.sync.center import center_payload


class _Settings:
    todo_list_name = "StudySync"


def _mk(db, *, title: str, status: str = "synced", due: str | None = None,
        item_type: str = "homework", course: str = "线性代数", url: str | None = None,
        recurrence: str = "") -> SourceTask:
    c = db.query(Course).filter_by(name=course).first()
    if c is None:
        c = Course(provider="chaoxing", provider_course_id=course + "c",
                   clazz_id=course + "k", name=course)
        db.add(c)
        db.commit()
    st = SourceTask(
        provider="chaoxing", course_id=c.id, item_type=item_type,
        provider_item_id=title, title=title,
        raw_json=json.dumps({"due_at": due, "url": url}, ensure_ascii=False),
        content_hash=title, status=status, recurrence=recurrence)
    db.add(st)
    db.commit()
    return st


def _map(db, st: SourceTask, ms_task_id: str) -> None:
    db.add(TodoTask(source_task_id=st.id, ms_list_id="list-1", ms_task_id=ms_task_id))
    db.commit()


def _payload(db, fake, mode: str, monkeypatch) -> dict:
    monkeypatch.setattr(center_mod, "GraphClient", lambda s: fake)
    return center_payload(db, _Settings(), mode)


def test_local_mode_excludes_deleted_and_sorts(db, fake_graph, monkeypatch):
    """local：deleted/superseded 排除；未完成在前、截止升序。"""
    _mk(db, title="已完成的作业", status="submitted", due="2026-11-01T10:00:00")
    _mk(db, title="后截止", due="2026-12-01T10:00:00")
    _mk(db, title="先截止", due="2026-11-12T10:00:00")
    _mk(db, title="被删除的", status="deleted", due="2026-11-05T10:00:00")

    r = _payload(db, fake_graph, "local", monkeypatch)
    assert r["mode"] == "local"
    titles = [i["title"] for i in r["items"]]
    assert titles == ["先截止", "后截止", "已完成的作业"]  # 未完成在前，无 deleted
    assert r["total_active"] == 2


def test_both_dedupes_mapped_and_keeps_todo_only(db, fake_graph, monkeypatch):
    """both：已映射 ms_task_id 的远端任务并入本地条目；未映射的 todo-only 保留。"""
    st = _mk(db, title="本地任务A", due="2026-11-12T10:00:00")
    _map(db, st, "t1")
    fake_graph.tasks["t1"] = {"id": "t1", "title": "本地任务A", "status": "notStarted"}
    fake_graph.tasks["t2"] = {"id": "t2", "title": "纯To Do任务", "status": "notStarted",
                              "importance": "high",
                              "dueDateTime": {"dateTime": "2026-11-15T00:00:00.0000000"}}

    r = _payload(db, fake_graph, "both", monkeypatch)
    assert r["authed"] is True
    assert r["lists"] == [{"id": "list-1", "name": "任务"}]
    keys = [i["key"] for i in r["items"]]
    assert keys == [f"L{st.id}", "T:list-1:t2"]  # t1 不重复出现
    todo_only = r["items"][1]
    assert todo_only["source"] == "todo"
    assert todo_only["important"] is True
    assert todo_only["due_at"].startswith("2026-11-15")
    assert todo_only["list_name"] == "任务"
    # 本地条目带映射信息 + url
    assert r["items"][0]["ms_task_id"] == "t1"


def test_todo_mode_returns_remote_only(db, fake_graph, monkeypatch):
    _mk(db, title="本地任务", due="2026-11-12T10:00:00")
    fake_graph.tasks["t9"] = {"id": "t9", "title": "远端任务", "status": "completed",
                              "completedDateTime": {"dateTime": "2026-11-08T03:00:00Z"}}

    r = _payload(db, fake_graph, "todo", monkeypatch)
    assert [i["title"] for i in r["items"]] == ["远端任务"]
    assert r["items"][0]["done"] is True
    assert r["items"][0]["completed_at"].startswith("2026-11-08")


def test_unauthed_both_falls_back_to_local(db, fake_graph, monkeypatch):
    """未授权：both 降级为本地数据，不报错（FR-8 验收：无微软账号可用）。"""
    fake_graph.has_refresh_token = lambda: False
    _mk(db, title="本地任务", due="2026-11-12T10:00:00")
    fake_graph.tasks["t3"] = {"id": "t3", "title": "远端", "status": "notStarted"}

    r = _payload(db, fake_graph, "both", monkeypatch)
    assert r["authed"] is False
    assert r["lists"] == []
    assert [i["title"] for i in r["items"]] == ["本地任务"]


def test_invalid_mode_normalizes(db, fake_graph, monkeypatch):
    r = _payload(db, fake_graph, "乱写的", monkeypatch)
    assert r["mode"] == "both"
