"""学习通 HTTP 客户端：限速、反爬即停、登录态检测、Cookie 持久化（keyring）。

风控姿态（风险登记册 R2 缓解措施的全部实装点）：
  - 每请求最小间隔（默认 2s，可配置）
  - 固定与真实浏览器一致的 UA
  - 响应含反爬验证页特征 → 立即抛 AntiSpiderError（红线：不绕过）
  - 响应跳登录页 → LoginExpiredError（红线：不自动重登）
"""
from __future__ import annotations

import json
import logging
import re
import time

import httpx

from app.core import security
from app.providers.base import AntiSpiderError, LoginExpiredError

log = logging.getLogger("cx.client")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

LOGIN_MARKERS = ("passport2.chaoxing.com/login", "用户登录")
ANTISPIDER_MARKERS = ("antispiderShowVerify", "processVerify.ac")

PASSPORT = "https://passport2.chaoxing.com"
BASE = "https://i.chaoxing.com/base"
SPACE = "https://i.chaoxing.com/space/index"


def parse_profile(html: str) -> dict:
    """个人空间页 → {name, uid, avatar, platform}。

    实测字段位置（2026-11 探测）：
    - 姓名：<p class="personalName" title="丁润祺">（title 与正文同值，取 title 更稳）
    - 头像：photo.chaoxing.com/p/{uid}_80
    - 平台名：<title>Account---勤信网络教学平台</title> 的 --- 之后
    高校账号网页端无行政班字段，不硬造。
    """
    name = uid = platform = ""
    m = re.search(r'class="personalName"[^>]*title="([^"]{1,32})"', html)
    if m:
        name = m.group(1).strip()
    um = re.search(r"photo\.chaoxing\.com/p/(\d+)", html)
    if um:
        uid = um.group(1)
    tm = re.search(r"<title>([^<]{2,64})</title>", html)
    if tm:
        title = re.sub(r"\s+", " ", tm.group(1)).strip()
        # space 页 title 即平台名（如"勤信网络教学平台"）；settings 页是
        # "Account---勤信网络教学平台" —— 取最后一段
        platform = title.split("---")[-1].strip()
    if not name and not uid:
        return {}
    return {"name": name, "uid": uid,
            "avatar": f"https://photo.chaoxing.com/p/{uid}_80" if uid else "",
            "platform": platform}


class ChaoxingHTTP:
    def __init__(self, min_interval: float = 2.0, timeout: float = 20.0) -> None:
        self.min_interval = min_interval
        self.timeout = timeout
        self._client = httpx.Client(
            headers={"User-Agent": UA, "Referer": f"{PASSPORT}/login"},
            timeout=timeout, follow_redirects=True)
        self._last_request = 0.0
        self.request_count = 0
        self.last_base_html: str = ""   # 探活页复用：避免取 fid 再请求一次
        self._closed = False
        self._load_cookies()
        try:
            from app.core.resources import register
            register(self)
        except ImportError:  # 精简环境未带 resources 模块
            pass

    def close(self) -> None:
        """释放底层连接池。幂等——请求级中间件与 GC 兜底可能都调用。"""
        if not self._closed:
            self._closed = True
            self._client.close()

    def __del__(self) -> None:
        # CPython 引用计数即时回收：函数内局部变量在函数返回时即触发，
        # 覆盖 routes.py 里大量临时 ChaoxingHTTP() 实例（无显式 close）。
        # httpx 0.28 的 Client 自身没有 __del__，由这里兜底。
        try:
            self.close()
        except Exception:  # noqa: BLE001  解释器关闭阶段属性可能已清空
            pass

    # ---------------- Cookie 持久化 ----------------

    def _load_cookies(self) -> None:
        raw = security.get_secret(security.K_CX_COOKIES)
        if raw:
            try:
                for k, v in json.loads(raw).items():
                    self._client.cookies.set(k, v, domain=".chaoxing.com")
            except (json.JSONDecodeError, TypeError):
                pass

    def save_cookies(self) -> int:
        jar = {c.name: c.value for c in self._client.cookies.jar}
        security.set_secret(security.K_CX_COOKIES, json.dumps(jar))
        return len(jar)

    def clear_cookies(self) -> None:
        security.delete_secret(security.K_CX_COOKIES)
        self._client.cookies.clear()

    def has_session(self) -> bool:
        return any(c.name in ("UID", "vc3", "_uid") for c in self._client.cookies.jar)

    # ---------------- 请求出口（统一风控检查） ----------------

    def _throttle(self) -> None:
        wait = self.min_interval - (time.time() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.time()
        self.request_count += 1

    def _guard(self, r: httpx.Response, requested_url: str = "") -> httpx.Response:
        head = r.text[:4000] if "html" in r.headers.get("content-type", "").lower() \
            or not r.headers.get("content-type") else ""
        for m in ANTISPIDER_MARKERS:
            if m in str(r.url) or (head and m in head):
                raise AntiSpiderError(f"触发反爬验证页：{r.url}（按红线停止采集）")
        # 登录流程自身（passport 域）豁免会话检查——登录页 URL 天然含登录标记。
        # 关键：以「请求目标」判定而非「最终 URL」（V1.5.6 修复）。业务请求
        # （mooc1-api / exam-ans 等）会话过期会被 302 到 passport2 的 /login 或
        # /mlogin；旧实现只看 r.url 含 passport2 就豁免，导致这些请求被当成
        # 正常响应，作业列表解析出 0 条、提交状态永远 detected=false——
        # 「已提交的作业仍挂在待办」的根因。登录流程请求本身目标是 passport2，
        # 不受影响。
        target = requested_url or str(r.url)
        if "passport2.chaoxing.com" in target:
            return r
        if r.status_code in (301, 302):
            return r
        for m in LOGIN_MARKERS:
            if m in str(r.url):
                raise LoginExpiredError("学习通会话已过期，请重新扫码登录")
            if head and "passport2.chaoxing.com" in head and m in head:
                raise LoginExpiredError("学习通会话已过期，请重新扫码登录")
        # 兜底：业务请求被重定向到 passport2 登录/移动登录页，但 URL 未命中
        # LOGIN_MARKERS（如 /mlogin）。按会话过期处理，禁止把登录页当数据解析。
        if "passport2.chaoxing.com" in str(r.url):
            raise LoginExpiredError("学习通会话已过期，请重新扫码登录")
        return r

    def get(self, url: str, **kw) -> httpx.Response:
        self._throttle()
        return self._guard(self._client.get(url, **kw), requested_url=url)

    def post(self, url: str, **kw) -> httpx.Response:
        self._throttle()
        return self._guard(self._client.post(url, **kw), requested_url=url)

    # ---------------- 会话探活 ----------------

    def fetch_profile(self) -> dict:
        """拉取个人空间页解析身份资料；任何失败返回空 dict，不阻塞调用方。"""
        try:
            return parse_profile(self.get(SPACE).text)
        except Exception as e:  # noqa: BLE001 — 资料抓取绝不拖死授权主流程
            log.warning("fetch_profile 失败（忽略）: %s", e)
            return {}

    def is_healthy(self) -> bool:
        """轻量探活：个人空间 base 页可访问且未跳登录。"""
        r = self.get(BASE)
        self.last_base_html = r.text   # course fid 直接从这里解析，省一次限速请求
        return not any(m in str(r.url) or m in r.text[:4000] for m in LOGIN_MARKERS)
