"""会话过期守卫回归测试（V1.5.6）。

缺陷背景：业务请求（作业列表 / 考试列表）会话过期后被 302 到 passport2
的 /login 或 /mlogin，旧 _guard 只看最终 r.url 含 passport2 就豁免，
导致登录页被当成正常 HTML 解析出 0 条任务——「已提交作业仍挂待办」根因。
"""
from __future__ import annotations

import httpx
import pytest

from app.providers.base import LoginExpiredError
from app.providers.chaoxing.client import ChaoxingHTTP

ALLTASK = "https://mooc1-api.chaoxing.com/mooc2/work/all-task"


def _client() -> ChaoxingHTTP:
    # min_interval=0 避免测试等待；不读真实 cookie
    return ChaoxingHTTP(min_interval=0)


def _response(final_url: str, requested_url: str, text: str = "<html>login</html>",
              status: int = 200) -> httpx.Response:
    # httpx.Response.url 取 request.url；用重定向历史承载「请求目标→最终URL」，
    # 模拟 follow_redirects 后被 302 到 passport 登录页的真实响应。
    redirect = httpx.Response(
        302,
        request=httpx.Request("GET", requested_url),
        headers={"location": final_url},
    )
    return httpx.Response(status, text=text,
                          request=httpx.Request("GET", final_url),
                          history=[redirect])


def test_business_request_redirected_to_mlogin_raises():
    """作业列表请求被重定向到 passport2/mlogin → 会话过期（不是 0 条任务）。"""
    c = _client()
    r = _response("https://passport2.chaoxing.com/mlogin?refer=all-task", ALLTASK)
    with pytest.raises(LoginExpiredError):
        c._guard(r, requested_url=ALLTASK)


def test_business_request_redirected_to_login_raises():
    """考试列表请求被重定向到 passport2/login → 会话过期。"""
    c = _client()
    url = "https://mooc1.chaoxing.com/exam-ans/exam/test/examcode/examlist"
    r = _response("https://passport2.chaoxing.com/login?refer=examlist", url)
    with pytest.raises(LoginExpiredError):
        c._guard(r, requested_url=url)


def test_login_flow_passport_request_is_exempt():
    """登录流程自身请求 passport 域 → 豁免，不误报会话过期。"""
    c = _client()
    login_url = "https://passport2.chaoxing.com/login"
    r = _response(login_url, login_url, text="<html>扫码登录</html>")
    # 不应抛 LoginExpiredError
    assert c._guard(r, requested_url=login_url) is r
    c._client.close()


def test_normal_business_response_passes():
    """正常业务响应（最终 URL 未跳登录）→ 放行。"""
    c = _client()
    r = _response(ALLTASK, ALLTASK, text="<html>作业列表</html>")
    assert c._guard(r, requested_url=ALLTASK) is r
    c._client.close()
