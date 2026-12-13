"""V1.5.8 回归测试：日志句柄泄漏 + 后台采集失败可见性。

1. setup_logging 重复调用必须 close 旧 handler（否则两个句柄占着 app.log，
   滚动时 PermissionError，日志行被冲掉——实测 1.1 万条 Logging error）。
2. progress.fail 记录 kind，且 last_error 保留到下一轮 start()；
   finish/clear_error 清掉。
"""
from __future__ import annotations

import logging

from app.sync import progress as prog


def test_setup_logging_closes_previous_handlers(tmp_path, monkeypatch):
    from app.core import logging as app_logging

    # 伪造「安装版」路径，落到临时目录，避免动真实 data/app.log
    monkeypatch.setattr(app_logging.sys, "stdout", None)
    monkeypatch.setattr("app.core.config.FROZEN", True, raising=False)
    monkeypatch.setattr("app.core.config.BACKEND_DIR", tmp_path, raising=False)

    root = logging.getLogger()
    before = list(root.handlers)
    try:
        app_logging.setup_logging("WARNING")
        first = root.handlers[0]
        app_logging.setup_logging("INFO")
        second = root.handlers[0]

        assert first is not second
        assert len(root.handlers) == 1
        # 关键：旧 handler 的流必须已关闭（重复调用不再泄漏句柄）
        assert first.stream is None or getattr(first.stream, "closed", True)
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass
        for h in before:
            root.addHandler(h)


def test_fail_records_kind_and_persists():
    prog.start("测试")
    prog.fail("学习通会话过期，请重新扫码", kind="login_expired")
    snap = prog.snapshot()
    assert snap["stage"] == "失败"
    assert snap["last_error"]["kind"] == "login_expired"
    assert "会话过期" in snap["last_error"]["message"]
    assert snap["last_error"]["at"] > 0


def test_fail_without_kind_is_unclassified():
    prog.start("测试")
    prog.fail("采集异常，详见日志")
    assert prog.snapshot()["last_error"]["kind"] == ""


def test_finish_clears_last_error():
    prog.start("测试")
    prog.fail("会话过期", kind="login_expired")
    prog.finish({"ok": True})
    assert prog.snapshot()["last_error"] is None


def test_start_clears_previous_error():
    prog.start("测试")
    prog.fail("会话过期", kind="login_expired")
    prog.start("新一轮")
    assert prog.snapshot()["last_error"] is None


def test_clear_error_keeps_other_state():
    prog.start("测试")
    prog.fail("会话过期", kind="login_expired")
    prog.clear_error()
    snap = prog.snapshot()
    assert snap["last_error"] is None
    assert snap["stage"] == "失败"  # 只清错误，不改阶段
