"""REST API（V1.0 完整集）。

覆盖：健康/仪表盘/课程/任务/同步记录/AI 人工确认/设置/两处授权（学习通扫码、
微软设备码）。前端通过 Next.js rewrites 代理访问（同源，无 CORS 需求；
仍附带 localhost CORS 以备直连）。
"""
from __future__ import annotations

import base64
import json
import threading
import time

from fastapi import APIRouter
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db import make_session
from app.models import Course, ParseRecord, SourceTask, SyncRecord, TodoTask, UserSetting

router = APIRouter(prefix="/api")

# ---------------- 设置（.env 基线 + user_settings 覆盖） ----------------

SETTINGS_WHITELIST = {
    "poll_enabled", "poll_interval_minutes", "poll_interval_night_minutes",
    "quiet_start", "quiet_end", "withdrawn_strategy", "respect_remote_deletes",
    "reconcile_enabled", "ai_enabled", "llm_model", "confidence_threshold",
    "todo_list_name", "notice_pages", "http_min_interval", "log_level",
}


def _overrides(db) -> dict:
    row = db.get(UserSetting, "overrides")
    return json.loads(row.value) if row and row.value else {}


def _settings_response(db) -> dict:
    s = get_settings()
    ov = _overrides(db)
    data = {k: getattr(s, k) for k in SETTINGS_WHITELIST}
    data.update({k: v for k, v in ov.items() if k in SETTINGS_WHITELIST})
    return {"settings": data, "overridden": sorted(ov.keys())}


@router.get("/settings")
def read_settings() -> dict:
    return _settings_response(make_session())


@router.put("/settings")
def write_settings(body: dict) -> dict:
    db = make_session()
    ov = _overrides(db)
    bad = [k for k in body if k not in SETTINGS_WHITELIST]
    for k, v in body.items():
        if k in SETTINGS_WHITELIST:
            ov[k] = v
    db.merge(UserSetting(key="overrides", value=json.dumps(ov, ensure_ascii=False)))
    db.commit()
    resp = _settings_response(db)
    resp["rejected_keys"] = bad
    resp["note"] = "轮询频率等改动在服务重启后完全生效"
    return resp


# ---------------- 健康与仪表盘 ----------------

@router.get("/system/health")
def health() -> dict:
    from app.providers.chaoxing.client import ChaoxingHTTP
    from app.sync.graph_client import GraphClient

    s = get_settings()
    return {
        "status": "ok",
        "db": s.db_path.exists(),
        "ms_authed": GraphClient(s).has_refresh_token(),
        "chaoxing_session": ChaoxingHTTP().has_session(),
    }


@router.get("/dashboard")
def dashboard() -> dict:
    db = make_session()

    def count(stmt) -> int:
        return db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    by_status: dict[str, int] = dict(db.execute(
        select(SourceTask.status, func.count()).group_by(SourceTask.status)).all())
    upcoming = db.scalars(
        select(SourceTask).where(SourceTask.status == "synced")
        .order_by(SourceTask.last_seen_at.desc()).limit(50)).all()
    # 最近一次成功轮询
    last_poll = db.scalar(select(func.max(SyncRecord.created_at)))
    return {
        "courses": count(select(Course.id)),
        "source_tasks": count(select(SourceTask.id)),
        "todo_mappings": count(select(TodoTask.id)),
        "sync_failed": count(select(SyncRecord.id).where(SyncRecord.status == "failed")),
        "manual_queue": by_status.get("manual_required", 0),
        "by_status": by_status,
        "recent_synced": [{
            "id": t.id, "title": t.title, "item_type": t.item_type,
            "status": t.status,
            "course": (db.get(Course, t.course_id).name if t.course_id else ""),
            "due_at": (json.loads(t.raw_json or "{}").get("due_at") if t.raw_json else None),
        } for t in upcoming[:12]],
        "last_sync_at": str(last_poll) if last_poll else None,
    }


@router.post("/poll")
def trigger_poll() -> dict:
    t0 = time.time()
    from app.sync.pipeline import poll_once

    stats = poll_once(make_session(), get_settings())
    stats["elapsed_s"] = round(time.time() - t0, 1)
    return stats


# ---------------- 课程 ----------------

@router.get("/courses")
def list_courses() -> list[dict]:
    db = make_session()
    out = []
    for c in db.scalars(select(Course).order_by(Course.provider,
                                                Course.provider_course_id)).all():
        counts: dict[str, int] = dict(db.execute(
            select(SourceTask.item_type, func.count())
            .where(SourceTask.course_id == c.id).group_by(SourceTask.item_type)).all())
        out.append({
            "id": c.id, "name": c.name, "teacher": c.teacher,
            "provider": c.provider,
            "provider_course_id": c.provider_course_id, "clazz_id": c.clazz_id,
            "sync_enabled": c.sync_enabled,
            "task_counts": counts,
            "total_tasks": sum(counts.values()),
            "last_seen_at": str(c.last_seen_at),
        })
    return out


@router.patch("/courses/{course_id}")
def update_course(course_id: int, body: dict) -> dict:
    db = make_session()
    c = db.get(Course, course_id)
    if c is None:
        return {"error": "not_found"}
    if "sync_enabled" in body:
        c.sync_enabled = bool(body["sync_enabled"])
    db.commit()
    return {"id": c.id, "sync_enabled": c.sync_enabled}


# ---------------- 任务 ----------------

@router.get("/tasks")
def list_tasks(status: str = "", item_type: str = "", course_id: int = 0,
               q: str = "", limit: int = 200) -> list[dict]:
    db = make_session()
    stmt = select(SourceTask).order_by(SourceTask.last_seen_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(SourceTask.status == status)
    if item_type:
        stmt = stmt.where(SourceTask.item_type == item_type)
    if course_id:
        stmt = stmt.where(SourceTask.course_id == course_id)
    rows = db.scalars(stmt).all()
    out = []
    for t in rows:
        if q and q not in t.title:
            continue
        m = db.execute(select(TodoTask).where(
            TodoTask.source_task_id == t.id)).scalar_one_or_none()
        try:
            data = json.loads(t.raw_json or "{}")
        except json.JSONDecodeError:
            data = {}
        out.append({
            "id": t.id, "title": t.title, "item_type": t.item_type,
            "status": t.status, "provider": t.provider,
            "course": (db.get(Course, t.course_id).name if t.course_id else ""),
            "due_at": data.get("due_at"), "url": data.get("url"),
            "remote_status": m.remote_status if m else None,
            "last_changed_at": str(t.last_changed_at) if t.last_changed_at else None,
        })
    return out


@router.post("/tasks/{st_id}/ignore")
def task_ignore(st_id: int) -> dict:
    from app.sync.engine import SyncEngine
    db = make_session()
    r = SyncEngine(db, None, get_settings().todo_list_name).reject_manual(st_id)
    return {"action": r.action, "detail": r.detail}


@router.post("/tasks/{st_id}/complete")
def task_complete(st_id: int) -> dict:
    """手动标记完成（我已交了/不需要了）→ To Do 待办自动打勾。"""
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphClient

    s = get_settings()
    db = make_session()
    st = db.get(SourceTask, st_id)
    if st is None:
        return {"error": "not_found"}
    if st.status in ("ignored", "withdrawn", "ended"):
        st.status = "submitted"
        db.commit()
        return {"action": "skipped", "detail": "已标记提交（无待办）"}
    r = SyncEngine(db, GraphClient(s), s.todo_list_name).mark_submitted(st)
    return {"action": r.action, "detail": r.detail}


@router.post("/tasks/{st_id}/resync")
def task_resync(st_id: int) -> dict:
    """按 raw_json 重建任务重推（人工修正入口）。"""
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphError, GraphClient
    from app.schemas.canonical import CanonicalCourse, CanonicalTask

    s = get_settings()
    db = make_session()
    st = db.get(SourceTask, st_id)
    if st is None:
        return {"error": "not_found"}
    c = db.get(Course, st.course_id)
    try:
        task = CanonicalTask.model_validate(json.loads(st.raw_json or "{}"))
    except Exception as e:
        return {"error": f"raw_json 无法重建任务: {e}"}
    st.status = "queued" if st.status in ("ignored", "manual_required",
                                          "retry_exhausted") else st.status
    db.commit()
    engine = SyncEngine(db, GraphClient(s), s.todo_list_name)
    course = CanonicalCourse(provider=c.provider, provider_course_id=c.provider_course_id,
                             clazz_id=c.clazz_id, name=c.name, teacher=c.teacher)
    try:
        r = engine.push(course, task)
    except GraphError as e:
        return {"action": "error", "detail": str(e)}
    return {"action": r.action, "detail": r.detail}


# ---------------- 同步记录 ----------------

@router.get("/sync/records")
def sync_records(status: str = "", limit: int = 100) -> dict:
    db = make_session()
    stmt = select(SyncRecord).order_by(SyncRecord.id.desc()).limit(limit)
    if status:
        stmt = stmt.where(SyncRecord.status == status)
    counts: dict[str, int] = dict(db.execute(
        select(SyncRecord.status, func.count()).group_by(SyncRecord.status)).all())
    rows = []
    for r in db.scalars(stmt).all():
        st = db.get(SourceTask, r.source_task_id)
        rows.append({
            "id": r.id, "action": r.action, "status": r.status,
            "task_title": st.title if st else "?",
            "error": r.error, "attempt": r.attempt,
            "next_retry_at": str(r.next_retry_at) if r.next_retry_at else None,
            "created_at": str(r.created_at),
        })
    return {"counts": counts, "records": rows}


# ---------------- AI 人工确认队列 ----------------

@router.get("/parse/pending")
def parse_pending() -> list[dict]:
    db = make_session()
    out: list[dict] = []
    for st in db.scalars(select(SourceTask).where(
            SourceTask.status == "manual_required")).all():
        rec = db.scalar(select(ParseRecord)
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
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphClient

    s = get_settings()
    db = make_session()
    engine = SyncEngine(db, GraphClient(s), s.todo_list_name)
    r = engine.apply_manual(
        st_id, item_type=body.get("item_type"), title=body.get("title"),
        due_at_iso=body.get("due_at"), importance=body.get("importance"))
    return {"action": r.action, "detail": r.detail}


@router.post("/parse/{st_id}/reject")
def parse_reject(st_id: int) -> dict:
    from app.sync.engine import SyncEngine
    db = make_session()
    r = SyncEngine(db, None, get_settings().todo_list_name).reject_manual(st_id)
    return {"action": r.action, "detail": r.detail}


# ---------------- 学习通扫码登录（线程化二维码流） ----------------

_cx_state: dict = {"status": "idle", "qr_b64": "", "msg": "", "ts": 0.0}
_cx_lock = threading.Lock()


def _cx_login_worker() -> None:
    from app.providers.chaoxing import ChaoxingProvider
    from app.providers.chaoxing.client import ChaoxingHTTP

    s = get_settings()
    provider = ChaoxingProvider(ChaoxingHTTP(min_interval=1.5))

    def on_qr(qr) -> None:
        with _cx_lock:
            _cx_state["qr_b64"] = base64.b64encode(qr.png).decode()
            _cx_state["status"] = "waiting"
            _cx_state["msg"] = "请用学习通 App 扫码"

    def on_status(msg: str) -> None:
        with _cx_lock:
            _cx_state["msg"] = msg

    try:
        ok = provider.login(on_qr=on_qr, on_status=on_status)
    except Exception as e:  # noqa: BLE001
        ok = False
        with _cx_lock:
            _cx_state["msg"] = f"登录异常: {e}"
    with _cx_lock:
        _cx_state["status"] = "success" if ok else "failed"
        _cx_state["qr_b64"] = ""


@router.post("/auth/chaoxing/qr/start")
def cx_qr_start() -> dict:
    with _cx_lock:
        if _cx_state["status"] in ("waiting", "scanned") and \
                time.time() - _cx_state["ts"] < 150:
            return {"status": _cx_state["status"], "qr_b64": _cx_state["qr_b64"]}
        _cx_state.update(status="starting", qr_b64="", msg="正在获取二维码",
                         ts=time.time())
    threading.Thread(target=_cx_login_worker, daemon=True).start()
    return {"status": "starting", "qr_b64": ""}


@router.get("/auth/chaoxing/qr/poll")
def cx_qr_poll() -> dict:
    with _cx_lock:
        return dict(_cx_state)


@router.get("/auth/chaoxing/status")
def cx_status() -> dict:
    from app.providers.chaoxing.client import ChaoxingHTTP
    return {"has_session": ChaoxingHTTP().has_session()}


# ---------------- 微软设备码授权（线程化） ----------------

_ms_state: dict = {"status": "idle", "user_code": "", "url": "", "msg": ""}


def _ms_device_worker(device_code: str, expires_in: int) -> None:
    from app.sync.graph_client import AuthError, GraphClient
    g = GraphClient(get_settings())
    try:
        g.complete_device_flow(device_code, timeout=expires_in)
        _ms_state.update(status="success", msg="授权成功")
    except AuthError as e:
        _ms_state.update(status="failed", msg=str(e))
    except Exception as e:  # noqa: BLE001
        _ms_state.update(status="failed", msg=str(e))


@router.post("/auth/microsoft/device/start")
def ms_device_start() -> dict:
    from app.sync.graph_client import AuthError, GraphClient
    try:
        flow = GraphClient(get_settings()).start_device_flow()
    except AuthError as e:
        return {"status": "error", "msg": str(e)}
    _ms_state.update(status="waiting", user_code=flow["user_code"],
                     url=flow["verification_uri"], msg="等待浏览器确认")
    threading.Thread(target=_ms_device_worker,
                     args=(flow["device_code"], int(flow.get("expires_in", 900))),
                     daemon=True).start()
    return {"status": "waiting", "user_code": flow["user_code"],
            "url": flow["verification_uri"]}


@router.get("/auth/microsoft/status")
def ms_status() -> dict:
    from app.sync.graph_client import GraphClient
    return {"authed": GraphClient(get_settings()).has_refresh_token(),
            "flow": dict(_ms_state)}
