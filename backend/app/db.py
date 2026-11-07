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
