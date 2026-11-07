# -*- coding: utf-8 -*-
"""一次性清理：合并重复的 StudySync 列表 + 清理本地 mock 数据。"""
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, ".")

from app.core.config import get_settings
from app.sync.graph_client import GraphClient

g = GraphClient(get_settings())

lists = {l["displayName"]: l["id"] for l in
         g._g("GET", "/me/todo/lists").json()["value"]
         if l["displayName"].startswith("StudySync")}
print("清理前:", sorted(lists))

for name in ["StudySync", "StudySync (1)", "StudySync (2)"]:
    if name in lists:
        g._g("DELETE", f"/me/todo/lists/{lists[name]}")
        print(f"  已删除: {name}")

if "StudySync (3)" in lists:
    r = g._g("PATCH", f"/me/todo/lists/{lists['StudySync (3)']}",
             {"displayName": "StudySync"})
    print("  已改名: StudySync (3) → StudySync")

# 验证 ensure_list 修复：应直接命中现有列表，不再新建
found = g.ensure_list("StudySync")
after = [l["displayName"] for l in g._g("GET", "/me/todo/lists").json()["value"]]
tasks = g._g("GET", f"/me/todo/lists/{found}/tasks").json().get("value", [])
print(f"验证 ensure_list → {found[:16]}...；列表总数 {len(after)}；StudySync 任务 {len(tasks)} 条")

# ④ 清理本地 mock 演示数据
from sqlalchemy import delete, select
from app.db import make_session
from app.models import Course, SourceTask, SyncRecord, TodoTask

db = make_session()
mock_ids = db.scalars(select(SourceTask.id).where(SourceTask.provider == "mock")).all()
db.execute(delete(TodoTask).where(TodoTask.source_task_id.in_(mock_ids)))
db.execute(delete(SyncRecord).where(SyncRecord.source_task_id.in_(mock_ids)))
db.execute(delete(SourceTask).where(SourceTask.provider == "mock"))
db.execute(delete(Course).where(Course.provider == "mock"))
db.commit()
print(f"本地 mock 数据已清理（{len(mock_ids)} 条任务及其映射/记录）")
