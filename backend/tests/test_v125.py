"""V1.2.5：schtasks 弹窗修复的防回归测试。

bug：安装版（windowed 无控制台）里 subprocess 调 schtasks 不带
CREATE_NO_WINDOW，每次注册/注销提醒都闪黑框——同步巡检每分钟跑，
就是「同步时 task.exe 弹窗刷屏」。此测试锁住标志位不再丢。
"""
from __future__ import annotations

import subprocess

from app.sync import reminders


def test_schtasks_runs_with_no_window_flag(monkeypatch):
    """_schtasks 的每次调用都必须带 CREATE_NO_WINDOW。"""
    seen: list[dict] = []

    def fake_run(cmd, **kwargs):
        seen.append({"cmd": cmd, "kwargs": kwargs})
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(reminders.subprocess, "run", fake_run)
    assert reminders._schtasks("/Create", "/TN", "x") is True
    assert seen[0]["kwargs"].get("creationflags") == subprocess.CREATE_NO_WINDOW


def test_no_window_constant_windows():
    """Windows 上常量必须是真实标志值（0x08000000）。"""
    assert reminders.NO_WINDOW == 0x08000000


# ---------------- LAN 地址发现：虚拟网卡过滤与排序 ----------------

def test_lan_ips_filters_tun_and_ranks_real_first(monkeypatch):
    """开代理 TUN 时 UDP 法返回 198.18.x——必须被排除；真实网卡排最前。"""
    import socket as _s
    from app.core import lan

    class _FakeSock:
        def __init__(self, *a, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def settimeout(self, t): pass
        def connect(self, addr): pass
        def getsockname(self): return ("198.18.0.1", 0)

    monkeypatch.setattr(lan.socket, "socket", _FakeSock)  # UDP 法给 TUN 假地址
    monkeypatch.setattr(lan.socket, "getaddrinfo",
                        lambda *a, **kw: [(None, None, None, "", ("172.17.80.1", 0)),
                                          (None, None, None, "", ("10.153.154.185", 0)),
                                          (None, None, None, "", ("100.101.102.103", 0))])
    ips = lan.lan_ips()
    assert ips == ["10.153.154.185", "100.101.102.103", "172.17.80.1"]
    assert "198.18.0.1" not in ips  # TUN fake-IP 段绝不进二维码


def test_probe_reachability_prefers_ipv4_when_not_isolated(monkeypatch):
    """V1.4.8：IPv4 未隔离时优先 IPv4；被隔离且无 IPv6 时给警告。"""
    from app.core import lan

    monkeypatch.setattr(lan, "lan_ips", lambda: ["10.1.2.3"])
    monkeypatch.setattr(lan, "global_ipv6s", lambda: [])
    monkeypatch.setattr(lan, "_ipv4_isolated", lambda ip: False)
    r = lan.probe_reachability(8710)
    assert r == {"url": "http://10.1.2.3:8710", "kind": "ipv4",
                 "note": "IPv4 直连可用（同网段设备互通）"}

    monkeypatch.setattr(lan, "_ipv4_isolated", lambda ip: True)
    r = lan.probe_reachability(8710)
    assert r["kind"] == "ipv4-blocked" and "连不上" in r["note"]


def test_probe_reachability_switches_to_ipv6_when_v4_isolated(monkeypatch):
    """IPv4 被隔离 + 有 IPv6 → 自动切 IPv6 且说明写清楚。"""
    from app.core import lan

    monkeypatch.setattr(lan, "lan_ips", lambda: ["10.1.2.3"])
    monkeypatch.setattr(lan, "global_ipv6s", lambda: ["2001:250:21b:8000::abc"])
    monkeypatch.setattr(lan, "_ipv4_isolated", lambda ip: True)
    r = lan.probe_reachability(8710)
    assert r["kind"] == "ipv6"
    assert r["url"] == "http://[2001:250:21b:8000::abc]:8710"
    assert "IPv4 被 AP 隔离" in r["note"]


def test_ipv4_isolation_ping_has_no_window_flag(monkeypatch):
    """V1.4.9 防回归：AP 隔离探测的 ping 必须带 CREATE_NO_WINDOW，
    否则 windowed 安装版每 20s 并发闪 24 个 cmd 黑框。"""
    from app.core import lan

    calls = []

    class _Result:
        returncode = 1

    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        return _Result()

    import subprocess as real_subprocess
    monkeypatch.setattr(real_subprocess, "run", fake_run)
    # 只放一个目标，避免真扫 24 个
    monkeypatch.setattr(lan.ipaddress, "IPv4Network",
                        lambda *a, **kw: type("N", (), {
                            "hosts": lambda self: [__import__("ipaddress").IPv4Address("10.9.9.2")],
                            "network_address": __import__("ipaddress").IPv4Address("10.9.9.0"),
                        })())
    lan._ipv4_isolated("10.9.9.100")
    assert calls, "ping should be invoked"
    for cmd, kw in calls:
        assert cmd[0] == "ping"
        assert kw.get("creationflags") == getattr(real_subprocess, "CREATE_NO_WINDOW", 0)
