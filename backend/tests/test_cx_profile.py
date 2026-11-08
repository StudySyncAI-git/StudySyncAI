"""学习通身份资料（FR-10）：个人空间页解析 + UserSetting 存取。"""
from __future__ import annotations

import json

from app.models import UserSetting
from app.providers.chaoxing.client import parse_profile
from app.sync.profile import cx_profile

# 摘自 2026-11 真实页面结构（字段位置以实测为准）
# space/index 的 title 是纯平台名；settings/info 才是 "Account---平台名"
HTML = """
<html><head><title>\t\t勤信网络教学平台\n\n</title></head><body>
<img src="https://photo.chaoxing.com/p/463210369_80?temp=1794125785281" width="80"/>
<div id="space_nickname">
  <p class="personalName" title="丁润琦" style="text-align:center">丁润琦</p>
</div>
</body></html>
"""


def test_parse_full():
    p = parse_profile(HTML)
    assert p["name"] == "丁润琦"
    assert p["uid"] == "463210369"
    assert p["avatar"] == "https://photo.chaoxing.com/p/463210369_80"
    assert p["platform"] == "勤信网络教学平台"


def test_parse_title_with_prefix():
    p = parse_profile(
        '<title>Account---勤信网络教学平台</title>'
        '<p class="personalName" title="丁润琦">丁润琦</p>')
    assert p["platform"] == "勤信网络教学平台"


def test_parse_empty_page():
    assert parse_profile("<html><body>请登录</body></html>") == {}


def test_parse_name_only():
    p = parse_profile('<p class="personalName" title="张三">张三</p>')
    assert p == {"name": "张三", "uid": "", "avatar": "", "platform": ""}


def test_store_roundtrip_and_bad_json(db):
    db.merge(UserSetting(key="cx_profile", value=json.dumps({"name": "丁润祺"})))
    db.commit()
    assert cx_profile(db)["name"] == "丁润祺"
    db.merge(UserSetting(key="cx_profile", value="{oops"))
    db.commit()
    assert cx_profile(db) == {}
