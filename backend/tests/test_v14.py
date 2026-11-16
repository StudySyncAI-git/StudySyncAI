"""V1.4 课程进度看板：任务点判定 / 全树分层 / 扫描路由。"""
from __future__ import annotations

import json
from types import SimpleNamespace

from app.providers.chaoxing import progress


def _course():
    return SimpleNamespace(provider_course_id="1", clazz_id="2", name="测试课")


def _cards_html(attachments: list[dict]) -> str:
    marg = json.dumps({"attachments": attachments}, ensure_ascii=False)
    return f"<html><script> mArg = {marg}; </script></html>"


def _att(t: str, name: str, with_job: bool) -> dict:
    prop: dict = {"name": name, "type": ".mp4" if t == "video" else ".pdf"}
    if with_job:
        prop["_jobid"] = "16" + "0" * 15
    return {"type": t, "property": json.dumps(prop, ensure_ascii=False)}


# ---------------- 任务点判定 ----------------

def test_node_taskpoints_counts_jobid_only(monkeypatch):
    """带 jobid/_jobid 的附件才算任务点；视频/文档/其他分桶。"""
    monkeypatch.setattr(progress, "_enter_course", lambda http, c: {"cpi": "9"})
    html = _cards_html([
        _att("video", "第一章.mp4", True),          # 任务点·视频
        _att("video", "非任务点视频.mp4", False),     # 不计
        _att("document", "讲义.pdf", True),          # 任务点·文档
        _att("document", "课件.pdf", False),         # 不计
        _att("read", "阅读材料", True),              # 任务点·其他
    ])
    fake = SimpleNamespace(get=lambda url, **kw: SimpleNamespace(text=html))
    stats = progress.node_taskpoints(fake, _course(), {"id": 1, "name": "x", "layer": 2})
    assert stats == {"video": 1, "document": 1, "other": 1}


# ---------------- 全树分层 ----------------

def test_fetch_tree_all_splits_layers(monkeypatch):
    """layer=1 是章、其余是知识点（chapters.fetch_chapter_tree 把章过滤了，这里要全树）。"""
    data = [
        {"id": 1, "name": "第一章", "layer": 1},
        {"id": 2, "name": "§1-1", "layer": 2},
        {"id": 3, "name": "§1-2", "layer": 2},
        {"id": 4, "name": "第二章", "layer": 1},
        {"id": 5, "name": "§2-1", "layer": 2},
    ]
    monkeypatch.setattr(progress, "_enter_course", lambda http, c: {"cpi": "9"})
    fake = SimpleNamespace(get=lambda url, **kw: SimpleNamespace(
        status_code=200, text=json.dumps({"data": data})))
    n_ch, kbs = progress.fetch_tree_all(fake, _course())
    assert n_ch == 2 and len(kbs) == 3


# ---------------- 扫描路由：课程不存在 ----------------

def test_progress_scan_missing_course(db, monkeypatch):
    import app.api.routes as routes
    monkeypatch.setattr(routes, "make_session", lambda: db)
    r = routes.progress_scan(99999)
    assert "error" in r and "不存在" in r["error"]


# ---------------- V1.4.1 直达链接转移 ----------------

def test_url_transferred_to_winner_on_dedup(db, fake_graph):
    """弱源（带链接）让位时，幸存者拿到直达 URL——否则界面点不了跳转。"""
    from datetime import datetime, timedelta, timezone as tz
    from sqlalchemy import select as sel
    from app.models import SourceTask
    from app.schemas.canonical import CanonicalCourse, CanonicalTask
    from app.sync.engine import SyncEngine

    course = CanonicalCourse(provider="chaoxing", provider_course_id="c1",
                             clazz_id="z1", name="测试课")
    due = datetime.now(tz.utc) + timedelta(days=1)
    notice = CanonicalTask(
        provider="chaoxing", provider_course_id="c1", clazz_id="z1",
        item_type="homework", provider_item_id="HEX1", title="3-9作业",
        due_at=due, raw_payload={})               # 通知源：无 url
    weak = CanonicalTask(
        provider="chaoxing", provider_course_id="c1", clazz_id="z1",
        item_type="homework", provider_item_id="work:123",
        title="3-9作业", due_at=due,
        url="https://mooc1.chaoxing.com/mooc-ans/mooc2/work/task?courseId=c1",
        raw_payload={"submitted": False, "submit_state": "未提交"})

    engine = SyncEngine(db, fake_graph, "")
    r1 = engine.push(course, notice)
    assert r1.action == "created"
    r2 = engine.push(course, weak)             # 弱源让位
    assert r2.action == "skipped"
    winner = db.scalars(sel(SourceTask).where(
        SourceTask.provider_item_id == "HEX1")).one()
    assert "courseId=c1" in (json.loads(winner.raw_json).get("url") or "")
