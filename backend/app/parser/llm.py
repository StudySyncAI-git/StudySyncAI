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
from pydantic import BaseModel, Field, ValidationError, field_validator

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

    @field_validator("due_at", mode="before")
    @classmethod
    def _clean_due(cls, v: object) -> None | object:
        # 网关/模型有时把 JSON null 写成字符串 "null"/"None"
        return None if (isinstance(v, str) and v.strip().lower() in ("null", "none", "")) else v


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
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT.format(today=today.isoformat())},
            {"role": "user", "content": USER_TEMPLATE.format(
                course=course or "未知", sender=sender or "老师",
                title=title, content=content[:1500])},
        ]
        # 第一层：json_schema 严格输出
        body = {"model": self.model, "messages": messages,
                "response_format": {"type": "json_schema", "json_schema": _JSON_SCHEMA},
                "temperature": 0.1, "max_tokens": 800}
        raw, failed = self._chat(body)
        # 第二层：仅当「请求成功但 content 为空」才降级重试。
        # 502/超时等网关故障重试同样的请求只会翻倍耗时（实测每轮白等 20s），
        # 这类失败交给下一轮采集的冷却窗口后再试。
        if raw is None and not failed:
            log.info("json_schema 模式未取到内容，降级重试")
            body2 = {"model": self.model, "messages": messages + [
                {"role": "system", "content": "只输出一个 JSON 对象，不要任何其他文字。"}],
                "temperature": 0.1, "max_tokens": 800}
            raw, _ = self._chat(body2)
        if raw is None:
            return None
        # 第三层：剥掉可能的 markdown 围栏与前后杂文字
        text = raw.strip()
        if text.startswith("```"):
            text = text.strip("`").lstrip("json").strip()
        if not text.startswith("{"):
            i, j = text.find("{"), text.rfind("}")
            if i >= 0 and j > i:
                text = text[i:j + 1]
        try:
            return NoticeAnalysis.model_validate(json.loads(text))
        except (json.JSONDecodeError, ValidationError, ValueError) as e:
            # 空对象/缺字段（长文本 + 严格 schema 的边缘案例）：补一条硬性要求重试一次
            log.info("LLM 输出异常（%s），重试一次", e)
            body3 = {**body, "messages": messages + [
                {"role": "system", "content": "上次输出不完整。重新输出，必须包含全部六个字段："
                 "classification、title、description、due_at、confidence、reason。"}]}
            raw3, _ = self._chat(body3)
            if raw3:
                t3 = raw3.strip()
                i, j = t3.find("{"), t3.rfind("}")
                if i >= 0 and j > i:
                    try:
                        return NoticeAnalysis.model_validate(json.loads(t3[i:j + 1]))
                    except (json.JSONDecodeError, ValidationError, ValueError):
                        pass
            return None

    def _chat(self, body: dict) -> tuple[str | None, bool]:
        """发起对话，返回 (content, 请求是否失败)。

        第二个返回值区分「网关/网络失败」与「请求成功但没有可用内容」——
        前者不在同一轮内重试，避免坏网关把整轮采集拖慢一倍。
        """
        timeout = getattr(self.s, "llm_timeout_s", 45.0)
        try:
            r = httpx.post(f"{self.base_url}/chat/completions", json=body,
                           headers={"Authorization": f"Bearer {self.api_key}"},
                           timeout=timeout)
            if r.status_code != 200:
                log.warning("LLM 调用失败 %s: %s", r.status_code, r.text[:200])
                return None, True
            msg = r.json()["choices"][0]["message"]
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content, False
            # 思考型模型：答案可能藏在 reasoning_content，或整体在别处
            for k in ("reasoning_content", "reasoning"):
                v = msg.get(k)
                if isinstance(v, str) and "{" in v:
                    return v, False
            return None, False
        except (httpx.HTTPError, KeyError, ValueError) as e:
            log.warning("LLM 请求异常: %s", e)
            return None, True

    @staticmethod
    def prompt_version() -> str:
        return PROMPT_VERSION
