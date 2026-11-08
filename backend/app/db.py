"""数据库引擎与会话（SQLite + WAL；测试可用内存库）。"""
from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def make_engine(url: str | None = None):
    url = url or f"sqlite:///{get_settings().db_path}"
    eng = create_engine(url, connect_args={"check_same_thread": False})
    if url.startswith("sqlite") and ":memory:" not in url and url != "sqlite://":

        @event.listens_for(eng, "connect")
        def _wal(dbapi_conn, _):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    return eng


def make_session(url: str | None = None) -> Session:
    return sessionmaker(bind=make_engine(url), expire_on_commit=False)()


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
