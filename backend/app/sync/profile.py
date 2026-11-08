"""学习通身份资料（姓名/头像/平台名）→ UserSetting cx_profile。

存取两侧：授权成功后写入；仪表盘/状态接口读取。已登录老用户没有
profile 时由 lifespan 启动兜底补抓一次。
"""
from __future__ import annotations

import json
import logging

from app.db import make_session
from app.models import UserSetting, utcnow

log = logging.getLogger("cx.profile")

KEY = "cx_profile"


def cx_profile(db) -> dict:
    row = db.get(UserSetting, KEY)
    if row and row.value:
        try:
            p = json.loads(row.value)
            return p if isinstance(p, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def refresh_cx_profile() -> dict:
    """用当前已存会话抓个人空间页并写入 cx_profile；未登录/解析失败不动旧值。"""
    from app.providers.chaoxing.client import ChaoxingHTTP

    http = ChaoxingHTTP()
    if not http.has_session():
        return {}
    prof = http.fetch_profile()
    if not prof.get("name"):
        return {}
    prof["fetched_at"] = utcnow().isoformat()
    db = make_session()
    db.merge(UserSetting(key=KEY, value=json.dumps(prof, ensure_ascii=False)))
    db.commit()
    db.close()
    log.info("学习通资料已更新：%s（%s）", prof.get("name"), prof.get("platform"))
    return prof


def backfill_if_missing() -> None:
    """启动兜底：已有会话但从未存过 profile（老用户）时补抓一次。失败静默。"""
    try:
        db = make_session()
        missing = not cx_profile(db)
        db.close()
        if missing:
            refresh_cx_profile()
    except Exception as e:  # noqa: BLE001
        log.warning("profile 启动补抓失败（忽略）: %s", e)
