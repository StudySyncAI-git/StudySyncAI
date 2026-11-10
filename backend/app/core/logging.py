"""结构化日志 + 秘密脱敏。

所有日志经 RedactingFilter：已知的秘密值与常见模式（Bearer/sk-/长 token）替换为 ***。
"""
from __future__ import annotations

import logging
import re
import sys
from collections.abc import Mapping

from app.core import security

_PATTERNS = [
    re.compile(r"Bearer\s+[\w.\-]+", re.I),
    re.compile(r"sk-[\w\-]{16,}"),
    re.compile(r"(access_token|refresh_token|vc3|UID)[=:]\s*[\w.\-/]+", re.I),
]
_known_secrets: list[str] = []


def _collect_known() -> list[str]:
    vals = [security.get_secret(k) for k in
            (security.K_MS_REFRESH, security.K_MS_ACCESS, security.K_AI_KEY,
             security.K_CX_COOKIES)]
    return [v for v in vals if v and len(v) > 12]


def redact(text: str) -> str:
    for p in _PATTERNS:
        text = p.sub("***", text)
    for s in _known_secrets:
        if s in text:
            text = text.replace(s, "***")
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            if isinstance(record.args, Mapping):
                # logging 会把「单个 Mapping 参数」解包成 dict（供 %(name)s 占位符用）。
                # 必须保持 Mapping 类型：若用 tuple(...) 迭代 dict，只会留下 keys，
                # getMessage() 随即抛 "not all arguments converted during string formatting"。
                record.args = {
                    k: redact(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            else:
                record.args = tuple(redact(a) if isinstance(a, str) else a
                                    for a in record.args)
        record.msg = redact(str(record.msg))
        return True


def setup_logging(level: str = "INFO") -> None:
    global _known_secrets
    _known_secrets = _collect_known()
    from app.core.config import FROZEN, BACKEND_DIR
    if FROZEN or sys.stdout is None:
        # 安装版无控制台：日志滚动写入 data/app.log（同样过脱敏）
        from logging.handlers import RotatingFileHandler
        BACKEND_DIR.joinpath("data").mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            BACKEND_DIR / "data" / "app.log", maxBytes=1_000_000,
            backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%m-%d %H:%M:%S"))
    else:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S"))
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
