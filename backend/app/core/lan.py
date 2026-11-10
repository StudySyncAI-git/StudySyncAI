"""手机互联（V1.2.4）：局域网配对令牌 + 本机地址发现 + API 守卫。

架构：PC 是「账户中枢」——手机配对后直接访问 PC 上的同一个服务，
数据天然同库同账户（手机计的专注、勾的任务都实时落同一台 PC）。

安全模型（默认拒绝）：
- 服务默认只绑 127.0.0.1；设置页开 lan_enabled 后重启才绑 0.0.0.0。
- 静态界面（PWA 壳）对局域网开放——它只是 UI，不含任何数据；
  /api/* 对非本机来源一律要求 Authorization: Bearer <配对令牌>。
- 令牌存 UserSetting "lan:token"（secrets.token_urlsafe(16)，22 字符），
  首次开启局域网访问时生成；泄露风险 = 局域网内他人可读任务，可随时换。
- 配对走 URL 锚点 http://<ip>:8710/#pair=<token>——# 后面的内容不会发到
  服务端（不进 uvicorn 访问日志），前端拿到后存 localStorage 并剥掉 URL。
"""
from __future__ import annotations

import logging
import secrets
import socket

log = logging.getLogger("app.lan")

TOKEN_KEY = "lan:token"
# starlette TestClient 的虚拟来源地址（单测里所有请求都来自它）
_LOOPBACK = {"127.0.0.1", "::1", "testclient", ""}


def get_token(db) -> str:
    from app.models import UserSetting
    row = db.get(UserSetting, TOKEN_KEY)
    return (row.value or "").strip() if row else ""


def ensure_token(db) -> str:
    """取令牌；没有则生成一枚（只在开启局域网访问时调用）。"""
    tok = get_token(db)
    if tok:
        return tok
    from app.models import UserSetting
    tok = secrets.token_urlsafe(16)
    db.merge(UserSetting(key=TOKEN_KEY, value=tok))
    db.commit()
    log.info("已生成局域网配对令牌")
    return tok


def lan_ips() -> list[str]:
    """本机局域网 IPv4（UDP 连接法拿默认路由网卡地址 + 主机名解析兜底）。"""
    ips: list[str] = []
    try:  # 不真发包，UDP connect 只是在本地选路由
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0)
            s.connect(("8.8.8.8", 80))
            ips.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    out: list[str] = []
    for ip in ips:
        if ip not in out and not ip.startswith("169.254."):  # 去重 + 排链路本地地址
            out.append(ip)
    return out


def pair_base_urls(port: int) -> list[str]:
    return [f"http://{ip}:{port}" for ip in lan_ips()]


def bind_host(db) -> str:
    """按生效配置决定监听地址（重启服务进程时求值一次，不热切）。"""
    from app.core.settings_service import effective_settings
    s = effective_settings(db)
    return "0.0.0.0" if s.lan_enabled else "127.0.0.1"


def install_lan_guard(app) -> None:
    """FastAPI 中间件：非本机来源访问 /api/* 必须带有效配对令牌。"""
    from fastapi.responses import JSONResponse

    @app.middleware("http")
    async def lan_guard(request, call_next):
        client_host = (request.client.host if request.client else "") or ""
        if request.url.path.startswith("/api") and client_host not in _LOOPBACK:
            auth = request.headers.get("authorization", "")
            from app.db import make_session
            db = make_session()
            try:
                ok = bool(get_token(db)) and auth == f"Bearer {get_token(db)}"
            finally:
                db.close()
            if not ok:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "未配对——请用设置页「手机互联」里的配对链接打开"},
                )
        return await call_next(request)
