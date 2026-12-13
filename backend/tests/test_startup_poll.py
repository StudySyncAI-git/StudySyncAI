"""启动时自动采集一轮（V1.5.7 开关 poll_on_startup）回归测试。

要点：
  - 开关关闭 → 不派发
  - 开关开启 + 自动轮询关闭 → 派发一个后台 poll_job 线程
  - 开关开启 + 自动轮询也开 → 不重复派发（调度器启动轮负责）
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.scheduler import startup_poll_once


@pytest.fixture
def patch_scheduler_env(monkeypatch):
    """替换 effective_settings / make_session / threading.Thread，隔离外部依赖。"""
    calls: dict[str, int] = {"threads": 0}

    class FakeThread:
        def __init__(self, target=None, name="", daemon=False):
            calls["threads"] += 1
            calls["target"] = target
            calls["name"] = name

        def start(self):
            calls["started"] = calls.get("started", 0) + 1

    def fake_effective(db, base=None):
        return SimpleNamespace(**_CURRENT["settings"])

    monkeypatch.setattr("app.core.settings_service.effective_settings", fake_effective)
    monkeypatch.setattr("app.scheduler.make_session", lambda: object())
    import threading as real_threading
    monkeypatch.setattr(real_threading, "Thread", FakeThread)
    return calls, _CURRENT


_CURRENT: dict = {"settings": {}}


def test_disabled_no_dispatch(patch_scheduler_env):
    calls, cur = patch_scheduler_env
    cur["settings"] = {"poll_on_startup": False, "poll_enabled": False}
    assert startup_poll_once() is False
    assert calls["threads"] == 0


def test_enabled_with_periodic_off_dispatches(patch_scheduler_env):
    calls, cur = patch_scheduler_env
    cur["settings"] = {"poll_on_startup": True, "poll_enabled": False}
    assert startup_poll_once() is True
    assert calls["threads"] == 1
    assert calls["started"] == 1
    assert calls["name"] == "startup-poll"


def test_enabled_with_periodic_on_skips_duplicate(patch_scheduler_env):
    calls, cur = patch_scheduler_env
    cur["settings"] = {"poll_on_startup": True, "poll_enabled": True}
    assert startup_poll_once() is False
    assert calls["threads"] == 0


def test_setting_defaults_off_and_in_whitelist():
    from app.core.settings_service import SETTINGS_WHITELIST

    assert Settings().poll_on_startup is False
    assert "poll_on_startup" in SETTINGS_WHITELIST
