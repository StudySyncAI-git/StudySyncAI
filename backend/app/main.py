"""FastAPI 入口（V0.1 骨架）。开发运行：uvicorn app.main:app --port 8710"""
from __future__ import annotations

from contextlib import asynccontextmanager
from logging import getLogger

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import app.knowledge.models  # noqa: F401  确保知识库表随 create_all 建表
from app.api.routes import router
from app.core import resources
from app.core.config import bundle_dir, get_settings
from app.core.instance import InstanceLock
from app.core.logging import setup_logging
from app.db import begin_request_sessions, close_request_sessions, ensure_columns, make_engine
from app.models import Base
from app.scheduler import start_scheduler, stop_scheduler

log = getLogger("app.main")


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    setup_logging(s.log_level)
    lock = InstanceLock(s.data_dir / "studysync.lock")
    if not lock.acquire():
        raise RuntimeError("StudySync AI 已在运行（单实例锁被占用）")
    _eng = make_engine()
    Base.metadata.create_all(_eng)  # 开发期兜底；正式迁移走 alembic
    added = ensure_columns(_eng)    # 旧库补新列（recurrence/reminder_minutes 等）
    if added:
        log.info("轻量迁移：补了 %d 列", added)
    start_scheduler()
    # 启动时自动采集一轮（开关 poll_on_startup；后台线程，不阻塞界面）
    from app.scheduler import startup_poll_once
    startup_poll_once()
    # 已登录但从未存过身份资料的老用户：后台补抓一次姓名/头像（失败静默）
    import threading as _th

    from app.sync.profile import backfill_if_missing
    _th.Thread(target=backfill_if_missing, daemon=True).start()
    try:
        yield
    finally:
        stop_scheduler()
        lock.release()


app = FastAPI(title="StudySync AI", version="1.5.9", lifespan=lifespan)
app.include_router(router)
from app.core.lan import install_lan_guard  # noqa: E402

install_lan_guard(app)  # 非本机来源访问 /api/* 需配对令牌（本机不受影响）


@app.middleware("http")
async def request_session_guard(request, call_next):
    """每个请求创建的所有 DB session 在响应后统一关闭（含异常分支）。

    覆盖 routes.py 全部 make_session() 调用点；非请求路径（调度器/CLI）不经过
    此中间件，ContextVar 为空，行为与旧版一致。
    """
    begin_request_sessions()
    resources.begin_request()
    try:
        return await call_next(request)
    finally:
        close_request_sessions()
        resources.close_request()


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"], allow_headers=["*"],
)

# 单进程部署：托管前端静态构建（web/out，BUILD_MODE=static npm run build 产物）。
# API 路由已先注册，静态仅在未命中 API 时兜底 → http://127.0.0.1:8710 即完整界面。

_STATIC = bundle_dir() / "web" / "out"
if _STATIC.exists():
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=str(_STATIC), html=True), name="web")
