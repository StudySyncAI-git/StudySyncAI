"""任务中心聚合（FR-8 V1.2）：local/todo/both 三模式。"""
from __future__ import annotations

import json

import app.api.routes as routes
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


def test_center_sort_uses_parsed_time_not_string():
    """混合 Z / 纯日期 / 带时区偏移的截止时间按真实时间升序，无截止沉底。"""
    items = [
        {"key": "a", "done": False, "due_at": "2026-12-06T07:00:00Z"},
        {"key": "b", "done": False, "due_at": "2026-12-06T00:00:00.0000000"},
        {"key": "c", "done": False, "due_at": "2026-12-05T23:00:00+08:00"},
        {"key": "d", "done": False, "due_at": None},
    ]
    assert [i["key"] for i in sorted(items, key=center_mod._sort_key)] == ["c", "b", "a", "d"]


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


# ---------------- 拖拽改期 / To Do 导入（V1.2 锦上添花） ----------------


def _mk_manual(db, *, title: str, due: str | None = None) -> SourceTask:
    """手动任务：provider=manual，raw_json 是合法的 CanonicalTask 序列化。"""
    c = db.query(Course).filter_by(provider="manual", name="手动添加").first()
    if c is None:
        c = Course(provider="manual", provider_course_id="_nc:手动添加",
                   clazz_id="", name="手动添加")
        db.add(c)
        db.commit()
    raw = {"provider": "manual", "provider_course_id": "_nc:手动添加",
           "clazz_id": "", "item_type": "homework",
           "provider_item_id": f"manual:{title}", "title": title,
           "due_at": due, "importance": "normal", "raw_payload": {"source": "manual"}}
    st = SourceTask(provider="manual", course_id=c.id, item_type="homework",
                    provider_item_id=f"manual:{title}", title=title,
                    raw_json=json.dumps(raw, ensure_ascii=False),
                    content_hash="h-" + title, status="synced")
    db.add(st)
    db.commit()
    return st


def _patch_graph(monkeypatch, fake):
    """三个新端点都在函数内 import GraphClient → 打在源头模块上。"""
    monkeypatch.setattr("app.sync.graph_client.GraphClient", lambda s: fake)


def test_task_due_manual_updates_local_and_pushes_todo(db, fake_graph, monkeypatch):
    """拖拽改期（手动任务）：raw_json 的 due_at 改成北京当天 23:59 的 UTC，并重推 To Do。"""
    st = _mk_manual(db, title="背单词")
    _map(db, st, "t1")
    fake_graph.tasks["t1"] = {"id": "t1", "title": "背单词", "status": "notStarted"}
    monkeypatch.setattr(routes, "make_session", lambda: db)
    _patch_graph(monkeypatch, fake_graph)

    r = routes.center_task_due({"st_id": st.id, "due_date": "2026-11-10"})
    assert r["ok"] is True and r["pushed"] is True
    assert r["due_at"] == "2026-11-10T15:59:00+00:00"  # 北京 23:59 → UTC 15:59
    assert len(fake_graph.updated) == 1
    assert "2026-11-10T15:59" in str(fake_graph.updated[0][1])
    st2 = db.get(SourceTask, st.id)
    # push 重推会把 raw_json 回写：pydantic 序列化 UTC 用 Z 后缀，语义相同
    assert json.loads(st2.raw_json)["due_at"].replace("Z", "+00:00") == r["due_at"]
    m = db.query(TodoTask).filter_by(source_task_id=st.id).one()
    assert m.last_synced_hash == st2.content_hash  # 重推后哈希对齐，下轮对账不重复推


def test_task_due_rejects_chaoxing(db, fake_graph, monkeypatch):
    """学习通任务不给拖：截止时间以老师设置为准（轮询会还原）。"""
    st = _mk(db, title="线代作业", due="2026-11-12T10:00:00")
    monkeypatch.setattr(routes, "make_session", lambda: db)
    r = routes.center_task_due({"st_id": st.id, "due_date": "2026-11-10"})
    assert r["ok"] is False and "学习通" in r["error"]


def test_task_due_clear_without_mapping(db, fake_graph, monkeypatch):
    """清空截止 + 无 To Do 映射：只改本地，不推远端。"""
    st = _mk_manual(db, title="无映射任务", due="2026-11-01T10:00:00")
    monkeypatch.setattr(routes, "make_session", lambda: db)
    _patch_graph(monkeypatch, fake_graph)
    r = routes.center_task_due({"st_id": st.id, "due_date": ""})
    assert r["ok"] is True and r["pushed"] is False and r["due_at"] is None


def test_todo_update_patches_remote_due(db, fake_graph, monkeypatch):
    """todo 任务拖拽改期：直接 PATCH 远端 dueDateTime；空 = 清空。"""
    monkeypatch.setattr(routes, "make_session", lambda: db)
    _patch_graph(monkeypatch, fake_graph)
    r = routes.center_todo_update(
        {"list_id": "list-1", "task_id": "t9", "due_date": "2026-11-12"})
    assert r["ok"] is True
    assert fake_graph.updated[-1][1]["dueDateTime"]["dateTime"] == "2026-11-12T12:00:00"
    r2 = routes.center_todo_update({"list_id": "list-1", "task_id": "t9", "due_date": ""})
    assert r2["ok"] is True
    assert fake_graph.updated[-1][1]["dueDateTime"] is None


def test_todo_import_creates_local_rows_idempotently(db, fake_graph, monkeypatch):
    """To Do 导入：建本地任务+映射；已完成/已映射跳过；重复执行幂等。"""
    st = _mk(db, title="已映射的本地任务")
    _map(db, st, "t1")
    fake_graph.tasks["t1"] = {"id": "t1", "title": "已映射的本地任务", "status": "notStarted"}
    fake_graph.tasks["t2"] = {"id": "t2", "title": "手机上建的待办", "status": "notStarted",
                              "dueDateTime": {"dateTime": "2026-11-20T00:00:00"}}
    fake_graph.tasks["t3"] = {"id": "t3", "title": "已完成的", "status": "completed"}
    monkeypatch.setattr(routes, "make_session", lambda: db)
    _patch_graph(monkeypatch, fake_graph)

    r = routes.center_todo_import({"list_id": "list-1"})
    assert r["ok"] is True
    assert r["imported"] == 1 and r["skipped"] == 2
    assert r["course"] == "任务"
    st2 = db.query(SourceTask).filter_by(provider="todo").one()
    assert st2.item_type == "todo" and st2.status == "synced"
    raw = json.loads(st2.raw_json)
    assert raw["title"] == "手机上建的待办"
    assert raw["due_at"].startswith("2026-11-20T15:59")  # 北京 23:59 → UTC
    m = db.query(TodoTask).filter_by(ms_task_id="t2").one()
    assert m.source_task_id == st2.id and m.last_synced_hash == st2.content_hash

    r2 = routes.center_todo_import({"list_id": "list-1"})  # 再导一次全跳过
    assert r2["imported"] == 0 and r2["skipped"] == 3


def test_payload_carries_provider(db, fake_graph, monkeypatch):
    """Item 带 provider：前端据此判断能否拖拽改期。"""
    _mk(db, title="学习通作业", due="2026-11-12T10:00:00")
    _mk_manual(db, title="手动任务")
    r = _payload(db, fake_graph, "local", monkeypatch)
    prov = {i["title"]: i["provider"] for i in r["items"]}
    assert prov["学习通作业"] == "chaoxing"
    assert prov["手动任务"] == "manual"
