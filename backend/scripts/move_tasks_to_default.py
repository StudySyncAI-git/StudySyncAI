# -*- coding: utf-8 -*-
"""一次性迁移：把 StudySync 专用列表中的任务迁入系统默认「任务」列表。

Graph To Do API 不支持任务跨列表移动 → 重建法：
  逐条 读取旧任务 → 在默认列表创建同内容新任务 → 更新本地映射（ms_task_id）→
  最后删除旧列表（连同旧任务）。
映射表更新保证后续变更检测/更新路径不中断。
"""
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, ".")

from sqlalchemy import select
from app.core.config import get_settings
from app.db import make_session
from app.models import TodoTask, UserSetting
from app.sync.graph_client import GraphClient

CARRY = ("title", "importance", "status", "isReminderOn", "body",
         "dueDateTime", "reminderDateTime", "linkedResource", "createdDateTime")

g = GraphClient(get_settings())
db = make_session()

# 目标：系统默认列表
default_id = g.ensure_list("")
print(f"目标：系统默认列表 {default_id[:18]}...")

# 源：StudySync 专用列表
src = next((l for l in g._g("GET", "/me/todo/lists").json()["value"]
            if l["displayName"] == "StudySync"
            and l.get("wellknownListName") in ("", None, "none")), None)
if src is None:
    print("没有 StudySync 专用列表，无需迁移")
    sys.exit(0)
src_id = src["id"]

old_tasks = {t["id"]: t for t in
             g._g("GET", f"/me/todo/lists/{src_id}/tasks").json().get("value", [])}
print(f"源列表任务 {len(old_tasks)} 条")

mappings = db.scalars(select(TodoTask).where(TodoTask.ms_list_id == src_id)).all()
print(f"本地映射 {len(mappings)} 条")

moved = 0
for m in mappings:
    old = old_tasks.get(m.ms_task_id)
    if old is None:
        print(f"  ! 映射 {m.ms_task_id[:16]} 在源列表中不存在，跳过（对端已删）")
        continue
    payload = {k: old[k] for k in CARRY if k in old and old[k] is not None}
    new = g.create_task(default_id, payload)
    m.ms_list_id, m.ms_task_id = default_id, new["id"]
    db.commit()
    moved += 1
    print(f"  迁移: {old['title'][:40]}")

# 删除旧列表（连同旧任务副本）
g._g("DELETE", f"/me/todo/lists/{src_id}")
print(f"已删除旧列表 StudySync（迁移 {moved} 条）")

# 清掉列表 ID 缓存，下轮按新配置（默认列表）解析
for key in ("ms_list_id", "ms_list_name"):
    row = db.get(UserSetting, key)
    if row is not None:
        db.delete(row)
db.commit()

final = len(g._g("GET", f"/me/todo/lists/{default_id}/tasks").json().get("value", []))
print(f"默认列表现有任务 {final} 条")
