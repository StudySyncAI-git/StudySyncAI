"""/tasks 搜索：标题 + 课程名双字段匹配（搜「计算机」要命中「计算机导论A」的作业）。"""
from __future__ import annotations

import json

from app.models import Course, SourceTask


def _mk(db, *, cname: str, title: str, pid: str) -> None:
    c = db.query(Course).filter_by(name=cname).first()
    if c is None:
        c = Course(provider="chaoxing", provider_course_id=pid + "c",
                   clazz_id=pid + "k", name=cname)
        db.add(c)
        db.commit()
    db.add(SourceTask(
        provider="chaoxing", course_id=c.id, item_type="homework",
        provider_item_id=pid, title=title,
        raw_json=json.dumps({"due_at": None}, ensure_ascii=False),
        content_hash=pid, status="synced"))
    db.commit()


def test_search_matches_course_name(db, monkeypatch):
    """作业标题不含关键词、课程名含 → 必须命中（用户实测 bug：搜「计算机」无结果）。"""
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    _mk(db, cname="计算机导论A", title="第 3 章随堂练习", pid="p1")
    _mk(db, cname="线性代数", title="行列式计算作业", pid="p2")

    r = routes.list_tasks(q="计算机")
    assert r["total"] == 1
    assert r["items"][0]["course"] == "计算机导论A"
    assert r["items"][0]["title"] == "第 3 章随堂练习"


def test_search_still_matches_title(db, monkeypatch):
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    _mk(db, cname="大学英语", title="计算机辅助翻译练习", pid="p3")

    assert routes.list_tasks(q="计算机")["total"] == 1   # 标题命中
    assert routes.list_tasks(q="翻译")["total"] == 1     # 中文子串
    assert routes.list_tasks(q="不存在的词")["total"] == 0


def test_search_total_not_inflated_by_join(db, monkeypatch):
    """join Course 后 total 仍是任务数（1:1 join 不虚增）。"""
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    _mk(db, cname="计算机导论A", title="作业一", pid="p4")
    _mk(db, cname="计算机导论A", title="作业二", pid="p5")
    _mk(db, cname="体育", title="体测登记", pid="p6")

    assert routes.list_tasks(q="计算机")["total"] == 2
    assert routes.list_tasks()["total"] == 3  # 无搜索时不受影响
