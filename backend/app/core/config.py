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
    todo_list_name: str = "StudySync"

    # AIHubMix（V0.3）
    aihubmix_base_url: str = "https://aihubmix.com/v1"
    aihubmix_api_key: str = ""

    # 服务
    host: str = "127.0.0.1"
    port: int = 8710
    log_level: str = "INFO"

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
