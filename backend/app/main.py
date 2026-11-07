"""FastAPI 入口（V0.1 骨架）。开发运行：uvicorn app.main:app --port 8710"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db import make_engine
from app.models import Base


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    setup_logging(s.log_level)
    Base.metadata.create_all(make_engine())  # 开发期兜底；正式迁移走 alembic
    yield


app = FastAPI(title="StudySync AI", version="0.1.0", lifespan=lifespan)
app.include_router(router)
