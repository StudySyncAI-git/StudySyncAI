"""生效配置：.env 基线 + user_settings 覆盖 合并层。

设置页写入的覆盖值（PUT /settings）存在 user_settings.overrides，
但 get_settings() 只读 .env——轮询/调度器等运行时必须经 effective_settings()
拿到合并后的配置，否则界面改了 AI 开关/模型实际不生效。
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings

# 允许被设置页覆盖的配置键（单一事实来源；routes/settings_service 共用）
SETTINGS_WHITELIST = {
    "poll_enabled", "poll_on_startup", "poll_interval_minutes", "poll_interval_night_minutes",
    "quiet_start", "quiet_end", "withdrawn_strategy", "respect_remote_deletes",
    "reconcile_enabled", "ai_enabled", "llm_model", "confidence_threshold",
    "todo_list_name",     "notice_pages", "http_min_interval", "ai_practice_urls", "log_level",
    "reminder_enabled", "reminder_sound", "aihubmix_base_url", "lan_enabled",
}


def read_overrides(db: Session) -> dict[str, Any]:
    from app.models import UserSetting
    row = db.get(UserSetting, "overrides")
    if row is None or not row.value:
        return {}
    try:
        ov = json.loads(row.value)
        return {k: v for k, v in ov.items() if k in SETTINGS_WHITELIST}
    except (ValueError, TypeError):
        return {}


def effective_settings(db: Session, base: Settings | None = None) -> Settings:
    """返回 .env 配置叠加数据库覆盖后的生效配置（新对象，不污染缓存）。"""
    from app.core.config import get_settings
    s = base or get_settings()
    ov = read_overrides(db)
    if not ov:
        return s
    data = s.model_dump()
    for k, v in ov.items():
        if k in data:
            data[k] = v
    return Settings(**data)
