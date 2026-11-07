"""AIHubMix（OpenAI 兼容）LLM 客户端：JSON Schema 结构化输出。

- API Key 优先取 keyring（K_AI_KEY），回落 .env
- 未配置 Key → available()=False，管线自动跳过 AI（通知维持 ignored，不阻塞主链路）
- 模型可配置（默认 gpt-4o-mini；AIHubMix 透传各家模型）
"""
from __future__ import annotations

import json
import logging
from datetime import date
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.core import security
from app.core.config import Settings
from app.parser.prompts import PROMPT_VERSION, SYSTEM_PROMPT, USER_TEMPLATE

log = logging.getLogger("parser.llm")


class NoticeAnalysis(BaseModel):
    """AI 对一条手写通知的结构化分析结果。"""
    classification: str = Field(description="homework/exam/quiz/important_notice/announcement")
    title: str = Field(default="", description="提炼的任务标题（≤20字，动宾结构）")
    description: str = Field(default="", description="一句话摘要")
    due_at: str | None = Field(default=None, description="北京时间 ISO，无明确时间则 null")
    confidence: float = Field(ge=0, le=1, description="判断置信度")
    reason: str = Field(default="", description="判断理由（一句话）")


_JSON_SCHEMA: dict[str, Any] = {
    "name": "notice_analysis",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "classification": {"type": "string",
                               "enum": ["homework", "exam", "quiz",
                                        "important_notice", "announcement"]},
            "title": {"type": "string"},
            "description": {"type": "string"},
            "due_at": {"type": ["string", "null"]},
            "confidence": {"type": "number"},
            "reason": {"type": "string"},
        },
        "required": ["classification", "title", "description", "due_at",
                     "confidence", "reason"],
        "additionalProperties": False,
    },
}


class LLMClient:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self.api_key = security.get_secret(security.K_AI_KEY) or settings.aihubmix_api_key
        self.base_url = settings.aihubmix_base_url.rstrip("/")
        self.model = settings.llm_model

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def analyze_notice(self, course: str, sender: str, title: str,
                       content: str, today: date) -> NoticeAnalysis | None:
        """单条通知 → 结构化分析。失败（网络/格式/无 Key）返回 None，由调用方降级。"""
        if not self.available:
            return None
        body = {
            "model": self.model,
            "messages": [
                {"role": "system",
                 "content": SYSTEM_PROMPT.format(today=today.isoformat())},
                {"role": "user",
                 "content": USER_TEMPLATE.format(
                     course=course or "未知", sender=sender or "老师",
                     title=title, content=content[:1500])},
            ],
            "response_format": {"type": "json_schema", "json_schema": _JSON_SCHEMA},
            "temperature": 0.1,
            "max_tokens": 500,
        }
        try:
            r = httpx.post(
                f"{self.base_url}/chat/completions", json=body,
                headers={"Authorization": f"Bearer {self.api_key}"}, timeout=60)
            if r.status_code != 200:
                log.warning("LLM 调用失败 %s: %s", r.status_code, r.text[:200])
                return None
            raw = r.json()["choices"][0]["message"]["content"]
            return NoticeAnalysis.model_validate(json.loads(raw))
        except (httpx.HTTPError, KeyError, json.JSONDecodeError, ValidationError,
                ValueError) as e:
            log.warning("LLM 解析异常: %s", e)
            return None

    @staticmethod
    def prompt_version() -> str:
        return PROMPT_VERSION
