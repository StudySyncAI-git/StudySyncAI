"""测试夹具：内存库 + 假 Graph 客户端。"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Base

import app.knowledge.models  # noqa: F401  kb 表随 create_all 建表（planner 会查）


@pytest.fixture
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    yield sessionmaker(bind=eng, expire_on_commit=False)()


class FakeGraph:
    """记录 create/update/delete 调用的假 Graph 客户端（支持故障注入）。"""

    def __init__(self):
        self.created: list[tuple[str, dict]] = []
        self.updated: list[tuple[str, dict]] = []
        self.deleted: list[str] = []
        self.tasks: dict[str, dict] = {}
        self.fail_next = False

    def ensure_list(self, name: str) -> str:
        return "list-1"

    def list_lists(self) -> list[dict]:
        return [{"id": "list-1", "displayName": "任务",
                 "wellknownListName": "defaultList"}]

    def has_refresh_token(self) -> bool:
        return True

    def create_task(self, list_id: str, payload: dict) -> dict:
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("模拟网络故障")
        tid = f"t{len(self.created) + 1}"
        self.created.append((tid, payload))
        self.tasks[tid] = dict(payload, status="notStarted", id=tid)
        return {"id": tid, "@odata.etag": f"e{len(self.created)}"}

    def update_task(self, list_id: str, task_id: str, patch: dict) -> dict:
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("模拟网络故障")
        self.updated.append((task_id, patch))
        if task_id in self.tasks:  # 远端存在才回写（纯 PATCH 场景可能没先建过）
            self.tasks[task_id].update(patch)
        return {"id": task_id, "@odata.etag": "e-upd"}

    def delete_task(self, list_id: str, task_id: str) -> None:
        self.deleted.append(task_id)
        self.tasks.pop(task_id, None)

    def list_tasks(self, list_id: str) -> list[dict]:
        return list(self.tasks.values())


@pytest.fixture
def fake_graph():
    return FakeGraph()
