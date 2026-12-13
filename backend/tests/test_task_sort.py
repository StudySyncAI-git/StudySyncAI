"""/tasks 默认排序：截止时间由近及远，跨页全局有序，无截止沉底。"""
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


def test_tasks_sorted_by_due_across_pages(db, monkeypatch):
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    course = Course(provider="chaoxing", provider_course_id="c1",
                    clazz_id="k1", name="测试课程")
    db.add(course)
    db.commit()
    # 故意乱序入库；混用 Z / +00:00 两种 UTC 写法
    _mk(db, course, "p1", "12-20", "2026-12-20T15:59:00+00:00")
    _mk(db, course, "p2", "12-10", "2026-12-10T10:00:00Z")
    _mk(db, course, "p3", "无截止", None)
    _mk(db, course, "p4", "12-15", "2026-12-15T12:00:00+00:00")
    _mk(db, course, "p5", "12-05", "2026-12-05T09:00:00Z")

    p1 = routes.list_tasks(status="synced", page=1, page_size=2)
    p2 = routes.list_tasks(status="synced", page=2, page_size=2)
    p3 = routes.list_tasks(status="synced", page=3, page_size=2)

    assert p1["total"] == 5
    assert [i["title"] for i in p1["items"]] == ["12-05", "12-10"]
    assert [i["title"] for i in p2["items"]] == ["12-15", "12-20"]
    assert [i["title"] for i in p3["items"]] == ["无截止"]
