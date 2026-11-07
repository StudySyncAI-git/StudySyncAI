"""测试夹具：内存库 + 假 Graph 客户端。"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Base


@pytest.fixture
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    yield sessionmaker(bind=eng, expire_on_commit=False)()


class FakeGraph:
    """记录 create/update 调用的假 Graph 客户端。"""

    def __init__(self):
        self.created: list[tuple[str, dict]] = []
        self.updated: list[tuple[str, dict]] = []
        self.tasks: dict[str, dict] = {}

    def ensure_list(self, name: str) -> str:
        return "list-1"

    def create_task(self, list_id: str, payload: dict) -> dict:
        tid = f"t{len(self.created) + 1}"
        self.created.append((tid, payload))
        self.tasks[tid] = dict(payload)
        return {"id": tid, "@odata.etag": f"e{len(self.created)}"}

    def update_task(self, list_id: str, task_id: str, patch: dict) -> dict:
        self.updated.append((task_id, patch))
        self.tasks[task_id].update(patch)
        return {"id": task_id, "@odata.etag": "e-upd"}


@pytest.fixture
def fake_graph():
    return FakeGraph()
