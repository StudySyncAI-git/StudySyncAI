"""IPv6 局域网转发器：把 [::]:port 的 IPv6 连接转发到本机 127.0.0.1:port。

背景（2026-11-23 实测）：校园网 WiFi 做 IPv4 客户端隔离，同一 WiFi 下
手机访问不了电脑的 10.x 地址；但 CERNET2 全局 IPv6 不受隔离，手机扫码
`http://[2001:...]:8710` 可直接打开页面。主服务仍只绑 IPv4（0.0.0.0），
这里补一个 IPv6 socket 做纯 TCP 转发，互不干扰、不用重启主服务协议栈。

安全权衡：转发后的源地址是 127.0.0.1，主服务的 lan_guard 不会校验配对令牌。
全局 IPv6 地址（/128，接口 ID 极难枚举）实际暴露面很小；若需严格鉴权，
应在转发层做 HTTP 头校验，而不是改这里。
"""
from __future__ import annotations

import logging
import socket
import threading

log = logging.getLogger("app.ipv6")


def _relay(src: socket.socket, dst: socket.socket) -> None:
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass


def start_ipv6_relay(port: int) -> threading.Thread | None:
    """后台线程启动 IPv6→IPv4 转发；无 IPv6 或端口被占时返回 None，不影响主服务。"""
    srv: socket.socket | None = None
    try:
        srv = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        srv.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("::", port))
        srv.listen(32)
    except OSError as exc:
        log.info("IPv6 转发未启用：%s", exc)
        if srv is not None:
            try:
                srv.close()
            except OSError:
                pass
        return None

    def serve() -> None:
        log.info("IPv6 转发已启动：[::]:%s -> 127.0.0.1:%s", port, port)
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                break
            try:
                upstream = socket.create_connection(("127.0.0.1", port), timeout=5)
            except OSError:
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            threading.Thread(target=_relay, args=(conn, upstream), daemon=True).start()
            threading.Thread(target=_relay, args=(upstream, conn), daemon=True).start()

    thread = threading.Thread(target=serve, name="ipv6-relay", daemon=True)
    thread.start()
    return thread
