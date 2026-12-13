"""仪表盘「最近同步」按截止时间由近及远排序。"""
from __future__ import annotations

import json

from app.models import Course, SourceTask


def _mk(db, course, pid: str, title: str, due: str | None) -> None:
    db.add(SourceTask(
        provider="chaoxing", course_id=course.id, item_type="homework",
        provider_item_id=pid, title=title, status="synced",
        raw_json=json.dumps({"due_at": due}, ensure_ascii=False),
        content_hash=pid))
    db.commit()


def test_dashboard_recent_synced_sorted_by_due(db, monkeypatch):
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    course = Course(provider="chaoxing", provider_course_id="c1",
                    clazz_id="k1", name="测试课程")
    db.add(course)
    db.commit()
    # 乱序入库，混用 Z / +00:00 / 无截止
    _mk(db, course, "p1", "01-02", "2027-01-02T15:55:00Z")
    _mk(db, course, "p2", "12-06", "2026-12-06T15:59:00Z")
    _mk(db, course, "p3", "无截止", None)
    _mk(db, course, "p4", "12-20", "2026-12-20T12:00:00+00:00")

    recent = routes.dashboard()["recent_synced"]
    assert [i["title"] for i in recent] == ["12-06", "12-20", "01-02", "无截止"]
