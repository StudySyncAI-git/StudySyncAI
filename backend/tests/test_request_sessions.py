"""请求级 DB session 生命周期：每个请求创建的 session 必须在响应后关闭。

回归保护：V1.5.9 之前 routes.py 43 处 make_session() 全靠 GC 回收，异常分支
会真泄漏。现在由 main.py 的 request_session_guard 中间件统一关闭。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.db import _request_sessions


def test_request_sessions_closed_and_cleared():
    from fastapi.testclient import TestClient

    from app.main import app

    closed = []
    original = Session.close

    def spy(self):
        result = original(self)
        closed.append({"in_transaction": self.in_transaction(),
                       "identity_len": len(self.identity_map)})
        return result

    Session.close = spy
    try:
        client = TestClient(app)
        # health 不建 session；dashboard 建 1 个（cx_profile 复用同一个 db）
        client.get("/api/system/health")
        assert len(closed) == 0
        client.get("/api/dashboard")
        assert len(closed) >= 1
        # close 时事务已结束、身份表已清空（不是仅从上下文里摘掉引用）
        assert all(not c["in_transaction"] for c in closed)
        assert all(c["identity_len"] == 0 for c in closed)
        # 响应结束后 ContextVar 归零，不污染下一个请求
        assert _request_sessions.get() is None
    finally:
        Session.close = original


def test_non_request_make_session_not_registered():
    """调度器/CLI 路径（无请求上下文）的 session 不被登记，行为保持旧状。"""
    from app.db import make_session

    assert _request_sessions.get() is None
    db = make_session("sqlite://")
    try:
        assert _request_sessions.get() is None  # 未被登记
    finally:
        db.close()


def test_request_http_clients_closed():
    """请求级资源注册表：响应后统一 close，且 ContextVar 归零。"""
    from app.core import resources

    class FakeClient:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    resources.begin_request()
    c1, c2 = FakeClient(), FakeClient()
    resources.register(c1)
    resources.register(c2)
    resources.close_request()
    assert c1.closed and c2.closed
    assert resources._request_resources.get() is None
