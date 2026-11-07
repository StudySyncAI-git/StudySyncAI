# -*- coding: utf-8 -*-
"""一次性修复：superseded 弱源行的 To Do 映射转移给同课程同标题的强源行。"""
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, ".")

from sqlalchemy import select

from app.db import make_session
from app.models import Course, SourceTask, TodoTask
from app.sync.pipeline import _norm_title

db = make_session()
fixed = 0
for st in db.scalars(select(SourceTask).where(
        SourceTask.status == "superseded",
        SourceTask.provider_item_id.like("mwork:%"))).all():
    m = db.execute(select(TodoTask).where(
        TodoTask.source_task_id == st.id)).scalar_one_or_none()
    if m is None:
        continue
    c = db.get(Course, st.course_id)
    dup = db.scalar(select(SourceTask).where(
        SourceTask.course_id == st.course_id,
        SourceTask.id != st.id,
        SourceTask.item_type.in_(["homework", "exam", "quiz"]),
        SourceTask.status != "superseded",
        SourceTask.title == st.title).limit(1))
    if dup is None:
        # 宽松匹配（标题可能有空格差异）
        for cand in db.scalars(select(SourceTask).where(
                SourceTask.course_id == st.course_id,
                SourceTask.id != st.id,
                SourceTask.status != "superseded")).all():
            if _norm_title(cand.title) == _norm_title(st.title):
                dup = cand
                break
    if dup is None:
        print(f"  ? 无强源对应: {st.title}")
        continue
    dup_m = db.execute(select(TodoTask).where(
        TodoTask.source_task_id == dup.id)).scalar_one_or_none()
    if dup_m is not None:
        print(f"  - 双方都有映射（不应发生）: {st.title}")
        continue
    m.source_task_id = dup.id
    m.last_synced_hash = dup.content_hash
    dup.status = "synced"
    db.commit()
    fixed += 1
    print(f"  ✓ 迁移: {st.title} → {dup.provider_item_id[:20]}")

print(f"共迁移 {fixed} 条映射")
