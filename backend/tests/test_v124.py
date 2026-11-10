"""V1.2.4 手机互联：配对令牌 + API 守卫 + 局域网开关 + 绑定地址。"""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import lan
from app.models import UserSetting


# ---------------- 配对令牌 ----------------

def test_ensure_token_generates_once(db):
    t1 = lan.ensure_token(db)
    assert t1 and len(t1) >= 20
    assert lan.get_token(db) == t1
    assert lan.ensure_token(db) == t1  # 已有则不换（换了所有手机都掉线）


def test_get_token_empty_when_absent(db):
    assert lan.get_token(db) == ""


# ---------------- API 守卫（非本机来源必须带令牌） ----------------

def _guarded_app():
    app = FastAPI()

    @app.get("/api/x")
    def x(): return {"ok": True}

    @app.get("/")  # 静态壳：不需要令牌
    def root(): return {"shell": True}

    lan.install_lan_guard(app)
    return app


def test_lan_guard_blocks_foreign_client(db, monkeypatch):
    """把豁免名单清空 = 所有来源都当「外来者」：无令牌/错令牌 401，对令牌放行。"""
    monkeypatch.setattr(lan, "_LOOPBACK", set())
    monkeypatch.setattr("app.db.make_session", lambda: db)
    tok = lan.ensure_token(db)
    c = TestClient(_guarded_app())

    assert c.get("/api/x").status_code == 401                     # 不带令牌
    assert c.get("/api/x", headers={"Authorization": "Bearer wrong-token"}).status_code == 401
    assert c.get("/").status_code == 200                          # 静态壳照常
    r = c.get("/api/x", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200 and r.json() == {"ok": True}      # 配对成功


def test_lan_guard_fail_closed_without_token(db, monkeypatch):
    """库里还没令牌（从未开启过）：外来请求一律拒——不能出现「空令牌=全放行」。"""
    monkeypatch.setattr(lan, "_LOOPBACK", set())
    monkeypatch.setattr("app.db.make_session", lambda: db)
    c = TestClient(_guarded_app())
    assert c.get("/api/x").status_code == 401
    assert c.get("/api/x", headers={"Authorization": "Bearer "}).status_code == 401


def test_lan_guard_exempts_loopback(db):
    """默认豁免名单下 TestClient（testclient）直通——本机使用零打扰。"""
    # 不 monkeypatch make_session：本机来源根本不该碰数据库
    c = TestClient(_guarded_app())
    assert c.get("/api/x").status_code == 200


# ---------------- 局域网开关与绑定地址 ----------------

def test_bind_host_follows_effective_setting(db):
    assert lan.bind_host(db) == "127.0.0.1"  # 默认只听本机
    db.merge(UserSetting(key="overrides",
                         value=json.dumps({"lan_enabled": True})))
    db.commit()
    assert lan.bind_host(db) == "0.0.0.0"


def test_write_settings_enables_lan_and_mints_token(db, monkeypatch):
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    r = routes.write_settings({"lan_enabled": True})
    assert r["settings"]["lan_enabled"] is True
    assert "局域网" in r["note"]
    assert lan.get_token(db), "开启局域网时应顺带生成配对令牌"


def test_lan_info_endpoint(db, monkeypatch):
    import app.api.routes as routes

    monkeypatch.setattr(routes, "make_session", lambda: db)
    db.merge(UserSetting(key="overrides", value=json.dumps({"lan_enabled": True})))
    db.commit()
    info = routes.lan_info()
    assert info["enabled"] is True
    assert info["token"]
    assert isinstance(info["urls"], list) and info["urls"]
    assert all(u.startswith("http://") and f":{info['port']}" in u for u in info["urls"])
