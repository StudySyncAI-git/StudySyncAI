"""凭据存取：Windows 凭据管理器（keyring）唯一入口。

原则：任何秘密（MS 令牌、学习通 Cookie、AI Key）不落盘明文、不进日志、不进 git。
"""
from __future__ import annotations

import keyring

SERVICE = "StudySyncAI"


def set_secret(name: str, value: str) -> None:
    keyring.set_password(SERVICE, name, value)


def get_secret(name: str) -> str | None:
    try:
        v = keyring.get_password(SERVICE, name)
    except keyring.errors.KeyringError:
        return None
    return v


def delete_secret(name: str) -> None:
    try:
        keyring.delete_password(SERVICE, name)
    except keyring.errors.KeyringError:
        pass


# 常用键名
K_MS_REFRESH = "ms_refresh_token"
K_MS_ACCESS = "ms_access_token"      # 缓存，随过期刷新
K_MS_EXPIRES = "ms_access_expires"   # epoch 秒
K_CX_COOKIES = "chaoxing_cookies"
K_AI_KEY = "aihubmix_api_key"
