# -*- coding: utf-8 -*-
"""一次性修复：同 provider_item_id 分裂成多行的任务 → 保留先创建行，其余关闭。"""
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, ".")

from collections import defaultdict

from sqlalchemy import select

from app.db import make_session
from app.models import SourceTask, TodoTask
from app.sync.engine import SyncEngine
from app.sync.graph_client import GraphClient
from app.core.config import get_settings

db = make_session()
groups = defaultdict(list)
for st in db.scalars(select(SourceTask).where(
        SourceTask.item_type.in_(["homework", "exam", "quiz"]))).all():
    groups[(st.provider, st.item_type, st.provider_item_id)].append(st)

engine = SyncEngine(db, GraphClient(get_settings()), get_settings().todo_list_name)
fixed = 0
for key, rows in groups.items():
    if len(rows) < 2:
        continue
    rows.sort(key=lambda s: s.id)  # 保留最先创建的
    keep = rows[0]
    for dup in rows[1:]:
        keep_m = db.execute(select(TodoTask).where(
            TodoTask.source_task_id == keep.id)).scalar_one_or_none()
        dup_m = db.execute(select(TodoTask).where(
            TodoTask.source_task_id == dup.id)).scalar_one_or_none()
        if dup_m is not None and keep_m is None:
            dup_m.source_task_id = keep.id          # 映射归并
            dup_m.last_synced_hash = keep.content_hash
            keep.status = "synced"
        elif dup_m is not None:
            engine.close_ended(dup)                  # 双映射：关闭多余待办
        dup.status = "superseded"
        db.commit()
        fixed += 1
        print(f"  ✓ 合并: {dup.title}（课程漂移行 #{dup.id}）")
print(f"共处理 {fixed} 条分裂行")
