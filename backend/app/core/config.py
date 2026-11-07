"""配置体系：.env（非敏感）+ keyring（敏感）双层。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Microsoft
    ms_client_id: str = ""
    ms_tenant: str = "common"  # common / consumers / organizations
    # To Do 目标列表：留空 = 系统默认「任务」列表（defaultList）；填名字 = 专用列表
    todo_list_name: str = ""

    # AIHubMix（V0.3）
    aihubmix_base_url: str = "https://aihubmix.com/v1"
    aihubmix_api_key: str = ""
    ai_enabled: bool = False            # 配置 Key 后开启
    llm_model: str = "gpt-4o-mini"
    confidence_threshold: float = 0.75  # AI 判断低于此值进人工确认队列

    # 服务
    host: str = "127.0.0.1"
    port: int = 8710
    log_level: str = "INFO"
    dev_reload: bool = False  # 开发期热重载（RELOAD=1）

    # 轮询（V0.2）
    poll_enabled: bool = False
    poll_interval_minutes: int = 10
    poll_interval_night_minutes: int = 30
    quiet_start: int = 0      # 夜间静默窗口起（时，含）
    quiet_end: int = 6        # 夜间静默窗口止（时，不含）
    notice_pages: int = 1     # 每轮通知拉取页数（20 条/页）
    http_min_interval: float = 2.0

    # 同步引擎（V0.4）
    withdrawn_strategy: str = "mark_completed"  # mark_completed / delete_todo / keep
    respect_remote_deletes: bool = True         # 用户在 To Do 手动删除 → 尊重，不复活
    reconcile_enabled: bool = True

    # 本地提醒（V1.0：多档倒计时 Toast + 提示音）
    reminder_enabled: bool = True
    reminder_sound: bool = True

    # 本地数据目录（数据库、资料库等）
    @property
    def data_dir(self) -> Path:
        return BACKEND_DIR / "data"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "studysync.db"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return s
