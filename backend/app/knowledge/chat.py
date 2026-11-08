"""知识库问答：BM25 检索 → LLM 生成带引用回答（用户配置的接口）"""
from __future__ import annotations

import logging

import httpx
from sqlalchemy.orm import Session

from app.core import security
from app.core.settings_service import effective_settings
from app.knowledge.search import bm25_search

log = logging.getLogger("kb.chat")

SYSTEM_PROMPT = """你是课程资料助教。基于以下检索到的资料片段回答学生问题。

规则：
1. 只用资料片段中的信息回答；资料里没有的明确说「资料里没有找到相关内容」
2. 回答末尾列出引用的资料片段编号，如「[1]」「[1][3]」
3. 用简洁中文回答，重要结论加粗
4. 如果问题涉及具体数字/时间/人名，务必指出它在哪个片段中"""


def ask(db: Session, question: str, course_id: int | None = None) -> dict:
    """问答：检索 → 生成 → 返回 {answer, citations, model}"""
    s = effective_settings(db)
    api_key = security.get_secret(security.K_AI_KEY) or s.aihubmix_api_key
    if not api_key:
        return {"error": "未配置 AI 接口（设置 → AI 接口）"}

    chunks = bm25_search(db, question, course_id=course_id, top_k=6)
    if not chunks:
        return {"answer": "知识库是空的或没有检索到相关内容。先去「知识库」页面导入课程资料。",
                "citations": [], "model": None}

    context_parts = []
    for i, c in enumerate(chunks, 1):
        context_parts.append(f"[{i}] {c['doc_name']} 第{c['page']}页/处:\n{c['text']}")
    context = "\n\n".join(context_parts)

    try:
        r = httpx.post(
            f"{s.aihubmix_base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=120,
            json={"model": s.llm_model, "temperature": 0.2, "max_tokens": 1500,
                  "messages": [
                      {"role": "system", "content": SYSTEM_PROMPT},
                      {"role": "user",
                       "content": f"资料片段：\n{context}\n\n学生问题：{question}"}]})
        if r.status_code != 200:
            return {"error": f"AI 调用失败 {r.status_code}: {r.text[:200]}"}
        msg = r.json()["choices"][0]["message"]
        answer = msg.get("content") or msg.get("reasoning_content") or ""
        if not answer.strip():
            return {"error": "AI 返回空内容（请重试）"}
    except (httpx.HTTPError, KeyError, ValueError) as e:
        return {"error": f"AI 请求异常: {e}"}

    return {"answer": answer.strip(), "citations": chunks, "model": s.llm_model}
