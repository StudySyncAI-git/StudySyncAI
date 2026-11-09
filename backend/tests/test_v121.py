"""V1.2.1 修复的回归测试。

背景（两个线上 bug 的根因）：
1. 安装版 %APPDATA% 下没有 .env → MS_CLIENT_ID 空 → 微软刷新令牌报 AADSTS900144，
   用户只看到天书。修复：_refresh() 空 client_id 时说人话。
2. client_id 无法配置进安装版。修复：set_env_value() 白名单写入数据目录 .env，
   设置页 PUT /settings 特判 ms_client_id 走此路径，立即生效。
"""
from __future__ import annotations

import json

import pytest

from app.core import config
from app.core.config import Settings, set_env_value
from app.models import UserSetting
from app.sync.graph_client import AuthError, GraphClient


# ---------------- set_env_value：白名单 + .env 落盘 ----------------

def test_set_env_value_rejects_secret_keys(tmp_path, monkeypatch):
    """白名单之外一律拒绝——绝不给「往 .env 写秘密」留口子。"""
    monkeypatch.setattr(config, "BACKEND_DIR", tmp_path)
    with pytest.raises(ValueError, match="不允许"):
        set_env_value("AIHUBMIX_API_KEY", "sk-leak")


def test_set_env_value_appends_when_no_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKEND_DIR", tmp_path)
    set_env_value("MS_CLIENT_ID", "11111111-2222-3333-4444-555555555555")
    text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "MS_CLIENT_ID=11111111-2222-3333-4444-555555555555" in text


def test_set_env_value_replaces_and_preserves(tmp_path, monkeypatch):
    """已有键替换；注释与其他键原样保留。"""
    monkeypatch.setattr(config, "BACKEND_DIR", tmp_path)
    (tmp_path / ".env").write_text(
        "# 注释不能丢\nTODO_LIST_NAME=学习\nMS_CLIENT_ID=old-id\n", encoding="utf-8")
    set_env_value("MS_CLIENT_ID", "new-id")
    lines = (tmp_path / ".env").read_text(encoding="utf-8").splitlines()
    assert "# 注释不能丢" in lines
    assert "TODO_LIST_NAME=学习" in lines
    assert "MS_CLIENT_ID=new-id" in lines
    assert "MS_CLIENT_ID=old-id" not in lines
    assert lines.count("MS_CLIENT_ID=new-id") == 1  # 不重复追加


def test_set_env_value_clears_settings_cache(tmp_path, monkeypatch):
    """写完必须 cache_clear——否则界面要等重启才能看到新值（1.2.1 的卖点）。"""
    monkeypatch.setattr(config, "BACKEND_DIR", tmp_path)
    cleared = []
    real = config.get_settings

    def spy():
        return real()

    spy.cache_clear = lambda: cleared.append(1)
    monkeypatch.setattr(config, "get_settings", spy)
    set_env_value("MS_CLIENT_ID", "x")
    assert cleared, "set_env_value 未清设置缓存"


# ---------------- GraphClient._refresh：空 client_id 说人话 ----------------

def test_refresh_without_client_id_is_human_readable(monkeypatch):
    monkeypatch.setattr("app.core.security.get_secret", lambda k: "fake-refresh-token")
    gc = GraphClient(Settings(ms_client_id=""))
    with pytest.raises(AuthError, match="未配置 Microsoft 应用 ID"):
        gc._refresh()


# ---------------- PUT /settings：ms_client_id 走 .env 而非 overrides ----------------

def test_write_settings_routes_ms_client_id_to_env(db, tmp_path, monkeypatch):
    """ms_client_id 不进 user_settings.overrides（装版没有该前置），交给 set_env_value。"""
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    monkeypatch.setattr(config, "BACKEND_DIR", tmp_path)
    calls: list[tuple[str, str]] = []

    def fake_set(key: str, value: str) -> None:
        calls.append((key, value))

    monkeypatch.setattr(config, "set_env_value", fake_set)

    resp = routes.write_settings({"ms_client_id": "  abc-123  "})

    assert calls == [("MS_CLIENT_ID", "abc-123")]  # 去空格后转交
    row = db.get(UserSetting, "overrides")
    assert row is None or "ms_client_id" not in json.loads(row.value or "{}")
    assert resp["rejected_keys"] == []


def test_write_settings_rejects_unknown_keys(db, monkeypatch):
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    resp = routes.write_settings({"password": "x", "poll_enabled": True})
    assert resp["rejected_keys"] == ["password"]
    assert json.loads(db.get(UserSetting, "overrides").value)["poll_enabled"] is True


# ---------------- health：新字段 ms_client_id_configured ----------------

def test_health_reports_client_id_flag(monkeypatch):
    from app.api.routes import health

    monkeypatch.setattr("app.core.security.get_secret", lambda k: None)
    resp = health()
    assert "ms_client_id_configured" in resp
    assert isinstance(resp["ms_client_id_configured"], bool)
