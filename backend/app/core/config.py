"""配置体系：.env（非敏感）+ keyring（敏感）双层。"""
from __future__ import annotations

import os
import shutil
import sys
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# PyInstaller 冻结版：代码装在 Program Files（不可写），数据/配置移到 %APPDATA%\StudySync
FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    BACKEND_DIR = Path(os.environ.get("APPDATA", Path.home())) / "StudySync"
else:
    BACKEND_DIR = Path(__file__).resolve().parents[2]


def bundle_dir() -> Path:
    """打包资源根（web/out、assets/；PyInstaller 下是 _internal）。开发期即仓库根。"""
    if FROZEN:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[3]


def exe_path() -> Path:
    """本程序可执行文件：开发期 = venv python，安装版 = StudySync.exe。"""
    return Path(sys.executable if FROZEN else sys.argv[0])


def ensure_default_assets() -> None:
    """安装版首跑：把内置默认资产（提示音等）复制到用户数据目录（用户可自行替换）。"""
    if not FROZEN:
        return
    dst = BACKEND_DIR / "data"
    for name in ("reminder.mp3",):
        s, d = bundle_dir() / "assets" / name, dst / name
        if s.exists() and not d.exists():
            shutil.copy2(s, d)


def set_env_value(key: str, value: str) -> None:
    """把非敏感配置（如 MS_CLIENT_ID）写进数据目录 .env：已存在的键替换、否则追加，
    并清掉设置缓存让新值立即生效。只允许白名单键——绝不往 .env 写秘密。"""
    allowed = {"MS_CLIENT_ID", "TODO_LIST_NAME", "MS_TENANT"}
    if key not in allowed:
        raise ValueError(f"不允许通过设置页写 .env 键：{key}")
    path = BACKEND_DIR / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out, hit = [], False
    for ln in lines:
        st = ln.strip()
        if st.startswith("#") or "=" not in st:
            out.append(ln)
            continue
        k = st.split("=", 1)[0].strip()
        if k.upper() == key:
            out.append(f"{key}={value}")
            hit = True
        else:
            out.append(ln)
    if not hit:
        out.append(f"{key}={value}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    get_settings.cache_clear()


def apply_frozen_defaults(s: Settings) -> Settings:
    """安装版体验默认值：轮询默认开（.env 里显式写 POLL_ENABLED=0 仍可关闭）。

    model_fields_set 只含真正来自 .env/环境变量/构造参数的键——缺省字段不在其中，
    借此区分「用户没配置」和「用户显式配了关闭」。
    """
    if FROZEN and "poll_enabled" not in s.model_fields_set:
        s.poll_enabled = True
    return s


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
    llm_timeout_s: float = 45.0         # 单条通知的 AI 超时（太长会拖住整轮采集）
    confidence_threshold: float = 0.75  # AI 判断低于此值进人工确认队列

    # 服务
    host: str = "127.0.0.1"
    port: int = 8710
    lan_enabled: bool = False  # 手机互联：开后重启绑 0.0.0.0（/api 有配对令牌守卫）
    log_level: str = "INFO"
    dev_reload: bool = False  # 开发期热重载（RELOAD=1）

    # 轮询（V0.2）
    poll_enabled: bool = False
    # 启动时自动采集一轮（独立于周期轮询；关掉自动轮询也能用）
    poll_on_startup: bool = False
    poll_interval_minutes: int = 10
    poll_interval_night_minutes: int = 30
    quiet_start: int = 0      # 夜间静默窗口起（时，含）
    quiet_end: int = 6        # 夜间静默窗口止（时，不含）
    notice_pages: int = 1     # 每轮通知拉取页数（20 条/页）
    http_min_interval: float = 2.0
    # AI 实践作业补充链接（消息里没带链接时手动粘贴，每行/逗号一个）
    ai_practice_urls: str = ""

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
    s = apply_frozen_defaults(Settings())
    s.data_dir.mkdir(parents=True, exist_ok=True)
    ensure_default_assets()
    return s
