"""请求级可关闭资源登记（httpx.Client 等）。

与 db.py 的 _request_sessions 同思路：FastAPI 每个请求有独立 ContextVar 上下文，
请求内创建的资源登记到这里，由 main.py 的中间件在响应后统一 close（含异常分支）。
非请求路径（调度器/CLI/后台线程）ContextVar 为空，登记是 no-op，由 __del__ 兜底。

资源只需实现 close()；重复 close 必须幂等（客户端类已保证）。
"""
from __future__ import annotations

from contextvars import ContextVar
from typing import Protocol

_request_resources: ContextVar[list[Closable] | None] = ContextVar(
    "studysync_request_resources", default=None)


class Closable(Protocol):
    def close(self) -> None: ...


def register(resource: Closable) -> None:
    bucket = _request_resources.get()
    if bucket is not None:
        bucket.append(resource)


def begin_request() -> None:
    _request_resources.set([])


def close_request() -> None:
    for resource in _request_resources.get() or ():
        try:
            resource.close()
        except Exception:  # noqa: BLE001  关闭失败不影响响应
            pass
    _request_resources.set(None)
