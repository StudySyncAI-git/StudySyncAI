"""BM25 检索（纯本地，零外部依赖；embedding 升级位已留）"""
from __future__ import annotations

import logging
import re

import jieba
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.knowledge.models import KbChunk, KbDocument

log = logging.getLogger("kb.search")

STOPWORDS = {"的", "了", "在", "是", "我", "有", "和", "就", "不", "人", "都",
             "一", "一个", "上", "也", "很", "到", "说", "要", "去", "你",
             "会", "着", "没有", "看", "好", "自己", "这", "那", "怎么",
             "什么", "哪些", "如何", "请问", "帮我", "告诉", "能", "吗",
             "呢", "吧", "啊", "请", "为", "为什么", "哪个", "多少"}


def tokenize(text: str) -> list[str]:
    """中文分词 + 去停用词"""
    words = jieba.lcut(text.lower())
    return [w for w in words if w.strip() and w not in STOPWORDS
            and not re.match(r"^[a-zA-Z0-9]+$", w) or len(w) > 2]


def bm25_search(db: Session, query: str, course_id: int | None = None,
                top_k: int = 8) -> list[dict]:
    """简易 BM25：在 kb_chunks 上做词频×逆文档频检索。"""
    q_tokens = tokenize(query)
    if not q_tokens:
        return []
    stmt = select(KbChunk)
    if course_id:
        stmt = stmt.where(KbChunk.course_id == course_id)
    all_chunks = db.scalars(stmt).all()
    if not all_chunks:
        return []
    # 建立文档频率
    doc_tokens: list[list[str]] = []
    for c in all_chunks:
        doc_tokens.append(c.tokens.split())
    df: dict[str, int] = {}
    for tokens in doc_tokens:
        for t in set(tokens):
            df[t] = df.get(t, 0) + 1
    N = len(all_chunks)
    avg_len = sum(len(t) for t in doc_tokens) / N
    k1, b = 1.5, 0.75
    scored: list[tuple[float, int]] = []
    for idx, tokens in enumerate(doc_tokens):
        score = 0.0
        dl = len(tokens)
        for qt in q_tokens:
            tf = tokens.count(qt)
            if tf == 0:
                continue
            idf = __import__("math").log(1 + (N - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5))
            score += idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * dl / avg_len))
        if score > 0:
            scored.append((score, idx))
    scored.sort(key=lambda x: -x[0])
    results = []
    for score, idx in scored[:top_k]:
        c = all_chunks[idx]
        doc = db.get(KbDocument, c.doc_id)
        results.append({
            "chunk_id": c.id, "doc_id": c.doc_id, "doc_name": doc.name if doc else "?",
            "page": c.page, "text": c.text[:400], "score": round(score, 3),
        })
    return results
