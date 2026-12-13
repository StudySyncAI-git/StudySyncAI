"""V1.5.8 运行时加固回归：采集互斥锁 / 引擎单例 / 日志分流与降噪。

1. poll_once_guarded：已有轮次在跑时立即返回 poll_running，不叠加请求。
2. make_engine/make_session：同 URL 复用同一引擎（不再每次新建）。
3. setup_logging(log_name=...)：短命回调进程写独立文件；访问日志降噪。
"""
from __future__ import annotations

import logging
import threading

from app.sync import pipeline

# ---------------- 采集互斥锁 ----------------

def test_guarded_poll_skips_when_busy(monkeypatch):
    called: list[int] = []
    monkeypatch.setattr(pipeline, "poll_once",
                        lambda *a, **k: called.append(1) or {"ok": True})

    assert pipeline._poll_lock.acquire(blocking=False)
    try:
        r = pipeline.poll_once_guarded(None, None)  # type: ignore[arg-type]
    finally:
        pipeline._poll_lock.release()

    assert r["error"] == "poll_running" and r["ok"] is False
    assert called == []          # 真的一轮都没跑


def test_guarded_poll_releases_lock_after_run(monkeypatch):
    monkeypatch.setattr(pipeline, "poll_once", lambda *a, **k: {"ok": True})
    assert pipeline.poll_once_guarded(None, None) == {"ok": True}  # type: ignore[arg-type]
    assert pipeline._poll_lock.acquire(blocking=False)   # 已释放
    pipeline._poll_lock.release()


def test_guarded_poll_releases_lock_on_exception(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("采集炸了")

    monkeypatch.setattr(pipeline, "poll_once", boom)
    try:
        pipeline.poll_once_guarded(None, None)  # type: ignore[arg-type]
    except RuntimeError:
        pass
    assert pipeline._poll_lock.acquire(blocking=False)
    pipeline._poll_lock.release()


def test_scheduler_poll_job_treats_running_as_noop(monkeypatch):
    from types import SimpleNamespace

    from app import scheduler as sch

    monkeypatch.setattr(sch, "make_session", lambda: object())
    monkeypatch.setattr("app.core.settings_service.effective_settings",
                        lambda db, base=None: SimpleNamespace(
                            quiet_start=0, quiet_end=0,
                            poll_interval_night_minutes=30))
    monkeypatch.setattr(sch, "poll_once_guarded",
                        lambda *a, **k: {"ok": False, "error": "poll_running"})
    monkeypatch.setattr(sch, "_last_ok", 0.0, raising=False)

    stats = sch.poll_job(push_to_todo=False)
    assert stats is not None and stats["error"] == "poll_running"
    assert sch._last_ok == 0.0        # 没跑成就不刷新「上次成功」时间


# ---------------- 引擎单例 ----------------

def test_engine_and_session_are_cached_per_url(tmp_path):
    from sqlalchemy import text

    from app.db import make_engine, make_session

    url = f"sqlite:///{tmp_path / 'x.db'}"
    e1, e2 = make_engine(url), make_engine(url)
    assert e1 is e2
    s1, s2 = make_session(url), make_session(url)
    try:
        assert s1.get_bind() is e1 and s2.get_bind() is e1
        with e1.connect() as conn:
            assert conn.execute(text("PRAGMA journal_mode")).scalar().lower() == "wal"
            assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 30000
    finally:
        s1.close()
        s2.close()


def test_engine_cache_is_thread_safe(tmp_path):
    from app.db import make_engine

    url = f"sqlite:///{tmp_path / 'y.db'}"
    got: list = []
    lock = threading.Lock()

    def grab():
        eng = make_engine(url)
        with lock:
            got.append(eng)

    ts = [threading.Thread(target=grab) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len({id(e) for e in got}) == 1


# ---------------- 日志分流与降噪 ----------------

def test_setup_logging_writes_to_given_file(tmp_path, monkeypatch):
    from app.core import logging as app_logging

    monkeypatch.setattr(app_logging.sys, "stdout", None)
    monkeypatch.setattr("app.core.config.FROZEN", True, raising=False)
    monkeypatch.setattr("app.core.config.BACKEND_DIR", tmp_path, raising=False)

    root = logging.getLogger()
    before = list(root.handlers)
    try:
        app_logging.setup_logging("INFO", log_name="cli.log")
        logging.getLogger("test.split").info("hello")
        assert (tmp_path / "data" / "cli.log").exists()
        assert not (tmp_path / "data" / "app.log").exists()
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass
        for h in before:
            root.addHandler(h)


def test_access_noise_filter_drops_polling_endpoints():
    from app.core.logging import AccessNoiseFilter

    f = AccessNoiseFilter()

    def rec(msg, args=()):
        return logging.LogRecord("uvicorn.access", logging.INFO, "", 0, msg, args, None)

    noisy = rec('%s - "%s %s HTTP/1.1" %d',
                ("127.0.0.1:1", "GET", "/api/system/poll-progress", 200))
    keep = rec('%s - "%s %s HTTP/1.1" %d',
               ("127.0.0.1:1", "POST", "/api/poll", 200))
    assert f.filter(noisy) is False
    assert f.filter(keep) is True


def test_tune_noisy_loggers_is_idempotent():
    from app.core.logging import AccessNoiseFilter, _tune_noisy_loggers

    _tune_noisy_loggers()
    _tune_noisy_loggers()
    access = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, AccessNoiseFilter) for f in access.filters) == 1
    assert logging.getLogger("apscheduler").level == logging.WARNING
