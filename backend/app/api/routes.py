"""REST API（V0.1 最小集：健康 + 仪表盘摘要）。完整接口见架构文档 §八。"""
from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db import make_session
from app.models import Course, SourceTask, SyncRecord, TodoTask
from app.sync.graph_client import GraphClient

router = APIRouter(prefix="/api")


@router.get("/system/health")
def health() -> dict:
    s = get_settings()
    g = GraphClient(s)
    db_ok = s.db_path.exists()
    return {"status": "ok", "db": db_ok, "ms_authed": g.has_refresh_token()}


@router.get("/dashboard")
def dashboard() -> dict:
    db = make_session()
    count = lambda q: db.scalar(select(func.count(q))) or 0  # noqa: E731
    return {
        "courses": count(Course.id),
        "source_tasks": count(SourceTask.id),
        "todo_mappings": count(TodoTask.id),
        "sync_failed": db.scalar(
            select(func.count(SyncRecord.id)).where(SyncRecord.status == "failed")) or 0,
    }


@router.post("/poll")
def trigger_poll() -> dict:
    """手动触发一轮采集（与调度器同一管线）。"""
    import time

    from app.sync.pipeline import poll_once

    t0 = time.time()
    stats = poll_once(make_session(), get_settings())
    stats["elapsed_s"] = round(time.time() - t0, 1)
    return stats
