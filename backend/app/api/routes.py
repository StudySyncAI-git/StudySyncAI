"""REST API（V1.0 完整集）。

覆盖：健康/仪表盘/课程/任务/同步记录/AI 人工确认/设置/两处授权（学习通扫码、
微软设备码）。前端通过 Next.js rewrites 代理访问（同源，无 CORS 需求；
仍附带 localhost CORS 以备直连）。
"""
from __future__ import annotations

import base64
import json
import logging
import threading
import time
from datetime import UTC

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.settings_service import SETTINGS_WHITELIST, effective_settings
from app.db import make_session
from app.models import Course, ParseRecord, SourceTask, SyncRecord, TodoTask, UserSetting

router = APIRouter(prefix="/api")

# ---------------- 设置（.env 基线 + user_settings 覆盖） ----------------


def _overrides(db) -> dict:
    row = db.get(UserSetting, "overrides")
    return json.loads(row.value) if row and row.value else {}


def _settings_response(db) -> dict:
    s = get_settings()
    ov = _overrides(db)
    data = {k: getattr(s, k) for k in SETTINGS_WHITELIST}
    data.update({k: v for k, v in ov.items() if k in SETTINGS_WHITELIST})
    from app.core.config import FROZEN
    return {
        "settings": data,
        "overridden": sorted(ov.keys()),
        # MS_CLIENT_ID 非敏感（公开应用 ID）但存 .env 而非 overrides：装版/开发版各读各的
        "ms_client_id": s.ms_client_id,
        "ms_client_id_configured": bool(s.ms_client_id),
        "env": {"frozen": FROZEN, "data_dir": str(s.data_dir)},
    }


@router.get("/settings")
def read_settings() -> dict:
    return _settings_response(make_session())


@router.put("/settings")
def write_settings(body: dict) -> dict:
    db = make_session()
    ov = _overrides(db)
    bad = [k for k in body if k not in SETTINGS_WHITELIST and k != "ms_client_id"]
    # ms_client_id 走 .env（应用身份是配置文件级，且安装版没有可用的 overrides 前置）
    if "ms_client_id" in body:
        from app.core.config import set_env_value
        try:
            set_env_value("MS_CLIENT_ID", str(body["ms_client_id"]).strip())
        except ValueError as e:
            return {"error": str(e)}
    for k, v in body.items():
        if k in SETTINGS_WHITELIST:
            ov[k] = v
    # 开局域网访问时顺带确保配对令牌存在（守卫中间件要求非空令牌才放行）
    lan_on = bool(body.get("lan_enabled", ov.get("lan_enabled", False)))
    if lan_on:
        from app.core.lan import ensure_token
        ensure_token(db)
    db.merge(UserSetting(key="overrides", value=json.dumps(ov, ensure_ascii=False)))
    db.commit()
    # 轮询/对账相关键即时生效：按新配置重建调度器（提醒等常驻 job 不受连坐）
    SCHED_KEYS = {"poll_enabled", "poll_interval_minutes", "poll_interval_night_minutes",
                  "quiet_start", "quiet_end", "reconcile_enabled"}
    if SCHED_KEYS & body.keys():
        from app.scheduler import restart_scheduler
        try:
            restart_scheduler()
        except Exception:
            logging.getLogger("app.settings").exception("调度器热重启失败（下次启动生效）")
    resp = _settings_response(db)
    resp["rejected_keys"] = bad
    resp["note"] = "轮询开关与频率已即时生效；Microsoft 应用 ID 立即生效"
    if "lan_enabled" in body:
        resp["note"] += "；局域网访问开关重启应用后生效"
    return resp


# ---------------- 托盘/窗口（V1.2.6） ----------------

@router.post("/system/show-window")
def show_window(request: Request) -> dict:
    """二次双击 exe：唤起已在后台运行的实例的主窗口（仅限本机调用）。"""
    host = (request.client.host if request.client else "") or ""
    if host not in {"127.0.0.1", "::1", "testclient"}:
        return {"ok": False, "error": "仅限本机"}
    from app.core import tray
    return {"ok": tray.request_show()}

@router.get("/system/lan-info")
def lan_info() -> dict:
    """设置页「手机互联」卡片的数据：开关状态/配对令牌/本机地址列表。

    含令牌本身——非本机来源必须已持令牌才能过守卫（等于只泄给已配对方）。
    V1.5：返回全部候选地址（IPv4+IPv6），前端各出一个码让用户自己选——
    本机探测判断不了跨 SSID 场景（IPv4 通 IPv6 不通，或反过来）。
    """
    from app.core.lan import ensure_token, get_token, pair_base_urls
    from app.core.settings_service import effective_settings

    db = make_session()
    try:
        enabled = effective_settings(db).lan_enabled
        token = ensure_token(db) if enabled else get_token(db)
        s = get_settings()
        return {
            "enabled": enabled,
            "token": token,
            "port": s.port,
            "urls": pair_base_urls(s.port) if enabled else [],
        }
    finally:
        db.close()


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
        # 安装版没配 MS_CLIENT_ID 时（1.2.1 之前的坑）：前端横幅引导去设置页
        "ms_client_id_configured": bool(s.ms_client_id),
    }


@router.get("/system/poll-progress")
def poll_progress() -> dict:
    """当前采集轮次的阶段/百分比；前端「立即采集」期间轮询展示。"""
    from app.sync.progress import snapshot
    return snapshot()


@router.get("/dashboard")
def dashboard() -> dict:
    db = make_session()
    from app.sync.profile import cx_profile

    def count(stmt) -> int:
        return db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    by_status: dict[str, int] = dict(db.execute(
        select(SourceTask.status, func.count()).group_by(SourceTask.status)).all())

    def _raw(t) -> dict:
        try:
            return json.loads(t.raw_json or "{}")
        except (ValueError, TypeError):
            return {}

    def _recent(t) -> dict:
        raw = _raw(t)
        payload = raw.get("raw_payload") or {}
        return {
            "id": t.id, "title": t.title, "item_type": t.item_type,
            "status": t.status,
            "course": names.get(t.course_id, "") if t.course_id else "",
            "due_at": raw.get("due_at"),
            "url": raw.get("url"),
            # V1.5.5：进度存放在 CanonicalTask.raw_payload 里；只给作业下发，
            # 考试/测验即使历史数据带 progress 也不展示。
            "progress": (payload.get("progress") or raw.get("progress")
                         if t.item_type == "homework" else None),
        }

    # 「最近同步」按截止时间由近及远展示（无截止沉底），不再按最近活动排序。
    # V1.5.9：Top-12 下推到 SQL（此前把全部 synced 行取回内存排序），课程名一次批量取。
    upcoming = list(db.scalars(
        select(SourceTask).where(SourceTask.status == "synced")
        .order_by(*_due_order()).limit(12)).all())
    recent_done = list(db.scalars(select(SourceTask).where(
        SourceTask.status.in_(["submitted", "ended"]))
        .order_by(SourceTask.last_seen_at.desc()).limit(10)).all())
    recent_deleted = list(db.scalars(select(SourceTask).where(
        SourceTask.status == "deleted")
        .order_by(SourceTask.last_seen_at.desc()).limit(10)).all())
    cids = {t.course_id for t in (*upcoming, *recent_done, *recent_deleted) if t.course_id}
    names = dict(db.execute(
        select(Course.id, Course.name).where(Course.id.in_(cids))).all()) if cids else {}

    # 最近一次成功轮询
    last_poll = db.scalar(select(func.max(SyncRecord.created_at)))
    return {
        "cx_profile": cx_profile(db),
        "courses": count(select(Course.id)),
        "source_tasks": count(select(SourceTask.id)),
        "todo_mappings": count(select(TodoTask.id)),
        "sync_failed": count(select(SyncRecord.id).where(SyncRecord.status == "failed")),
        "manual_queue": by_status.get("manual_required", 0),
        "by_status": by_status,
        "recent_synced": [_recent(t) for t in upcoming],
        "recent_done": [{
            "id": t.id, "title": t.title, "item_type": t.item_type,
            "status": t.status,
            "course": names.get(t.course_id, "") if t.course_id else "",
        } for t in recent_done],
        "recent_deleted": [{
            "id": t.id, "title": t.title, "item_type": t.item_type,
            "status": t.status,
            "course": names.get(t.course_id, "") if t.course_id else "",
        } for t in recent_deleted],
        "last_sync_at": str(last_poll) if last_poll else None,
    }


# ---------------- AI 接口自助配置（FR-7.5）----------------

@router.get("/ai/status")
def ai_status() -> dict:
    from app.core import security

    db = make_session()
    s = effective_settings(db)
    key = security.get_secret(security.K_AI_KEY) or s.aihubmix_api_key
    return {
        "key_set": bool(key),
        "base_url": s.aihubmix_base_url,
        "model": s.llm_model,
        "enabled": s.ai_enabled,
        "ready": bool(key) and s.ai_enabled,
    }


@router.post("/ai/config")
def ai_config(body: dict) -> dict:
    """保存 AI 接口配置：Base URL / 模型入设置覆盖，API Key 入凭据管理器。"""
    from app.core import security

    db = make_session()
    ov = _overrides(db)
    changed = []
    if body.get("base_url"):
        ov["aihubmix_base_url"] = str(body["base_url"]).rstrip("/")
        changed.append("base_url")
    if body.get("model"):
        ov["llm_model"] = str(body["model"]).strip()
        changed.append("model")
    if "api_key" in body:
        k = str(body.get("api_key") or "").strip()
        if k:
            security.set_secret(security.K_AI_KEY, k)
            changed.append("api_key(已存入凭据管理器)")
        else:  # 空值=清除
            security.delete_secret(security.K_AI_KEY)
            changed.append("api_key(已清除)")
    if "enabled" in body:
        ov["ai_enabled"] = bool(body["enabled"])
        changed.append("enabled")
    db.merge(UserSetting(key="overrides", value=json.dumps(ov, ensure_ascii=False)))
    db.commit()
    return {"saved": changed}


@router.post("/ai/test")
def ai_test() -> dict:
    """连通性测试：优先 GET /models（零 token），失败则发一条最小对话。"""
    import httpx

    db = make_session()
    s = effective_settings(db)
    from app.core import security
    key = security.get_secret(security.K_AI_KEY) or s.aihubmix_api_key
    if not key:
        return {"ok": False, "error": "尚未配置 API Key"}
    headers = {"Authorization": f"Bearer {key}"}
    try:
        r = httpx.get(f"{s.aihubmix_base_url}/models", headers=headers, timeout=20)
        if r.status_code == 200:
            n = len(r.json().get("data", []))
            return {"ok": True, "method": "models",
                    "detail": f"连接成功，可用模型 {n} 个"}
        detail = f"/models HTTP {r.status_code}: {r.text[:120]}"
    except httpx.HTTPError as e:
        detail = f"/models 请求异常: {e}"
    # 回退：最小 chat
    try:
        r2 = httpx.post(
            f"{s.aihubmix_base_url}/chat/completions", headers=headers, timeout=60,
            json={"model": s.llm_model, "messages": [
                {"role": "user", "content": "回复两个字：正常"}],
                "max_tokens": 10})
        if r2.status_code == 200:
            return {"ok": True, "method": "chat",
                    "detail": f"对话成功（模型 {s.llm_model}）："
                              + r2.json()["choices"][0]["message"]["content"][:30]}
        return {"ok": False,
                "error": f"chat HTTP {r2.status_code}: {r2.text[:160]} | {detail}"}
    except (httpx.HTTPError, KeyError) as e:
        return {"ok": False, "error": f"chat 异常: {e} | {detail}"}


# ---------------- 知识库（FR-7）----------------

@router.get("/kb/courses")
def kb_courses() -> list[dict]:
    """课程 + 知识库入库状态（V1.5.9：文档数/切片数改为一次 GROUP BY，去掉 N+1）"""
    from sqlalchemy import func as _f

    from app.knowledge.models import KbDocument
    db = make_session()
    agg = {cid: (docs or 0, chunks or 0) for cid, docs, chunks in db.execute(
        select(KbDocument.course_id, _f.count(), _f.coalesce(_f.sum(KbDocument.chunk_count), 0))
        .group_by(KbDocument.course_id)).all()}
    out = []
    for c in db.scalars(select(Course).where(
            Course.provider == "chaoxing",
            # autoescape 必须：不带 ESCAPE 时 SQLite 不认 "\"，"\_%" 退化成
            # "任意单字符 + 任意串" → notlike 恒真，伪课程（_notices/_nc:…）全混进来
            ~Course.provider_course_id.startswith("_", autoescape=True))).all():
        docs, chunks = agg.get(c.id, (0, 0))
        out.append({"id": c.id, "name": c.name, "teacher": c.teacher,
                    "documents": docs, "chunks": chunks})
    return out


@router.get("/kb/materials/{course_id}")
def kb_materials(course_id: int) -> dict:
    """课程资料清单（实时从学习通拉取）"""
    from app.knowledge.provider import KbAccessError, list_materials
    from app.providers.chaoxing.client import ChaoxingHTTP
    db = make_session()
    course = db.get(Course, course_id)
    if course is None:
        return {"error": "课程不存在"}
    try:
        items = list_materials(ChaoxingHTTP(min_interval=1.0), course)
    except KbAccessError as e:
        return {"error": str(e)}
    return {"course": course.name, "items": [
        {"name": m["name"], "type": m["type"], "data_id": m["data_id"]}
        for m in items]}


@router.post("/kb/ingest/{course_id}")
def kb_ingest(course_id: int) -> dict:
    """后台线程：扫描（含文件夹下钻）→ 下载 → 解析 → 入库"""
    from app.knowledge.provider import ingest_course_async, ingest_status
    ok = ingest_course_async(course_id)
    st = ingest_status()
    return {"started": ok,
            "reason": "" if ok else "已有导入正在进行，请等它完成",
            "status": st}


@router.get("/kb/status")
def kb_status() -> dict:
    from app.knowledge.provider import ingest_status
    return ingest_status()


@router.post("/kb/ask")
def kb_ask(body: dict) -> dict:
    """知识库问答（BM25 检索 + 用户配置的 LLM 生成带引用回答）"""
    from app.knowledge.chat import ask
    q = str(body.get("question") or "").strip()
    if not q:
        return {"error": "问题不能为空"}
    cid = body.get("course_id") or None
    return ask(make_session(), q, course_id=cid)


@router.post("/poll")
def trigger_poll() -> dict:
    """立即返回并派发后台采集轮（V1.6）。

    此前是同步长连接：一轮 40~60s，手机弱网必超时、前端请求挂死。现在前端
    靠 /system/poll-progress 轮询阶段与结果（last_stats / last_error）。
    """
    import threading as _th

    from app.sync.pipeline import poll_once_guarded

    def _run() -> None:
        # 后台线程不继承请求 ContextVar → session 不会被中间件登记，须显式关闭
        db = make_session()
        try:
            poll_once_guarded(db, get_settings())
        except Exception:
            logging.getLogger("api.poll").exception("后台采集线程异常")
        finally:
            db.close()
            _progress_invalidate()   # 采集完看板要回源，别吃旧缓存

    _th.Thread(target=_run, name="manual-poll", daemon=True).start()
    return {"started": True, "elapsed_s": 0.0}


# ---------------- 课程 ----------------

# ---------------- 课程进度看板（V1.4，只读） ----------------

_PROGRESS_TTL_S = 90.0
_progress_cache: dict = {"at": 0.0, "hw": [], "exams": [], "ok": False}
_progress_lock = threading.Lock()
# 单飞（singleflight）：并发请求只让第一个去打学习通，其余等它完成后读缓存。
# 锁内绝不发网络请求——历史上锁内做 2 个 HTTP（几十秒），多标签页/手机同时
# 打开看板时所有请求堵在这把锁上，线程池被占满。
_progress_event: threading.Event | None = None
_PROGRESS_WAIT_S = 90.0


def _progress_live(force: bool = False) -> tuple[list, list, bool]:
    """看板用的两个实时只读请求（作业提交状态 + 考试列表），TTL 内复用。

    返回 (hw, exams, cached)。任一请求抛异常（会话过期等）则降级为空列表，
    且**不写缓存**——避免把"会话过期"的结果缓存住，恢复后还要干等 TTL。

    并发：缓存过期时第一个请求成为 leader 在锁外发请求，其余请求在 event 上
    等待（不占锁、不重复打学习通）。leader 完成/异常都会 set event。
    """
    def _fresh() -> bool:
        return bool(_progress_cache["ok"] and
                    time.time() - _progress_cache["at"] < _PROGRESS_TTL_S)

    global _progress_event

    if not force and _fresh():
        return _progress_cache["hw"], _progress_cache["exams"], True

    leader = False
    with _progress_lock:
        if not force and _fresh():
            return _progress_cache["hw"], _progress_cache["exams"], True
        event = _progress_event
        if event is None:
            # 没人正在拉 → 我来做。force 时若已有 leader 也让它继续，自己等它
            # 完成后再判断；避免两轮并发打学习通。
            event = threading.Event()
            _progress_event = event
            leader = True

    if not leader:
        # 等同伴完成（带超时兜底，防止 leader 线程意外死亡导致永久等待）。
        # 唤醒后直接读它写入的缓存：成功时是最新的实时数据，失败时 ok=False
        # 保留旧值/空列表（看板降级）。不能再用 _fresh() 判断——force 请求
        # 会因此被误判成"缓存未刷新"而返回空。
        event.wait(_PROGRESS_WAIT_S)
        with _progress_lock:
            return _progress_cache["hw"], _progress_cache["exams"], False

    try:
        from app.providers.chaoxing.client import ChaoxingHTTP
        from app.providers.chaoxing.exams import fetch_exams
        from app.providers.chaoxing.homework import fetch_homework_status

        http = ChaoxingHTTP()
        ok = True
        try:
            hw = fetch_homework_status(http)  # 1 请求：全部作业+提交状态
        except Exception:                     # noqa: BLE001  会话过期等：看板降级
            hw, ok = [], False
        try:
            exams = fetch_exams(http)         # 1 请求：考试列表
        except Exception:                     # noqa: BLE001
            exams, ok = [], False
        with _progress_lock:
            # 失败也更新缓存（hw/exams 为空 + ok=False）：既让等待者读到降级值，
            # 又保证 _fresh() 为假——会话恢复后下一次请求立即回源，不干等 TTL。
            _progress_cache.update(at=time.time(), hw=hw, exams=exams, ok=ok)
        return hw, exams, False
    finally:
        with _progress_lock:
            _progress_event = None
        event.set()   # 唤醒所有等待者（先清 event 再 set，避免后来者加入旧一轮）


def _progress_invalidate() -> None:
    """手动/定时采集结束后调用：下一看板请求强制回源。"""
    _progress_cache["ok"] = False


@router.get("/progress/courses")
def progress_courses(force: bool = False) -> dict:
    """每门课的进度概览：作业提交率（all-task 实时）+ 未交考试 + 缓存的章节扫描。

    作业/考试两个实时统计各花 1 个只读请求；章节任务点统计要逐知识点扫描
    （约 1 分钟/课），由 POST /progress/scan/{id} 按需触发并缓存。

    V1.5.9：两个实时请求加 TTL 缓存（默认 90s）——此前每打开/刷新一次看板
    就打 2 个学习通请求，页面来回切也在反复打。`?force=true` 跳过缓存，
    手动采集结束后会自动失效（见 trigger_poll）。
    """
    from app.providers.chaoxing.progress import load_scan

    hw, exams, cached = _progress_live(force)
    db = make_session()

    # 作业按真课程 ID 分组（all-task 带 courseId/classId，能精确挂课）
    hw_by_course: dict[str, dict] = {}
    for t in hw:
        key = f"{t.provider_course_id}|{t.clazz_id}"
        g = hw_by_course.setdefault(key, {"submitted": 0, "pending": 0})
        g["submitted" if t.raw_payload.get("submitted") else "pending"] += 1
    exams_pending = sum(1 for t in exams if not t.raw_payload.get("submitted"))

    out = []
    for c in db.scalars(select(Course).where(
            Course.provider == "chaoxing",
            # autoescape 必须：不带它 "_" 会被当成 LIKE 单字符通配符，
            # "_%" 匹配一切非空字符串 → 取反后一门课都剩不下
            ~Course.provider_course_id.startswith("_", autoescape=True))).all():
        out.append({
            "id": c.id, "name": c.name, "teacher": c.teacher,
            "homework": hw_by_course.get(f"{c.provider_course_id}|{c.clazz_id}",
                                         {"submitted": 0, "pending": 0}),
            "scan": load_scan(db, c.id),
        })
    return {"courses": out, "exams_pending": exams_pending, "cached": cached}


@router.post("/progress/scan/{course_id}")
def progress_scan(course_id: int) -> dict:
    """按课扫描章节任务点统计（约 1 分钟，前端需提示耗时）。"""
    from app.providers.chaoxing.client import ChaoxingHTTP
    from app.providers.chaoxing.progress import save_scan, scan_course

    db = make_session()
    c = db.get(Course, course_id)
    if c is None:
        return {"error": "课程不存在"}
    try:
        result = scan_course(ChaoxingHTTP(), c)
        save_scan(db, c.id, result)
        return {"ok": True, "scan": result}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:200]}


@router.get("/courses")
def list_courses() -> list[dict]:
    """课程列表 + 每门课的任务类型计数。

    V1.5.9：计数改为一次 GROUP BY（此前每门课一条 SQL，课程多时 N+1）。
    """
    db = make_session()
    counts: dict[int, dict[str, int]] = {}
    for cid, itype, n in db.execute(
            select(SourceTask.course_id, SourceTask.item_type, func.count())
            .group_by(SourceTask.course_id, SourceTask.item_type)).all():
        if cid is not None:
            counts.setdefault(cid, {})[itype] = n
    out = []
    for c in db.scalars(select(Course).order_by(Course.provider,
                                                Course.provider_course_id)).all():
        cc = counts.get(c.id, {})
        out.append({
            "id": c.id, "name": c.name, "teacher": c.teacher,
            "provider": c.provider,
            "provider_course_id": c.provider_course_id, "clazz_id": c.clazz_id,
            "sync_enabled": c.sync_enabled,
            "task_counts": cc,
            "total_tasks": sum(cc.values()),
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


def _due_order() -> tuple:
    """待办默认排序的 SQL ORDER BY 子句（V1.5.9：排序/分页下推，不再内存排序）。

    语义：截止由近及远，无截止沉底，同级按最近活动 / id 倒序稳定。
    截止时间在 raw_json 里：julianday(json_extract(...)) 还原成数值，
    Z / +08:00 / 无时区都按 UTC，非法值 → NULL 沉底。
    julianday 只保留毫秒，所以同一毫秒内再比原始字符串——实测真实库里有
    due_at 只差 134 微秒的两条作业（3-1作业 / 第二章综合作业），不加会排反。
    字符串键先剥掉结尾的 Z：否则 "…09:00:00Z" 会排在 "…09:00:00.000001Z"
    之后（'.' < 'Z'），与真实先后相反。
    已知取舍：同一时刻的两种写法（Z 与 +08:00）数值相同 → 由字符串定序，
    不再跟 Python 版一样落到 last_seen_at（真实库全为 Z 写法，不受影响）。
    """
    from sqlalchemy import case

    raw = func.json_extract(SourceTask.raw_json, "$.due_at")
    valid = func.json_valid(SourceTask.raw_json)      # 非法 JSON 直接短路，避免 json_extract 报错
    num = case((valid, func.julianday(raw)), else_=None)
    # 字符串键只在数值可解析时参与；无截止 / 非法值一律 NULL → 落到 last_seen_at / id
    txt = case((valid, case((func.julianday(raw).is_not(None),
                            func.replace(raw, "Z", "")), else_=None)), else_=None)
    return (num.is_(None), num.asc(), txt.asc(),
            SourceTask.last_seen_at.desc(), SourceTask.id.desc())


@router.get("/tasks")
def list_tasks(status: str = "", item_type: str = "", course_id: int = 0,
               q: str = "", page: int = 1, page_size: int = 20) -> dict:
    """任务分页列表（服务端过滤 + 截止升序分页，缺截止的排最后）。

    V1.5.9：排序与分页全部下推到 SQL（见 _due_order）——此前是把全部行取回内存
    再 sort + 切片，任务多了白拉全表；页内再逐行查 TodoTask / Course（N+1）。
    """
    import math

    from sqlalchemy import or_

    db = make_session()
    cond = []
    if status:
        cond.append(SourceTask.status == status)
    if item_type:
        cond.append(SourceTask.item_type == item_type)
    if course_id:
        cond.append(SourceTask.course_id == course_id)
    if q:
        # 双字段匹配：标题 + 课程名（搜「计算机」要能命中「计算机导论A」的作业）
        like = f"%{q}%"
        cond.append(or_(SourceTask.title.like(like), Course.name.like(like)))
    base = select(SourceTask)
    if q:
        base = base.outerjoin(Course, SourceTask.course_id == Course.id)
    if cond:
        base = base.where(*cond)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0

    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    rows = list(db.scalars(
        base.order_by(*_due_order())
        .offset((page - 1) * page_size).limit(page_size)).all())

    # 批量取关联（避免每行 2 次查询）
    ids = [t.id for t in rows]
    todo_map = dict(db.execute(
        select(TodoTask.source_task_id, TodoTask.remote_status)
        .where(TodoTask.source_task_id.in_(ids))).all()) if ids else {}
    cids = {t.course_id for t in rows if t.course_id}
    course_name = dict(db.execute(
        select(Course.id, Course.name).where(Course.id.in_(cids))).all()) if cids else {}

    out = []
    for t in rows:
        try:
            data = json.loads(t.raw_json or "{}")
        except json.JSONDecodeError:
            data = {}
        out.append({
            "id": t.id, "title": t.title, "item_type": t.item_type,
            "status": t.status, "provider": t.provider,
            "course": course_name.get(t.course_id, "") if t.course_id else "",
            "due_at": data.get("due_at"), "url": data.get("url"),
            "recurrence": t.recurrence or "",
            "remote_status": todo_map.get(t.id),
            "last_changed_at": str(t.last_changed_at) if t.last_changed_at else None,
        })
    return {"total": total, "page": page, "pages": max(1, math.ceil(total / page_size)),
            "items": out}


@router.post("/tasks/custom")
def task_custom(body: dict) -> dict:
    """添加任务：①手动创建（学习通以外的任务）②粘贴学习通链接登记（AI 实践等）。

    body: {url} 或 {title, item_type?, course_name?, due_at?, description?}
    due_at 按北京时间解析（如 2026-11-20 18:00）。
    """
    from uuid import uuid4

    from app.providers.chaoxing.aieval import aieval_to_task, load_aieval, parse_aieval_url
    from app.providers.chaoxing.client import ChaoxingHTTP
    from app.schemas.canonical import CanonicalCourse, CanonicalTask
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphClient

    s = get_settings()
    db = make_session()
    engine = SyncEngine(db, GraphClient(s), s.todo_list_name)

    url = str(body.get("url") or "").strip()
    if url:
        params = parse_aieval_url(url)
        if not params:
            return {"error": "链接里没有识别到任务参数（需含 courseid、clazzid 和任务标识）"}
        data = load_aieval(ChaoxingHTTP(), params)
        if not data:
            return {"error": "任务详情获取失败（链接可能已失效）"}
        course = db.scalar(select(Course).where(
            Course.provider == "chaoxing",
            Course.provider_course_id == params["courseid"],
            Course.clazz_id == params["clazzid"]).limit(1))
        cname = course.name if course else (data.get("courseName") or "链接任务")
        course_c = CanonicalCourse(
            provider="chaoxing",
            provider_course_id=params["courseid"],
            clazz_id=params["clazzid"], name=cname)
        task = aieval_to_task(cname, params, data)
        r = engine.push(course_c, task)
        return {"action": r.action, "detail": r.detail, "title": task.title}

    title = str(body.get("title") or "").strip()
    if not title:
        return {"error": "标题不能为空"}
    from datetime import datetime

    from app.providers.chaoxing.mapper import BJ
    due_at = None
    raw_due = str(body.get("due_at") or "").strip()
    if raw_due:
        t = raw_due.replace(" ", "T")
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
            try:
                due_at = datetime.strptime(t, fmt).replace(tzinfo=BJ).astimezone(UTC)
                break
            except ValueError:
                continue
        if due_at is None:
            return {"error": "截止时间格式不对（示例 2026-11-20 18:00）"}
    item_type = body.get("item_type") or "homework"
    course_name = str(body.get("course_name") or "").strip() or "手动添加"
    # 重复周期（学微软 To Do）：daily/weekly/monthly/yearly，空 = 不重复
    recurrence = str(body.get("recurrence") or "").strip()
    if recurrence and recurrence not in ("daily", "weekly", "monthly", "yearly"):
        return {"error": "重复周期只支持 每天/每周/每月/每年"}
    # 自定义提醒（截止前 N 分钟）：空/缺省 = 用全局档（3h/2h/1h/15m）；[] = 不提醒
    reminder_minutes = ""
    if body.get("reminder_times") is not None:
        try:
            mlist = sorted({int(m) for m in body["reminder_times"]}, reverse=True)
        except (ValueError, TypeError):
            return {"error": "提醒时间必须是分钟数（如 30）"}
        if len(mlist) > 8:
            return {"error": "提醒时间最多 8 个"}
        if any(m < 1 or m > 43200 for m in mlist):
            return {"error": "提醒时间需在 1 分钟 ~ 30 天之间"}
        reminder_minutes = json.dumps(mlist)
    course_c = CanonicalCourse(provider="manual", provider_course_id=f"_nc:{course_name}",
                               clazz_id="", name=course_name)
    task = CanonicalTask(
        provider="manual", provider_course_id=f"_nc:{course_name}", clazz_id="",
        item_type=item_type, provider_item_id=f"manual:{uuid4().hex[:12]}",
        title=title[:60], description=body.get("description") or None,
        due_at=due_at, importance="high" if item_type == "exam" else "normal",
        url=str(body.get("task_url") or "").strip() or None,
        raw_payload={"source": "manual"})
    r = engine.push(course_c, task)
    new_st = db.get(SourceTask, r.source_task_id) if r.source_task_id else None
    if new_st is not None and (recurrence or reminder_minutes):
        new_st.recurrence = recurrence
        new_st.reminder_minutes = reminder_minutes
        db.commit()
    return {"action": r.action, "detail": r.detail, "title": task.title}


@router.get("/plan/courses")
def plan_courses() -> dict:
    """课程模式数据：全部课程 + 知识库资料数 + 各自计划概况。"""
    from app.knowledge.models import KbDocument
    from app.sync.planner import course_plan_of

    db = make_session()
    from sqlalchemy import func as _f

    out = []
    for c in db.scalars(select(Course).order_by(Course.name)).all():
        n_docs = db.scalar(select(_f.count()).select_from(KbDocument).where(
            KbDocument.course_id == c.id,
            KbDocument.status == "indexed")) or 0
        plan = course_plan_of(db, c.id)
        out.append({"id": c.id, "name": c.name, "teacher": c.teacher,
                    "materials": n_docs, "has_plan": plan is not None,
                    "plan": plan})
    out.sort(key=lambda x: (not x["has_plan"], -(x["materials"] or 0)))
    return {"items": out}


@router.post("/plan/course/{course_id}")
def plan_course(course_id: int, body: dict | None = None) -> dict:
    """课程模式：生成/重新生成整门课的复习计划（基于知识库资料，FR-7.4）。"""
    from app.sync.graph_client import GraphClient
    from app.sync.planner import generate_course_plan

    s = get_settings()
    db = make_session()
    end_date = str((body or {}).get("end_date") or "").strip() or None
    try:
        g = GraphClient(s)
        r = generate_course_plan(db, course_id, end_date,
                                 g if g.has_refresh_token() else None)
    except RuntimeError as e:
        return {"error": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"error": f"生成失败：{e}"}
    return r


@router.post("/sync/retry-failed")
def sync_retry_failed() -> dict:
    """立即重试全部到期的失败记录（不等 60s 调度）。"""
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphClient

    s = get_settings()
    g = GraphClient(s)
    if not g.has_refresh_token():
        return {"error": "Microsoft 未授权（先到「登录」完成授权）"}
    return SyncEngine(make_session(), g, s.todo_list_name).retry_failed()


@router.get("/plan/tasks")
def plan_tasks() -> dict:
    """AI 计划页数据：可做计划的任务（有截止且未完成）+ 各自计划概况。"""
    from app.sync.planner import plan_of

    db = make_session()
    rows = db.scalars(select(SourceTask).where(
        SourceTask.item_type.in_(["homework", "exam", "quiz", "important_notice"]),
        SourceTask.status.in_(["synced", "queued", "recorded", "manual_required"]),
        ).order_by(SourceTask.last_seen_at.desc()).limit(200)).all()
    out = []
    for t in rows:
        try:
            data = json.loads(t.raw_json or "{}")
        except json.JSONDecodeError:
            data = {}
        plan = plan_of(t)
        out.append({
            "id": t.id, "title": t.title, "item_type": t.item_type,
            "status": t.status,
            "course": (db.get(Course, t.course_id).name if t.course_id else ""),
            "due_at": data.get("due_at"),
            "has_plan": plan is not None,
            "plan": plan,
        })
    # 有截止的在前，按截止升序；无截止沉底
    out.sort(key=lambda x: (x["due_at"] is None, x["due_at"] or ""))
    return {"items": out}


@router.post("/tasks/{st_id}/plan")
def task_plan(st_id: int) -> dict:
    """生成/重新生成 AI 学习计划（重新生成覆盖旧计划，前端负责确认）。"""
    from app.sync.graph_client import GraphClient
    from app.sync.planner import generate_plan

    s = get_settings()
    db = make_session()
    st = db.get(SourceTask, st_id)
    if st is None:
        return {"error": "not_found"}
    if st.status in ("submitted", "ended", "withdrawn", "ignored"):
        return {"error": "任务已完成或已结束，无需计划"}
    try:
        g = GraphClient(s)
        r = generate_plan(db, st, g if g.has_refresh_token() else None)
    except RuntimeError as e:
        return {"error": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"error": f"生成失败：{e}"}
    return r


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
    g = GraphClient(s)
    r = SyncEngine(db, g, s.todo_list_name).mark_submitted(st)
    detail = r.detail
    # 重复任务：完成即时生成下一轮（不等 60s 巡检，学 To Do 的即时反馈）
    if r.action != "error" and st.recurrence:
        from app.sync.recurrence import RECURRENCE_LABEL, spawn_for_task
        if spawn_for_task(db, st, g) is not None:
            detail += f"（已生成下一轮 · {RECURRENCE_LABEL.get(st.recurrence, '')}）"
    return {"action": r.action, "detail": detail}


@router.post("/tasks/{st_id}/reopen")
def task_reopen(st_id: int) -> dict:
    """撤销完成（取消勾选）：任务回到进行中，远端待办重新激活。"""
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphClient

    s = get_settings()
    db = make_session()
    st = db.get(SourceTask, st_id)
    if st is None:
        return {"error": "not_found"}
    r = SyncEngine(db, GraphClient(s), s.todo_list_name).reopen(st)
    return {"action": r.action, "detail": r.detail}


@router.post("/tasks/{st_id}/delete")
def task_delete(st_id: int) -> dict:
    """软删除（本地视图移除；可恢复）。记录原状态供一键还原。"""
    import json as _j

    db = make_session()
    st = db.get(SourceTask, st_id)
    if st is None:
        return {"error": "not_found"}
    try:
        payload = _j.loads(st.raw_json or "{}")
    except ValueError:
        payload = {}
    payload["_prev_status"] = st.status
    st.raw_json = _j.dumps(payload, ensure_ascii=False)
    st.status = "deleted"
    db.commit()
    return {"action": "deleted", "detail": st.title}


@router.post("/tasks/{st_id}/restore")
def task_restore(st_id: int) -> dict:
    """一键恢复误删任务（还原删除前状态）。"""
    import json as _j

    db = make_session()
    st = db.get(SourceTask, st_id)
    if st is None or st.status != "deleted":
        return {"error": "not_found_or_not_deleted"}
    try:
        payload = _j.loads(st.raw_json or "{}")
        prev = payload.pop("_prev_status", "ignored")
        st.raw_json = _j.dumps(payload, ensure_ascii=False)
    except ValueError:
        prev = "ignored"
    st.status = prev
    db.commit()
    return {"action": "restored", "detail": f"{st.title} → {prev}"}


@router.post("/tasks/{st_id}/resync")
def task_resync(st_id: int) -> dict:
    """按 raw_json 重建任务重推（人工修正入口）。"""
    from app.schemas.canonical import CanonicalCourse, CanonicalTask
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphClient, GraphError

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

_cx_state: dict = {"status": "idle", "qr_b64": "", "msg": "", "ts": 0.0,
                   "profile": {}}
log = logging.getLogger("api.routes")
_cx_lock = threading.Lock()


def _cx_login_worker() -> None:
    from app.providers.chaoxing import ChaoxingProvider
    from app.providers.chaoxing.client import ChaoxingHTTP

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
    prof: dict = {}
    if ok:
        # 授权成功 → 立刻抓姓名/头像存档（失败不拦"成功"状态）
        from app.sync.profile import refresh_cx_profile
        try:
            prof = refresh_cx_profile() or {}
        except Exception as e:  # noqa: BLE001
            log.warning("授权后抓取资料失败（忽略）: %s", e)
        # V1.5.8：清掉上一轮残留的「会话已过期」，否则首页横幅会挂到下次采集
        try:
            from app.sync.progress import clear_error
            clear_error()
        except Exception:  # noqa: BLE001
            pass
    with _cx_lock:
        _cx_state["status"] = "success" if ok else "failed"
        _cx_state["qr_b64"] = ""
        _cx_state["profile"] = prof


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
def cx_status(verify: bool = False) -> dict:
    """学习通登录状态。

    has_session 只看 cookie 在不在——过期了也返回 true，登录页因此长期显示
    「已登录」误导判断（V1.5.8）。session_expired 额外给出「最近一轮采集是否
    因会话过期失败」，零成本；verify=true 则真的打一次探活请求确认。
    """
    from app.providers.chaoxing.client import ChaoxingHTTP
    from app.providers.chaoxing.homework import MOBILE_UA, URL_ALL_TASK
    from app.sync.profile import cx_profile
    from app.sync.progress import snapshot
    http = ChaoxingHTTP()
    has_session = http.has_session()
    err = snapshot().get("last_error") or {}
    expired = err.get("kind") == "login_expired"
    if verify and has_session:
        # 必须探业务接口：is_healthy() 只打 i.chaoxing.com/base，部分过期时它
        # 仍然健康（实测 True），而作业/考试接口早已 302 到登录页。
        try:
            http.get(URL_ALL_TASK, headers={"User-Agent": MOBILE_UA})
            expired = False
        except Exception:  # noqa: BLE001 — LoginExpiredError / 反爬等都算不可用
            expired = True
    return {"has_session": has_session,
            "session_expired": expired,
            "last_error": err or None,
            "profile": cx_profile(make_session())}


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


# ---------------- 专注与热力图（FR-9） ----------------

@router.get("/focus/stats")
def focus_stats(days: int = 182) -> dict:
    from app.focus_service import stats_payload
    return stats_payload(make_session(), days)


@router.get("/focus/sessions")
def focus_sessions(page: int = 1, page_size: int = 20) -> dict:
    from app.focus_service import sessions_page
    return sessions_page(make_session(), page, page_size)


@router.post("/focus")
def focus_add(body: dict) -> dict:
    from app.focus_service import record_session
    db = make_session()
    try:
        dur = int(body.get("duration_min", 0))
    except (TypeError, ValueError):
        return {"ok": False, "error": "duration_min 需为整数分钟"}
    if not 1 <= dur <= 1440:
        return {"ok": False, "error": "duration_min 需在 1~1440 分钟（一天上限）之间"}
    course_id = body.get("course_id") or None
    if course_id is not None:
        if db.get(Course, int(course_id)) is None:
            return {"ok": False, "error": "course_id 不存在"}
    started_ms = body.get("started_ms")
    try:
        started_ms = int(started_ms) if started_ms else None
    except (TypeError, ValueError):
        return {"ok": False, "error": "started_ms 需为 epoch 毫秒整数"}
    fs = record_session(db, duration_min=dur, started_ms=started_ms,
                        course_id=course_id,
                        note=str(body.get("note", "") or "")[:200])
    return {"ok": True, "id": fs.id, "duration_min": fs.duration_min}


@router.delete("/focus/{session_id}")
def focus_delete(session_id: int) -> dict:
    from app.focus_service import delete_session
    if delete_session(make_session(), session_id):
        return {"ok": True}
    return {"ok": False, "error": "记录不存在"}


# ---------------- 任务中心（FR-8 V1.2：local/todo/both 三模式） ----------------

@router.get("/center/tasks")
def center_tasks(mode: str = "both") -> dict:
    """任务中心统一视图。mode=local 仅本地（无微软账号可用）/ todo 仅 To Do / both 合并。"""
    from app.sync.center import center_payload

    return center_payload(make_session(), get_settings(), mode)


@router.post("/center/todo/complete")
def center_todo_complete(body: dict) -> dict:
    """To Do 端勾选/取消勾选。若该远端任务映射了本地任务（st_id），
    走本地完成/重开全链路（远端打勾 + recurrence 生成下一轮 + 提醒注销）。"""
    list_id = str(body.get("list_id") or "")
    task_id = str(body.get("task_id") or "")
    done = bool(body.get("done"))
    st_id = body.get("st_id")
    if not list_id or not task_id:
        return {"ok": False, "error": "缺少 list_id / task_id"}

    from app.sync.graph_client import GraphClient, GraphError

    try:
        if st_id:  # 有本地映射 → 复用全链路（内含远端 PATCH，幂等）
            r = task_reopen(int(st_id)) if not done else task_complete(int(st_id))
            if "error" in r:
                return {"ok": False, "error": r["error"]}
        else:  # 纯远端任务 → 只 PATCH 远端状态
            GraphClient(get_settings()).update_task(
                list_id, task_id,
                {"status": "completed" if done else "notStarted"})
    except GraphError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "done": done}


@router.post("/center/todo/task")
def center_todo_add(body: dict) -> dict:
    """todo 模式快速添加：直接在 To Do 指定列表建任务（不进本地库）。"""
    title = str(body.get("title") or "").strip()
    list_id = str(body.get("list_id") or "").strip()
    if not title:
        return {"ok": False, "error": "标题不能为空"}
    if not list_id:
        return {"ok": False, "error": "缺少 list_id"}

    from app.sync.graph_client import GraphClient, GraphError

    payload: dict = {"title": title[:255]}
    due = str(body.get("due_date") or "").strip()  # YYYY-MM-DD（To Do 归一化为纯日期）
    if due:
        payload["dueDateTime"] = {"dateTime": f"{due}T12:00:00",
                                  "timeZone": "China Standard Time"}
    try:
        t = GraphClient(get_settings()).create_task(list_id, payload)
    except GraphError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "id": t.get("id")}


@router.post("/center/task/due")
def center_task_due(body: dict) -> dict:
    """拖拽改期（local 任务）：改写 raw_json 的 due_at，有映射则重推 To Do。
    body: {st_id, due_date: "YYYY-MM-DD" 或 ""（清空）}。
    仅手动/导入任务可改——学习通任务的截止以老师设置为准（下次轮询会还原）。"""
    from datetime import datetime

    from app.providers.chaoxing.mapper import BJ
    from app.schemas.canonical import CanonicalCourse, CanonicalTask
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphClient, GraphError

    try:
        st_id = int(body.get("st_id") or 0)
    except (TypeError, ValueError):
        st_id = 0
    due_date = str(body.get("due_date") or "").strip()
    if not st_id:
        return {"ok": False, "error": "缺少 st_id"}
    if due_date:
        try:
            datetime.strptime(due_date, "%Y-%m-%d")
        except ValueError:
            return {"ok": False, "error": "日期格式应为 YYYY-MM-DD"}

    s = get_settings()
    db = make_session()
    st = db.get(SourceTask, st_id)
    if st is None:
        return {"ok": False, "error": "任务不存在"}
    c = db.get(Course, st.course_id)
    if c is None:
        return {"ok": False, "error": "课程信息缺失"}
    if c.provider == "chaoxing":
        return {"ok": False, "error": "学习通任务的截止时间以老师设置为准，不支持拖拽改期"}

    # raw_json 就是序列化的 CanonicalTask：改 due_at 后哈希变化，重推即 PATCH 远端
    raw = json.loads(st.raw_json or "{}") or {}
    raw["due_at"] = (
        datetime.strptime(due_date, "%Y-%m-%d")
        .replace(hour=23, minute=59, tzinfo=BJ).astimezone(UTC).isoformat()
        if due_date else None
    )
    st.raw_json = json.dumps(raw, ensure_ascii=False)
    db.commit()

    pushed = False
    m = db.execute(select(TodoTask).where(
        TodoTask.source_task_id == st.id)).scalar_one_or_none()
    if m is not None:
        g = GraphClient(s)
        if g.has_refresh_token():
            try:
                course_c = CanonicalCourse(
                    provider=c.provider, provider_course_id=c.provider_course_id,
                    clazz_id=c.clazz_id, name=c.name, teacher=c.teacher)
                task = CanonicalTask.model_validate(raw)
                SyncEngine(db, g, s.todo_list_name).push(course_c, task)
                pushed = True
            except GraphError as e:
                return {"ok": True, "pushed": False,
                        "error": f"本地已改，To Do 推送失败：{e}"}
    return {"ok": True, "pushed": pushed, "due_at": raw["due_at"]}


@router.post("/center/todo/update")
def center_todo_update(body: dict) -> dict:
    """拖拽改期（todo 任务）：直接 PATCH To Do 的 dueDateTime。
    body: {list_id, task_id, due_date: "YYYY-MM-DD" 或 ""（清空）}。"""
    from datetime import datetime

    list_id = str(body.get("list_id") or "")
    task_id = str(body.get("task_id") or "")
    due_date = str(body.get("due_date") or "").strip()
    if not list_id or not task_id:
        return {"ok": False, "error": "缺少 list_id / task_id"}
    if due_date:
        try:
            datetime.strptime(due_date, "%Y-%m-%d")
        except ValueError:
            return {"ok": False, "error": "日期格式应为 YYYY-MM-DD"}

    from app.sync.graph_client import GraphClient, GraphError

    try:
        g = GraphClient(get_settings())
        if not g.has_refresh_token():
            return {"ok": False, "error": "To Do 未授权"}
        g.update_task(list_id, task_id, {"dueDateTime": None} if not due_date else {
            "dueDateTime": {"dateTime": f"{due_date}T12:00:00",
                            "timeZone": "China Standard Time"}})
    except GraphError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True}


@router.post("/center/todo/import")
def center_todo_import(body: dict) -> dict:
    """把一个 To Do 列表的任务导入本地库（手机端随手建的待办 → 本地追踪/提醒/重复）。
    body: {list_id}；已完成与已映射的自动跳过，幂等可重复执行。"""
    from datetime import datetime

    from app.providers.chaoxing.mapper import BJ
    from app.schemas.canonical import CanonicalTask
    from app.sync.engine import content_hash
    from app.sync.graph_client import GraphClient, GraphError

    list_id = str(body.get("list_id") or "").strip()
    if not list_id:
        return {"ok": False, "error": "缺少 list_id"}
    try:
        g = GraphClient(get_settings())
        if not g.has_refresh_token():
            return {"ok": False, "error": "To Do 未授权"}
        lst = next((x for x in g.list_lists() if x["id"] == list_id), None)
        tasks = g.list_tasks(list_id)
    except GraphError as e:
        return {"ok": False, "error": str(e)}
    if lst is None:
        return {"ok": False, "error": "列表不存在"}

    db = make_session()
    course = db.scalar(select(Course).where(
        Course.provider == "todo",
        Course.provider_course_id == f"todo:{list_id}").limit(1))
    if course is None:
        course = Course(provider="todo", provider_course_id=f"todo:{list_id}",
                        clazz_id="", name=lst.get("displayName") or "To Do")
        db.add(course)
        db.flush()

    imported = skipped = 0
    for t in tasks:
        if t.get("status") == "completed":
            skipped += 1
            continue
        ms_id = str(t.get("id") or "")
        if (not ms_id or db.scalar(select(TodoTask).where(
                TodoTask.ms_task_id == ms_id).limit(1))):
            skipped += 1
            continue
        # To Do 的 dueDateTime 是纯日期语义 → 折算成北京当天 23:59 的 UTC
        dd = (t.get("dueDateTime") or {}).get("dateTime") or ""
        if dd.startswith("0001"):
            dd = ""
        due = None
        if dd:
            try:
                due = (datetime.strptime(dd[:10], "%Y-%m-%d")
                       .replace(hour=23, minute=59, tzinfo=BJ).astimezone(UTC))
            except ValueError:
                due = None
        ct = CanonicalTask(
            provider="todo", provider_course_id=f"todo:{list_id}", clazz_id="",
            item_type="todo", provider_item_id=ms_id,
            title=str(t.get("title") or "（无标题）")[:120], due_at=due,
            importance="high" if t.get("importance") == "high" else "normal",
            raw_payload={"source": "todo_import"})
        st = SourceTask(
            provider="todo", course_id=course.id, item_type="todo",
            provider_item_id=ms_id, title=ct.title,
            raw_json=ct.model_dump_json(), content_hash=content_hash(ct),
            status="synced")
        db.add(st)
        db.flush()
        # 建好映射 + 哈希对齐：后续引擎对账视为已同步，不会重复创建/推送
        db.add(TodoTask(source_task_id=st.id, ms_list_id=list_id, ms_task_id=ms_id,
                        last_synced_hash=st.content_hash))
        imported += 1
    db.commit()
    return {"ok": True, "imported": imported, "skipped": skipped, "course": course.name}


# ---------------- 博客联动（脱敏快照导出，V2.0） ----------------

@router.get("/blog/config")
def blog_config_get() -> dict:
    from app.sync.blog_export import get_blog_path, snapshot_info
    path = get_blog_path(make_session())
    return {"path": path, **snapshot_info(path)}


@router.post("/blog/config")
def blog_config_post(body: dict) -> dict:
    from pathlib import Path

    from app.sync.blog_export import set_blog_path

    path = str(body.get("path", "")).strip()
    if path and not Path(path).is_dir():
        return {"ok": False, "error": f"目录不存在：{path}"}
    set_blog_path(make_session(), path)
    return {"ok": True, "path": path}


@router.post("/blog/export")
def blog_export_post() -> dict:
    from app.sync.blog_export import export_snapshot
    return export_snapshot(make_session())
