"""FastAPI 入口（V0.1 骨架）。开发运行：uvicorn app.main:app --port 8710"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.core.config import get_settings
from app.core.instance import InstanceLock
from app.core.logging import setup_logging
from app.db import make_engine
from app.models import Base
from app.scheduler import start_scheduler


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    setup_logging(s.log_level)
    lock = InstanceLock(s.data_dir / "studysync.lock")
    if not lock.acquire():
        raise RuntimeError("StudySync AI 已在运行（单实例锁被占用）")
    Base.metadata.create_all(make_engine())  # 开发期兜底；正式迁移走 alembic
    sched = start_scheduler()
    try:
        yield
    finally:
        if sched:
            sched.shutdown(wait=False)
        lock.release()


app = FastAPI(title="StudySync AI", version="1.0.0", lifespan=lifespan)
app.include_router(router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"], allow_headers=["*"],
)
