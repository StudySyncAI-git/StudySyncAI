"""凭据存取：Windows 凭据管理器唯一入口（分块存储）。

背景（两层坑，均已实测踩过）：
  1. keyring 24+ 在 Windows 强制用 win32ctypes，其 CredWrite 有编组 bug；
  2. 更本质：Windows 凭据管理器单条 Generic 凭据上限 2560 字节
     （CRED_MAX_CREDENTIAL_BLOB_SIZE），MS 令牌（JWT）普遍 1.5~2.5KB+，
     UTF-16 编码后直接翻倍超限 → WinError 1783。
对策：pywin32 直连 + 按 UTF-8 字节分块（每块 2000B），条目 `name` 存块数索引，
块存于 `name#c1` `name#c2`…；先写块后写索引，中断不会读到半截数据。

原则：任何秘密（MS 令牌、学习通 Cookie、AI Key）不落盘明文、不进日志、不进 git。
"""
from __future__ import annotations

import sys

SERVICE = "StudySyncAI"
_CHUNK = 1200  # 字符数；str 经 pywin32 按 UTF-16 写入 ≈ 2400 字节 < 2560 上限

if sys.platform == "win32":
    import pywintypes
    import win32cred  # 来自 pywin32

    _CRED_ERROR = pywintypes.error  # CredRead/CredDelete 失败统一异常

    def _target(name: str) -> str:
        return f"{SERVICE}:{name}"

    def _write_raw(target: str, blob: str) -> None:
        win32cred.CredWrite({
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": target,
            "UserName": target,
            "CredentialBlob": blob,   # 本构建仅接受 str（按 UTF-16 存储）
            "Comment": "StudySync AI",
            "Persist": win32cred.CRED_PERSIST_ENTERPRISE,
        }, 0)

    def _read_raw(target: str) -> str | None:
        try:
            blob = win32cred.CredRead(
                target, win32cred.CRED_TYPE_GENERIC)["CredentialBlob"]
        except _CRED_ERROR:  # 未找到
            return None
        if isinstance(blob, str):
            return blob
        for enc in ("utf-16-le", "utf-8"):
            try:
                return blob.decode(enc)
            except (UnicodeDecodeError, AttributeError):
                continue
        return None

    def _delete_raw(target: str) -> None:
        try:
            win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC)
        except _CRED_ERROR:
            pass

    def set_secret(name: str, value: str) -> None:
        chunks = [value[i:i + _CHUNK] for i in range(0, len(value), _CHUNK)] or [""]
        for i, c in enumerate(chunks, 1):          # 先写块
            _write_raw(_target(f"{name}#{i}"), c)
        _write_raw(_target(name), str(len(chunks)))  # 后写索引

    def get_secret(name: str) -> str | None:
        idx = _read_raw(_target(name))
        if idx is None:
            return None
        try:
            n = int(idx)
        except ValueError:
            return None
        parts = [_read_raw(_target(f"{name}#{i}")) for i in range(1, n + 1)]
        if any(p is None for p in parts):
            return None
        return "".join(parts)  # type: ignore[arg-type]

    def delete_secret(name: str) -> None:
        idx = _read_raw(_target(name))
        if idx is not None:
            try:
                for i in range(1, int(idx) + 1):
                    _delete_raw(_target(f"{name}#{i}"))
            except ValueError:
                pass
        _delete_raw(_target(name))

else:  # 非 Windows（Docker/开发）：回落 keyring
    import keyring

    def set_secret(name: str, value: str) -> None:
        keyring.set_password(SERVICE, name, value)

    def get_secret(name: str) -> str | None:
        return keyring.get_password(SERVICE, name)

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
