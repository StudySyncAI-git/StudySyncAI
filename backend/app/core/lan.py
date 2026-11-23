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
    """本机可用的局域网 IPv4，按「真实网卡优先」排序。

    坑（2026-11-13 实测）：UDP 连接法在开了代理 TUN 模式（Clash/mihomo）时
    返回 198.18.x.x 的虚拟网关——扫进二维码手机必连不上。所以：
    - 排除 127.* / 169.254.* / 198.18.*（链路本地、TUN fake-IP 段）
    - 10.* 与 192.168.* 排最前（校园/家庭真实网卡）
    - 100.64~127.*（Tailscale CGNAT 段）次之——地址稳定，值得展示
    - 172.16~31.* 沉底（宿舍环境多半是 WSL/Hyper-V 虚拟网卡）
    """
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
            ips.append(info[4][0])
    except OSError:
        pass

    def rank(ip: str) -> int:
        o = ip.split(".")
        if ip.startswith("10."):
            return 0
        if ip.startswith("192.168."):
            return 1
        if o[0] == "100" and 64 <= int(o[1]) <= 127:
            return 2  # Tailscale CGNAT 100.64/10
        if ip.startswith("172."):
            return 3
        return 4

    def usable(ip: str) -> bool:
        return not ip.startswith(("127.", "169.254.", "198.18."))

    return sorted({ip for ip in ips if usable(ip)}, key=rank)


def global_ipv6s() -> list[str]:
    """本机全局单播 IPv6（CERNET2 等）。校园 WiFi 常只隔离 IPv4，IPv6 反而能直连。

    排除 link-local(fe80::)、ULA(fc00::/7)、回环、组播；/128 的 CERNET2 地址
    由 DHCPv6-PD 下发，重连 WiFi 可能变，所以每次请求动态取，不缓存。
    排序：UDP 探测到的出网源地址最前（2026-11-23 换 BISTU-802.1X 后
    getaddrinfo 解析滞后，打包进程里只拿到旧地址，UDP 法才是准的）。
    """
    ordered: list[str] = []  # UDP 探测到的优先（实际出网源地址，最可靠）
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as s:
            s.settimeout(0)
            s.connect(("2001:4860:4860::8888", 80))
            ip = s.getsockname()[0].split("%")[0]
            if _is_global_v6(ip):
                ordered.append(ip)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET6):
            ip = info[4][0].split("%")[0]  # 去掉作用域 ID（fe80::1%12）
            if _is_global_v6(ip) and ip not in ordered:
                ordered.append(ip)
    except OSError:
        pass
    return ordered


def _is_global_v6(ip: str) -> bool:
    if ip in ("::1", "") or ip.startswith(("fe80:", "fc", "fd", "ff")):
        return False
    return ip.split(":")[0].lower().startswith("2")  # 2000::/3 全局单播


def pair_base_urls(port: int) -> list[str]:
    """IPv6 排最前（校园网 IPv4 隔离时只有它能通），IPv4 作为回退。"""
    v6 = [f"http://[{ip}]:{port}" for ip in global_ipv6s()]
    v4 = [f"http://{ip}:{port}" for ip in lan_ips()]
    return v6 + v4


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
