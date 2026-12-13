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

import ipaddress
import logging
import re
import secrets
import socket
import threading
import time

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


def _all_if_addrs() -> tuple[list[str], list[str]]:
    """枚举所有网卡的真实地址 (IPv4, IPv6-global)。

    2026-11-24 实测双网卡坑：电脑同时连网线(以太网)和 WiFi(WLAN)时，
    UDP 探测 + getaddrinfo(hostname) 都只返回网线那一个地址——
    手机连 WiFi 却拿到网线的 IP，不同段根本访问不了。
    psutil.net_if_addrs() 能列出所有网卡，从根上解决「只猜一个」的问题。
    psutil 是 pymupdf 的依赖、已在 .venv，spec hiddenimports 里显式带上。
    """
    v4: list[str] = []
    v6: list[str] = []
    try:
        import psutil
        for _name, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                ip = (a.address or "").split("%")[0]
                if a.family == getattr(__import__("socket"), "AF_INET", 2):
                    v4.append(ip)
                elif (a.family == getattr(__import__("socket"), "AF_INET6", 23)
                      and _is_global_v6(ip)):
                    v6.append(ip)
    except Exception as exc:  # noqa: BLE001
        log.debug("psutil 枚举网卡失败，退回旧方法: %s", exc)
    return v4, v6


def lan_ips() -> list[str]:
    """本机可用的局域网 IPv4，按「真实网卡优先」排序。

    坑（2026-11-13 实测）：UDP 连接法在开了代理 TUN 模式（Clash/mihomo）时
    返回 198.18.x.x 的虚拟网关——扫进二维码手机必连不上。所以：
    - 排除 127.* / 169.254.* / 198.18.*（链路本地、TUN fake-IP 段）
    - 10.* 与 192.168.* 排最前（校园/家庭真实网卡）
    - 100.64~127.*（Tailscale CGNAT 段）次之——地址稳定，值得展示
    - 172.16~31.* 沉底（宿舍环境多半是 WSL/Hyper-V 虚拟网卡）

    坑2（2026-11-24）：双网卡（网线+WiFi）时 UDP 法只返回网线地址，
    WiFi 地址丢失 → 手机连 WiFi 连不上。改用 psutil 枚举全部网卡，
    UDP 探测的地址仅作为排序加分（最可能是「主」网卡）。
    """
    ips: list[str] = []
    if4, _ = _all_if_addrs()
    ips.extend(if4)
    if not ips:  # psutil 不可用时的兜底：UDP 探测 + hostname 解析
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
        if o[0] == "100" and len(o) > 1 and o[1].isdigit() and 64 <= int(o[1]) <= 127:
            return 0  # Tailscale CGNAT：跨网/跨校园网唯一稳定通道，排最前
        if ip.startswith("10."):
            return 1
        if ip.startswith("192.168."):
            return 2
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
    排序：UDP 探测到的出网源地址最前（默认路由那块网卡），其余网卡的地址
    也全部保留——2026-11-24 双网卡实测：只返回网线地址会让连 WiFi 的手机
    连不上。psutil 枚举全部网卡，UDP 地址仅作排序提示。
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
    # psutil 枚举所有网卡（含 WiFi），UDP 地址保持最前、其余追加
    _, if6 = _all_if_addrs()
    for ip in if6:
        if ip not in ordered:
            ordered.append(ip)
    if not ordered:  # psutil 不可用时的兜底：hostname 解析
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET6):
                ip = info[4][0].split("%")[0]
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
    """Tailscale 排最前（跨网唯一稳定），其次 IPv6，再普通 IPv4。

    Tailscale CGNAT 地址（100.64~127）不受校园网隔离/跨 SSID/双网卡影响，
    两端登录同一账号即可直连——是最可靠的通道，优先出码。
    """
    v6 = [f"http://[{ip}]:{port}" for ip in global_ipv6s()]
    v4 = [f"http://{ip}:{port}" for ip in lan_ips()]
    ts = [u for u in v4 if re.match(r"http://100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.", u)]
    rest = [u for u in v4 if u not in ts]
    return ts + v6 + rest


# ---- 换网可达性探测（V1.4.8）：先测 IPv4 是否被 AP 隔离，再决定二维码用哪个 ----
_probe_lock = threading.Lock()
_probe_cache: dict = {"key": "", "at": 0.0, "result": None}
_PROBE_TTL = 20.0  # 20 秒内复用结果（扫网段有开销，不每次请求都扫）


def _ipv4_isolated(v4_ip: str) -> bool:
    """判断本机 IPv4 是否被 AP 客户端隔离：扫同 /24 段有没有别的设备回 ping。

    判据（2026-11-23 实测）：校园网隔离时扫 120 个地址零响应、ARP 表只有网关；
    正常家/宿舍路由器能扫到邻居。为控制开销只扫网关 + 本机段 24 个采样点，
    并发 ping 300ms 超时；有任一 peer 回应即判为「未隔离」。
    """
    if not v4_ip or v4_ip.startswith("169.254"):
        return False
    try:
        net = ipaddress.IPv4Network(f"{v4_ip}/24", strict=False)
    except ValueError:
        return False
    # 采样：整个 /24 里均匀取 24 个 + 网关段常见地址
    hosts = list(net.hosts())
    if not hosts:
        return False
    step = max(1, len(hosts) // 24)
    targets = [str(h) for h in hosts[::step] if str(h) != v4_ip][:24]
    # 网关单独加（它一定回，排除掉避免误判为「有 peer」）
    try:
        gw = str(net.network_address + 1)
    except Exception:  # noqa: BLE001
        gw = ""

    found_peer = threading.Event()

    def ping_one(ip: str) -> None:
        if found_peer.is_set() or ip == v4_ip or ip == gw:
            return
        try:
            # Windows ping：-n 1 一次，-w 300 超时 300ms
            # MUST 带 CREATE_NO_WINDOW：安装版是无控制台的 windowed 程序，
            # 不加的话每次 ping 闪一个 cmd 黑框——24 个并发 × 每 20s 一轮
            # = 用户看到的「每隔一会弹一堆 cmd」（V1.4.8 实测回归）。
            import subprocess
            no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            r = subprocess.run(
                ["ping", "-n", "1", "-w", "300", ip],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2,
                creationflags=no_window,
            )
            if r.returncode == 0:
                found_peer.set()
        except Exception:  # noqa: BLE001
            pass

    threads = [threading.Thread(target=ping_one, args=(ip,), daemon=True) for ip in targets]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=2.5)
    return not found_peer.is_set()


def probe_reachability(port: int, v4_ip: str = "", v6_ok: bool = False) -> dict:
    """返回 {url, kind, note}：优先 IPv4（若未隔离），否则 IPv6（若有），都没有就 IPv4 兜底。

    换 WiFi 时地址变化 → 缓存 key 变 → 重新探测；探测结果同时生成说明文案，
    前端直接展示，不再写死「校园网走 IPv6」。
    """
    v6 = global_ipv6s()
    v4 = [ip for ip in lan_ips() if not ip.startswith(("172.", "169.254."))]  # 排除虚拟网卡
    has_v6 = bool(v6)
    has_v4 = bool(v4)
    isolated = _ipv4_isolated(v4[0]) if has_v4 else True

    if has_v4 and not isolated:
        url = f"http://{v4[0]}:{port}"
        return {"url": url, "kind": "ipv4", "note": "IPv4 直连可用（同网段设备互通）"}
    if has_v6:
        url = f"http://[{v6[0]}]:{port}"
        note = "IPv4 被 AP 隔离，已自动切到 IPv6 直连"
        if isolated and has_v4:
            note += "（校园网常见情况）"
        return {"url": url, "kind": "ipv6", "note": note}
    if has_v4:
        # IPv4 隔离 + 无 IPv6：两条路都不通，仍给 IPv4 但明确警告
        return {"url": f"http://{v4[0]}:{port}", "kind": "ipv4-blocked",
                "note": "⚠ 当前网络 IPv4 被隔离且无 IPv6，手机大概率连不上——换网络或开热点"}
    return {"url": "", "kind": "none", "note": "⚠ 没找到可用地址，检查 WiFi 连接"}


def reachability(port: int) -> dict:
    """带缓存的可达性探测，供 /api/system/lan-info 调用。"""
    v4 = [ip for ip in lan_ips() if not ip.startswith(("172.", "169.254."))]
    v6 = global_ipv6s()
    key = f"{port}|{','.join(v4)}|{','.join(v6)}"
    now = time.monotonic()
    with _probe_lock:
        if _probe_cache["key"] == key and (now - _probe_cache["at"]) < _PROBE_TTL:
            return _probe_cache["result"]
    result = probe_reachability(port)
    with _probe_lock:
        _probe_cache["key"] = key
        _probe_cache["at"] = now
        _probe_cache["result"] = result
    return result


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
