"""SQLAlchemy 模型（对应架构文档 §五，V0.0 修正：课程粒度 = courseid × clazzid）。"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # 统一存 naive UTC


class Base(DeclarativeBase):
    pass


class Course(Base):
    __tablename__ = "courses"
    __table_args__ = (UniqueConstraint("provider", "provider_course_id", "clazz_id",
                                       name="uq_course"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    provider_course_id: Mapped[str] = mapped_column(String(64))
    clazz_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    teacher: Mapped[str] = mapped_column(String(255), default="")
    term: Mapped[str] = mapped_column(String(64), default="")
    sync_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SourceTask(Base):
    """学习通原始任务：唯一事实来源，raw_json 支持完整重放。"""
    __tablename__ = "source_tasks"
    __table_args__ = (UniqueConstraint("provider", "course_id", "item_type",
                                       "provider_item_id", name="uq_source_task"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"))
    item_type: Mapped[str] = mapped_column(String(16))  # homework/exam/quiz/notice
    provider_item_id: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(512))
    raw_json: Mapped[str] = mapped_column(Text, default="{}")
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24), default="discovered")
    # 重复任务（学微软 To Do）：daily/weekly/monthly/yearly；空 = 不重复。
    # 刻意放独立列而非 raw_json——不进 content_hash，改周期不触发 To Do 内容重推。
    recurrence: Mapped[str] = mapped_column(String(16), default="")
    # 自定义提醒（截止前 N 分钟，JSON 数组字符串）；空 = 用全局 REMINDER_STAGES。
    reminder_minutes: Mapped[str] = mapped_column(Text, default="")
    # AI 学习计划（FR-6）：{steps:[{title,note,date}], generated_at, model}
    plan_json: Mapped[str] = mapped_column(Text, default="")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ParseRecord(Base):
    __tablename__ = "parse_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_task_id: Mapped[int] = mapped_column(ForeignKey("source_tasks.id"))
    model: Mapped[str] = mapped_column(String(64), default="")
    prompt_version: Mapped[str] = mapped_column(String(32), default="")
    input_excerpt: Mapped[str] = mapped_column(Text, default="")
    output_json: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    # accepted / corrected / rejected / manual_required
    verdict: Mapped[str] = mapped_column(String(24), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TodoTask(Base):
    """source_task ↔ To Do 任务映射：source_task_id 唯一 = 同一任务绝不重复创建。"""
    __tablename__ = "todo_tasks"
    __table_args__ = (UniqueConstraint("source_task_id", name="uq_todo_source"),
                      UniqueConstraint("ms_list_id", "ms_task_id", name="uq_todo_remote"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_task_id: Mapped[int] = mapped_column(ForeignKey("source_tasks.id"))
    ms_list_id: Mapped[str] = mapped_column(String(128))
    ms_task_id: Mapped[str] = mapped_column(String(128))
    last_synced_hash: Mapped[str] = mapped_column(String(64), default="")
    last_synced_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    remote_status: Mapped[str] = mapped_column(String(24), default="active")
    status: Mapped[str] = mapped_column(String(24), default="active")


class SyncRecord(Base):
    __tablename__ = "sync_records"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_idem"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_task_id: Mapped[int] = mapped_column(ForeignKey("source_tasks.id"))
    action: Mapped[str] = mapped_column(String(16))   # create/update/delete/complete/skip
    status: Mapped[str] = mapped_column(String(16))   # success/failed/pending
    idempotency_key: Mapped[str] = mapped_column(String(255))
    error: Mapped[str] = mapped_column(Text, default="")
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    graph_etag: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class UserSetting(Base):
    __tablename__ = "user_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class FocusSession(Base):
    """专注会话（FR-9）：计时器/手动补录产生的学习时长，热力图的数据源。
    started_at 存 naive UTC；聚合按北京时间分日（深夜学习不能算错天）。"""
    __tablename__ = "focus_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    duration_min: Mapped[int] = mapped_column(Integer)  # 1~1440
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id"), nullable=True)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
