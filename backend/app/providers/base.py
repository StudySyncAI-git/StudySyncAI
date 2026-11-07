"""LearningProvider 协议：未来 Moodle/Canvas 的接入点。"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.schemas.canonical import CanonicalCourse, CanonicalTask


class ProviderError(Exception):
    """数据源异常（含风控信号：见 AntiSpiderError）。"""


class AntiSpiderError(ProviderError):
    """触发反爬验证页 —— 红线：立即停止采集，人工处理。"""


class LoginExpiredError(ProviderError):
    """会话过期 —— 通知用户重新扫码，绝不自动重登。"""


@runtime_checkable
class LearningProvider(Protocol):
    name: str

    def is_healthy(self) -> bool: ...
    def fetch_courses(self) -> list[CanonicalCourse]: ...
    def fetch_tasks(self, course: CanonicalCourse) -> list[CanonicalTask]: ...
