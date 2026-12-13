"""数据库引擎与会话（SQLite + WAL；测试可用内存库）。"""
from __future__ import annotations

import threading

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import get_settings

# 进程内引擎/会话工厂缓存（V1.5.8）：旧实现每次 make_session() 都新建一个
# engine——API 每个请求、lan_guard 每个手机请求都建一次，既不复用又容易漏 close。
_engines: dict[str, Engine] = {}
_factories: dict[str, sessionmaker] = {}
_lock = threading.RLock()


def _default_url() -> str:
    return f"sqlite:///{get_settings().db_path}"


def make_engine(url: str | None = None) -> Engine:
    """按 URL 取引擎（进程内单例）。

    文件库用 NullPool：连接随 session 关闭即释放，不会因为「session 忘了 close」
    把连接池占满；并发写靠 busy_timeout 排队，而不是直接抛 database is locked。
    """
    url = url or _default_url()
    eng = _engines.get(url)
    if eng is not None:
        return eng
    with _lock:
        eng = _engines.get(url)
        if eng is None:
            file_db = (url.startswith("sqlite") and ":memory:" not in url
                       and url != "sqlite://")
            kwargs: dict = {"connect_args": {"check_same_thread": False}}
            if file_db:
                kwargs["connect_args"]["timeout"] = 30
                kwargs["poolclass"] = NullPool
            eng = create_engine(url, **kwargs)
            if file_db:

                @event.listens_for(eng, "connect")
                def _wal(dbapi_conn, _):  # noqa: ANN001
                    cur = dbapi_conn.cursor()
                    cur.execute("PRAGMA journal_mode=WAL")
                    cur.execute("PRAGMA foreign_keys=ON")
                    cur.execute("PRAGMA busy_timeout=30000")
                    cur.close()

            _engines[url] = eng
    return eng


def make_session(url: str | None = None) -> Session:
    url = url or _default_url()
    factory = _factories.get(url)
    if factory is None:
        with _lock:
            factory = _factories.get(url)
            if factory is None:
                factory = sessionmaker(bind=make_engine(url), expire_on_commit=False)
                _factories[url] = factory
    return factory()


def ensure_columns(eng) -> int:
    """轻量迁移：create_all 只建新表不改旧表——比对 metadata 给缺列的表
    ALTER TABLE ADD COLUMN（SQLite 允许无损加列；已有行该列为 NULL，代码按
    falsy 处理）。返回补列数。"""
    from sqlalchemy import inspect, text

    from app.models import Base

    insp = inspect(eng)
    n = 0
    with eng.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                conn.execute(text(
                    f"ALTER TABLE {table.name} ADD COLUMN {col.name} "
                    f"{col.type.compile(eng.dialect)}"))
                n += 1
    return n
