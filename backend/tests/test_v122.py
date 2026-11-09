"""V1.2.2：轮询自动化三件套的回归测试。

1. 安装版（frozen）轮询默认开——.env 显式 POLL_ENABLED=0 仍可关；
2. 调度器常驻：轮询开关只摘掉 poll job，提醒/重试/博客导出不连坐；
3. 设置页改轮询键即时热重启调度器，无需重启程序。
"""
from __future__ import annotations

from app.core import config
from app.models import UserSetting


# ---------------- 安装版默认开轮询 ----------------

def test_frozen_default_poll_on(monkeypatch):
    monkeypatch.setattr(config, "FROZEN", True)
    s = config.Settings(_env_file=None)
    assert s.poll_enabled is False  # 字段缺省值本身仍是关
    config.apply_frozen_defaults(s)
    assert s.poll_enabled is True   # 安装版没显式配置 → 默认开


def test_dev_default_still_off(monkeypatch):
    monkeypatch.setattr(config, "FROZEN", False)
    s = config.Settings(_env_file=None)
    config.apply_frozen_defaults(s)
    assert s.poll_enabled is False  # 开发版行为不变


def test_frozen_respects_explicit_off(monkeypatch):
    monkeypatch.setattr(config, "FROZEN", True)
    s = config.Settings(_env_file=None, poll_enabled=False)
    config.apply_frozen_defaults(s)
    assert s.poll_enabled is False  # 用户显式关 = 尊重


# ---------------- 调度器常驻 + 轮询开关只管轮询 ----------------

def test_scheduler_poll_toggle_and_no_collateral(db, monkeypatch):
    import app.scheduler as sch

    monkeypatch.setattr(sch, "make_session", lambda: db)
    monkeypatch.setattr(sch, "poll_job", lambda **kw: None)  # 真函数会打学习通！
    try:
        db.merge(UserSetting(key="overrides", value='{"poll_enabled": false}'))
        db.commit()
        s1 = sch.start_scheduler()
        ids1 = {j.id for j in s1.get_jobs()}
        assert "poll" not in ids1                    # 轮询关：没有 poll job
        assert {"retry", "reminders", "blog-export"} <= ids1  # 其他 job 不连坐

        db.merge(UserSetting(key="overrides", value='{"poll_enabled": true}'))
        db.commit()
        s2 = sch.restart_scheduler()
        assert "poll" in {j.id for j in s2.get_jobs()}
        assert s2 is not s1                          # 确认是重建而非复用
    finally:
        sch.stop_scheduler()


# ---------------- 设置页热生效 ----------------

def test_write_settings_hot_restarts_scheduler(db, monkeypatch):
    import app.api.routes as routes
    import app.scheduler as sch

    monkeypatch.setattr(routes, "make_session", lambda: db)
    calls: list[int] = []
    monkeypatch.setattr(sch, "restart_scheduler", lambda: calls.append(1))

    routes.write_settings({"poll_enabled": False})
    assert calls, "改轮询键应热重启调度器"

    calls.clear()
    routes.write_settings({"todo_list_name": "学习"})
    assert not calls, "非调度键不应触发重启"
