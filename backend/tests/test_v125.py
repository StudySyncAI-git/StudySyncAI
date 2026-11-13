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
