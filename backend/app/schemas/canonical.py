"""CanonicalTask：Provider 层唯一出口形态（架构文档 §四）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

# "todo" = 从 Microsoft To Do 导入的任务（V1.2 任务中心导入功能）；
# 只由导入链路产生，学习通采集不会出现该类型。
ItemType = Literal["homework", "exam", "quiz", "notice", "important_notice", "todo"]


class CanonicalCourse(BaseModel):
    provider: str
    provider_course_id: str
    clazz_id: str
    name: str
    teacher: str = ""
    term: str = ""


class CanonicalTask(BaseModel):
    provider: str
    provider_course_id: str
    clazz_id: str
    item_type: ItemType
    provider_item_id: str
    title: str
    description: str | None = None
    url: str | None = None
    publish_at: datetime | None = None      # 一律 aware UTC
    due_at: datetime | None = None          # 作业/测验截止；考试取开考时间
    exam_start_at: datetime | None = None   # 考试开考时间
    exam_end_at: datetime | None = None
    importance: Literal["high", "normal", "low"] = "normal"
    raw_payload: dict[str, Any] = Field(default_factory=dict)

    def semantic_dict(self) -> dict[str, Any]:
        """参与 content_hash 的语义字段（剔除展示层噪声）。"""
        return {
            "item_type": self.item_type,
            "title": self.title.strip(),
            "description": (self.description or "").strip(),
            "due_at": self.due_at.isoformat() if self.due_at else None,
            "exam_end_at": self.exam_end_at.isoformat() if self.exam_end_at else None,
            "url": self.url,
        }
