"""V1.4 课程进度看板：任务点判定 / 全树分层 / 扫描路由。"""
from __future__ import annotations

import json
from datetime import UTC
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
    from datetime import datetime, timedelta

    from sqlalchemy import select as sel

    from app.models import SourceTask
    from app.schemas.canonical import CanonicalCourse, CanonicalTask
    from app.sync.engine import SyncEngine

    course = CanonicalCourse(provider="chaoxing", provider_course_id="c1",
                             clazz_id="z1", name="测试课")
    due = datetime.now(UTC) + timedelta(days=1)
    notice = CanonicalTask(
        provider="chaoxing", provider_course_id="c1", clazz_id="z1",
        item_type="homework", provider_item_id="HEX1", title="3-9作业",
        due_at=due, raw_payload={})               # 通知源：无 url
    weak = CanonicalTask(
        provider="chaoxing", provider_course_id="c1", clazz_id="z1",
        item_type="homework", provider_item_id="work:123",
        title="3-9作业", due_at=due,
        url="https://mooc1.chaoxing.com/mooc-ans/mooc2/work/task?courseId=c1&enc=ABCD1234",
        raw_payload={"submitted": False, "submit_state": "未提交"})

    engine = SyncEngine(db, fake_graph, "")
    r1 = engine.push(course, notice)
    assert r1.action == "created"
    r2 = engine.push(course, weak)             # 弱源让位
    assert r2.action == "skipped"
    winner = db.scalars(sel(SourceTask).where(
        SourceTask.provider_item_id == "HEX1")).one()
    assert "courseId=c1" in (json.loads(winner.raw_json).get("url") or "")


# ---------------- V1.4.2 清退僵尸 mwork 行 + 补链 ----------------

def test_retire_legacy_mwork_supersedes_when_twin_exists(db, fake_graph):
    from app.models import Course as CM
    from app.models import SourceTask, TodoTask
    from app.sync.engine import SyncEngine
    from app.sync.pipeline import retire_legacy_mwork

    engine = SyncEngine(db, fake_graph, "")
    ca = CM(provider="chaoxing", provider_course_id="cA", clazz_id="z",
            name="高等数学(1)")
    cb = CM(provider="chaoxing", provider_course_id="cB", clazz_id="y",
            name="2026级高等数学（1）过程考核")
    db.add_all([ca, cb])
    db.commit()
    real = SourceTask(provider="chaoxing", course_id=ca.id, item_type="homework",
                      provider_item_id="HEX1", title="第N章作业", status="synced",
                      raw_json="{}", content_hash="h1")
    zombie = SourceTask(provider="chaoxing", course_id=cb.id, item_type="homework",
                        provider_item_id="mwork:dead", title="第N章作业",
                        status="synced", raw_json="{}", content_hash="h2")
    lone = SourceTask(provider="chaoxing", course_id=cb.id, item_type="homework",
                      provider_item_id="mwork:lone", title="独行任务",
                      status="synced", raw_json="{}", content_hash="h3")
    db.add_all([real, zombie, lone])
    db.commit()
    db.add(TodoTask(source_task_id=zombie.id, ms_list_id="l", ms_task_id="t1",
                    status="active", remote_status="active", last_synced_hash="h2"))
    db.commit()

    from sqlalchemy import select
    n = retire_legacy_mwork(db, engine)
    db.refresh(zombie)
    db.refresh(lone)
    assert n == 1
    assert zombie.status == "superseded"   # 有孪生 → 让位（映射迁给孪生）
    assert lone.status == "synced"         # 独行 → 保留
    m = db.scalars(select(TodoTask)).one()
    assert m.source_task_id == real.id


def test_propagate_task_urls_to_family_twins(db):
    from datetime import datetime, timedelta

    from app.models import Course as CM
    from app.models import SourceTask
    from app.schemas.canonical import CanonicalCourse, CanonicalTask
    from app.sync.pipeline import propagate_task_urls

    ca = CM(provider="chaoxing", provider_course_id="cA", clazz_id="z",
            name="高等数学(1)")
    cb = CM(provider="chaoxing", provider_course_id="cB", clazz_id="y",
            name="2026级高等数学（1）过程考核")
    cx = CM(provider="chaoxing", provider_course_id="cX", clazz_id="w",
            name="线性代数A(1)")
    db.add_all([ca, cb, cx])
    db.commit()
    twin = SourceTask(provider="chaoxing", course_id=cb.id, item_type="homework",
                      provider_item_id="HEX9", title="第M章作业", status="synced",
                      raw_json="{}", content_hash="hx")
    other = SourceTask(provider="chaoxing", course_id=cx.id, item_type="homework",
                       provider_item_id="HEX8", title="第M章作业", status="synced",
                       raw_json="{}", content_hash="hy")
    db.add_all([twin, other])
    db.commit()

    feed = CanonicalTask(
        provider="chaoxing", provider_course_id="cA", clazz_id="z",
        item_type="homework", provider_item_id="work:77", title="第M章作业",
        due_at=datetime.now(UTC) + timedelta(days=1),
        url="https://x/work/task?courseId=cA&enc=ABC",
        raw_payload={"submitted": False, "courseName": "高等数学(1)"})
    n = propagate_task_urls(db, [feed], [CanonicalCourse(
        provider="chaoxing", provider_course_id="cA", clazz_id="z", name="高等数学(1)")])
    assert n == 1                                   # 只补同族孪生
    assert "enc=ABC" in twin.raw_json
    assert "url" not in other.raw_json              # 线代同名不误伤


def test_backfill_exam_urls_by_provider_id(db):
    from datetime import datetime, timedelta

    from app.models import Course as CM
    from app.models import SourceTask
    from app.schemas.canonical import CanonicalTask
    from app.sync.pipeline import backfill_exam_urls

    ca = CM(provider="chaoxing", provider_course_id="cA", clazz_id="z",
            name="线性代数A")
    cb = CM(provider="chaoxing", provider_course_id="cB", clazz_id="y",
            name="高等数学(1)")
    db.add_all([ca, cb])
    db.commit()
    stale = SourceTask(
        provider="chaoxing", course_id=ca.id, item_type="quiz",
        provider_item_id="examlist:abc123", title="第四章单元测验",
        status="synced", raw_json=json.dumps({"url": None}), content_hash="h1")
    other = SourceTask(
        provider="chaoxing", course_id=cb.id, item_type="quiz",
        provider_item_id="examlist:def456", title="第四章单元测验",
        status="synced", raw_json=json.dumps({"url": None}), content_hash="h2")
    db.add_all([stale, other])
    db.commit()
    due = datetime.now(UTC) + timedelta(days=3)
    feed = CanonicalTask(
        provider="chaoxing", provider_course_id="", clazz_id="",
        item_type="quiz", provider_item_id="examlist:abc123",
        title="第四章单元测验", due_at=due, url=(
            "https://mooc1.chaoxing.com/exam-ans/exam/test/examcode/examnotes"
            "?examId=11510386&courseId=267166493&classId=154893264&cpi=562811111"))
    n = backfill_exam_urls(db, [feed], [ca, cb])
    assert n == 1
    db.rollback()                      # 证明已 commit：回滚后仍能读到链接
    db.expire_all()
    assert "examId=11510386" in json.loads(stale.raw_json)["url"]
    assert not json.loads(other.raw_json).get("url")   # 同名不同课程不误补
