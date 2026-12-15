"""V1.5.9 查询下推与缓存回归：

1. /tasks 排序/分页下推 SQL 后，跨页顺序与亚毫秒截止的先后仍正确；
2. /tasks、/courses、/kb/courses 不再 N+1（按 SELECT 条数断言）；
3. /kb/courses 不再把 `_notices` / `_nc:…` 伪课程混进来（LIKE 转义 bug）；
4. 进度看板两个实时请求有 TTL 缓存，force / 失效 / 失败不缓存的语义正确。
"""
from __future__ import annotations

import json

from sqlalchemy import event

from app.models import Course, SourceTask


def _count_selects(db):
    """统计一次请求里发出的 SELECT 条数（用来防 N+1 回归）。"""
    eng = db.get_bind()
    box = {"n": 0}

    def _before(_conn, _cur, statement, _params, _ctx, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            box["n"] += 1

    event.listen(eng, "before_cursor_execute", _before)
    return box, lambda: event.remove(eng, "before_cursor_execute", _before)


def _mk(db, course, pid: str, title: str, due: str | None, status: str = "synced"):
    t = SourceTask(
        provider="chaoxing", course_id=course.id, item_type="homework",
        provider_item_id=pid, title=title, status=status,
        raw_json=json.dumps({"due_at": due}, ensure_ascii=False),
        content_hash=pid)
    db.add(t)
    db.commit()
    return t


def _course(db, pid: str = "c1", name: str = "测试课程") -> Course:
    c = Course(provider="chaoxing", provider_course_id=pid, clazz_id="k1", name=name)
    db.add(c)
    db.commit()
    return c


# ---------------- 1. 排序下推 ----------------

def test_tasks_sub_millisecond_due_order(db, monkeypatch):
    """julianday 只有毫秒精度：截止只差微秒的两条必须仍按真实先后排。"""
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    c = _course(db)
    # 与真实库同款：两条作业截止只差 134 微秒
    _mk(db, c, "p1", "晚一点", "2026-11-09T15:55:09.751969Z")
    _mk(db, c, "p2", "早一点", "2026-11-09T15:55:09.751835Z")

    items = routes.list_tasks(status="synced")["items"]
    assert [i["title"] for i in items] == ["早一点", "晚一点"]


def test_tasks_order_matches_python_reference(db, monkeypatch):
    """SQL 排序与原 Python 排序在混合时区写法 / 非法值 / 无截止下完全一致。"""
    import app.api.routes as routes
    from app.api.routes import _due_order

    monkeypatch.setattr(routes, "make_session", lambda: db)
    c = _course(db)
    dues = ["2026-12-20T15:59:00+00:00", "2026-12-10T10:00:00Z", None,
            "2026-12-15T12:00:00+00:00", "2026-12-05T09:00:00Z",
            "2026-12-05T18:00:00+08:00", "not-a-date", "2026-12-05T09:00:00.000001Z"]
    for i, d in enumerate(dues):
        _mk(db, c, f"p{i}", f"t{i}", d)

    rows = list(db.scalars(
        routes.select(SourceTask).order_by(*_due_order())).all())
    got = [r.title for r in rows]

    def py_key(t):
        from datetime import UTC, datetime
        try:
            raw = (json.loads(t.raw_json or "{}") or {}).get("due_at")
        except (json.JSONDecodeError, AttributeError):
            raw = None
        due = None
        if raw:
            try:
                d = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                due = (d.replace(tzinfo=UTC) if d.tzinfo is None else d).timestamp()
            except ValueError:
                pass
        last = t.last_seen_at.timestamp() if t.last_seen_at else 0
        return (due is None, due if due is not None else 0, -last, -t.id)

    want = [t.title for t in sorted(rows, key=py_key)]
    assert got == want


def test_tasks_same_instant_different_format_stays_adjacent(db, monkeypatch):
    """同一时刻的两种写法（Z 与 +08:00）按字符串定序，而不是按 last_seen_at。

    这是下推后的已知取舍：数值主键相同 → 次级键用原始串。两行仍相邻，
    只是相对次序不再跟 Python 版一致（真实库全部是 Z 写法，不受影响）。
    """
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    c = _course(db)
    _mk(db, c, "p1", "Z 写法", "2026-12-05T09:00:00Z")
    _mk(db, c, "p2", "偏移写法", "2026-12-05T17:00:00+08:00")
    _mk(db, c, "p3", "更晚", "2026-12-06T09:00:00Z")

    titles = [i["title"] for i in routes.list_tasks(status="synced")["items"]]
    assert titles[2] == "更晚"
    assert set(titles[:2]) == {"Z 写法", "偏移写法"}


def test_tasks_page_size_capped(db, monkeypatch):
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    c = _course(db)
    for i in range(3):
        _mk(db, c, f"p{i}", f"t{i}", "2026-12-10T10:00:00Z")
    r = routes.list_tasks(status="synced", page=0, page_size=99999)
    assert r["page"] == 1 and r["pages"] == 1 and len(r["items"]) == 3


# ---------------- 2. 无 N+1 ----------------

def test_list_tasks_query_count_is_constant(db, monkeypatch):
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    c1, c2 = _course(db, "c1", "课程一"), _course(db, "c2", "课程二")
    for i in range(20):
        _mk(db, c1 if i % 2 else c2, f"p{i}", f"t{i}", "2026-12-10T10:00:00Z")

    box, off = _count_selects(db)
    try:
        r = routes.list_tasks(status="synced", page=1, page_size=20)
    finally:
        off()
    assert len(r["items"]) == 20
    # count + 行 + TodoTask 批量 + Course 批量 = 4 条，与行数无关
    assert box["n"] <= 5, f"疑似 N+1：{box['n']} 条 SELECT"


def test_list_courses_query_count_is_constant(db, monkeypatch):
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    for k in range(12):
        c = _course(db, f"c{k}", f"课程{k}")
        _mk(db, c, f"p{k}", "作业", "2026-12-10T10:00:00Z")

    box, off = _count_selects(db)
    try:
        out = routes.list_courses()
    finally:
        off()
    assert len(out) == 12
    assert sum(x["total_tasks"] for x in out) == 12
    assert box["n"] <= 3, f"疑似 N+1：{box['n']} 条 SELECT"


def test_kb_courses_query_count_and_pseudo_filter(db, monkeypatch):
    import app.api.routes as routes
    from app.knowledge.models import KbDocument

    monkeypatch.setattr(routes, "make_session", lambda: db)
    real = _course(db, "267166493", "线性代数")
    _course(db, "_notices", "通知中心")
    _course(db, "_nc:个人", "个人")
    db.add(KbDocument(course_id=real.id, name="第一章", file_path="a.pdf",
                      data_id=1, chunk_count=12))
    db.add(KbDocument(course_id=real.id, name="第二章", file_path="b.pdf",
                      data_id=2, chunk_count=8))
    db.commit()

    box, off = _count_selects(db)
    try:
        out = routes.kb_courses()
    finally:
        off()
    assert [x["name"] for x in out] == ["线性代数"]      # 伪课程被排除
    assert out[0]["documents"] == 2 and out[0]["chunks"] == 20
    assert box["n"] <= 3, f"疑似 N+1：{box['n']} 条 SELECT"


# ---------------- 3. 进度看板缓存 ----------------

def test_progress_live_cache_ttl_force_and_failure(monkeypatch):
    import app.api.routes as routes
    from app.providers.chaoxing import client, exams, homework

    calls = {"hw": 0, "exam": 0, "fail": False}

    class _HTTP:
        def __init__(self, *a, **k):
            pass

    def _hw(_http):
        calls["hw"] += 1
        if calls["fail"]:
            raise RuntimeError("会话过期")
        return []

    def _ex(_http):
        calls["exam"] += 1
        if calls["fail"]:
            raise RuntimeError("会话过期")
        return []

    monkeypatch.setattr(client, "ChaoxingHTTP", _HTTP)
    monkeypatch.setattr(homework, "fetch_homework_status", _hw)
    monkeypatch.setattr(exams, "fetch_exams", _ex)
    monkeypatch.setattr(routes, "_PROGRESS_TTL_S", 60.0)
    routes._progress_cache.update(at=0.0, hw=[], exams=[], ok=False)

    _, _, cached = routes._progress_live()
    assert not cached and calls == {"hw": 1, "exam": 1, "fail": False}
    _, _, cached = routes._progress_live()                  # TTL 内 → 不再打学习通
    assert cached and calls["hw"] == 1 and calls["exam"] == 1
    routes._progress_live(force=True)                       # 强制回源
    assert calls["hw"] == 2 and calls["exam"] == 2
    routes._progress_invalidate()                           # 采集完失效
    _, _, cached = routes._progress_live()
    assert not cached and calls["hw"] == 3

    # 失败不写缓存：会话过期后恢复，下一次必须回源而不是干等 TTL
    calls["fail"] = True
    hw, ex, cached = routes._progress_live(force=True)
    assert hw == [] and ex == [] and not cached
    calls["fail"] = False
    _, _, cached = routes._progress_live()
    assert not cached and calls["hw"] == 5


def test_progress_live_singleflight_no_io_under_lock(monkeypatch):
    """并发请求只打一轮学习通，且等待者不持有锁（单飞，不再锁内做网络 IO）。"""
    import threading
    import time

    import app.api.routes as routes
    from app.providers.chaoxing import client, exams, homework

    calls = {"n": 0}
    started = threading.Event()
    release = threading.Event()

    class _HTTP:
        def __init__(self, *a, **k):
            pass

    def _slow_hw(_http):
        calls["n"] += 1
        started.set()
        release.wait(5)          # 模拟几十秒网络 IO
        return []

    def _ex(_http):
        return []

    monkeypatch.setattr(client, "ChaoxingHTTP", _HTTP)
    monkeypatch.setattr(homework, "fetch_homework_status", _slow_hw)
    monkeypatch.setattr(exams, "fetch_exams", _ex)
    routes._progress_cache.update(at=0.0, hw=[], exams=[], ok=False)
    routes._progress_event = None

    results = {}

    def leader():
        results["leader"] = routes._progress_live()

    def waiter():
        # 等 leader 真正进入网络 IO 后再发起，确保撞上单飞窗口
        started.wait(2)
        t0 = time.time()
        results["waiter"] = routes._progress_live()
        results["wait_s"] = time.time() - t0

    t1 = threading.Thread(target=leader)
    t2 = threading.Thread(target=waiter)
    t1.start()
    t2.start()
    started.wait(2)              # leader 已进入 fetch
    # 关键断言：leader 做网络 IO 期间锁是空闲的
    assert routes._progress_lock.acquire(timeout=0.5), "锁被网络 IO 占住"
    routes._progress_lock.release()
    release.set()
    t1.join(5)
    t2.join(5)

    assert calls["n"] == 1, f"并发重复打了 {calls['n']} 轮学习通"
    assert results["wait_s"] < 1.0, "等待者没有及时被唤醒"
    assert results["leader"][2] is False
    assert results["waiter"][2] is False
