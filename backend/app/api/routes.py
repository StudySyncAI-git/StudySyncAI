"""REST API（V0.3：健康 + 仪表盘 + 手动轮询 + AI 人工确认队列）。完整接口见架构文档 §八。"""
from __future__ import annotations

import json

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


@router.get("/parse/pending")
def parse_pending() -> list[dict]:
    """人工确认队列：manual_required 任务 + 最近一次 AI 分析结果。"""
    from sqlalchemy import select as _sel

    from app.db import make_session as _mk
    from app.models import Course, ParseRecord, SourceTask

    db = _mk()
    out: list[dict] = []
    for st in db.scalars(_sel(SourceTask).where(
            SourceTask.status == "manual_required")).all():
        rec = db.scalar(_sel(ParseRecord)
                        .where(ParseRecord.source_task_id == st.id)
                        .order_by(ParseRecord.id.desc()))
        c = db.get(Course, st.course_id)
        out.append({
            "id": st.id, "title": st.title, "item_type": st.item_type,
            "course": c.name if c else "", "first_seen_at": str(st.first_seen_at),
            "ai": json.loads(rec.output_json) if rec and rec.output_json else None,
            "ai_confidence": rec.confidence if rec else None,
            "ai_issues": rec.error if rec else "",
        })
    return out


@router.post("/parse/{st_id}/confirm")
def parse_confirm(st_id: int, body: dict) -> dict:
    """确认入待办：可附带人工修正字段 {item_type?, title?, due_at?, importance?}。"""
    from app.core.config import get_settings as _gs
    from app.db import make_session as _mk
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphClient

    db = _mk()
    engine = SyncEngine(db, GraphClient(_gs()), _gs().todo_list_name)
    r = engine.apply_manual(
        st_id, item_type=body.get("item_type"), title=body.get("title"),
        due_at_iso=body.get("due_at"), importance=body.get("importance"))
    return {"action": r.action, "detail": r.detail}


@router.post("/parse/{st_id}/reject")
def parse_reject(st_id: int) -> dict:
    from app.core.config import get_settings as _gs
    from app.db import make_session as _mk
    from app.sync.engine import SyncEngine

    db = _mk()
    r = SyncEngine(db, None, _gs().todo_list_name).reject_manual(st_id)
    return {"action": r.action, "detail": r.detail}


@router.post("/poll")
def trigger_poll() -> dict:
    """手动触发一轮采集（与调度器同一管线）。"""
    import time

    from app.sync.pipeline import poll_once

    t0 = time.time()
    stats = poll_once(make_session(), get_settings())
    stats["elapsed_s"] = round(time.time() - t0, 1)
    return stats
