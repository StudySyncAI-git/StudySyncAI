# -*- coding: utf-8 -*-
"""V1.1 知识库表结构（继承 Base，自动建表）"""
from __future__ import annotations

from sqlalchemy import Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, utcnow


class KbDocument(Base):
    """已入库文档（来自学习通资料/手动导入）"""
    __tablename__ = "kb_documents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(Integer, index=True)  # courses.id
    name: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str] = mapped_column(Text)
    data_id: Mapped[str] = mapped_column(Integer, index=True)  # 学习通资料 ID
    # V1.2.2 章节型：卡片附件的 objectid（32 位十六进制，与 int 型 data_id 不同源）
    objectid: Mapped[str] = mapped_column(String(40), default="", index=True)
    origin: Mapped[str] = mapped_column(String(16), default="folder")  # folder / chapter
    file_type: Mapped[str] = mapped_column(String(16), default="")  # pdf/docx/pptx/other
    size: Mapped[int] = mapped_column(Integer, default=0)  # bytes
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(24), default="pending")  # pending/parsing/indexed/failed
    error: Mapped[str] = mapped_column(Text, default="")
    ingested_at: Mapped[float] = mapped_column(Float, default=0)  # epoch seconds
    created_at = mapped_column(Text, default="")


class KbChunk(Base):
    """文档分块（供 BM25 检索）"""
    __tablename__ = "kb_chunks"
    __table_args__ = (Index("idx_kb_chunk_doc", "doc_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc_id: Mapped[int] = mapped_column(Integer, index=True)
    course_id: Mapped[int] = mapped_column(Integer, index=True)
    ordinal: Mapped[int] = mapped_column(Integer, default=0)
    page: Mapped[int] = mapped_column(Integer, default=0)  # PDF 页码 / PPT slide
    text: Mapped[str] = mapped_column(Text)          # 原文
    tokens: Mapped[str] = mapped_column(Text)        # jieba 分词后（供 LIKE 检索）
