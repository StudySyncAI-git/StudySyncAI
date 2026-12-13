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


class AccessNoiseFilter(logging.Filter):
    """丢掉前端高频轮询的访问日志（每 2s 一条，日志文件被它们撑爆）。"""

    _NOISY = ("/api/system/poll-progress", "/api/system/health",
              "/api/system/lan-info", "/api/dashboard")

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001 — 格式化失败照常放行
            return True
        return not any(p in msg for p in self._NOISY)


def _tune_noisy_loggers() -> None:
    """降噪：APScheduler 每 60s 的「Job executed successfully」纯属噪音；
    uvicorn.access 挂过滤器，只丢高频轮询接口，其余访问日志照常保留。"""
    for name in ("apscheduler", "apscheduler.scheduler",
                 "apscheduler.executors.default"):
        logging.getLogger(name).setLevel(logging.WARNING)
    access = logging.getLogger("uvicorn.access")
    access.filters = [f for f in access.filters
                      if not isinstance(f, AccessNoiseFilter)]
    access.addFilter(AccessNoiseFilter())


def setup_logging(level: str = "INFO", log_name: str = "app.log") -> None:
    """装根 handler。log_name：主进程用 app.log；短命回调进程（--reminder 等）
    必须换一个文件——两个进程同时持有 app.log 句柄会让滚动改名直接 PermissionError。
    """
    global _known_secrets
    _known_secrets = _collect_known()
    from app.core.config import BACKEND_DIR, FROZEN
    if FROZEN or sys.stdout is None:
        # 安装版无控制台：日志滚动写入 data/<log_name>（同样过脱敏）
        from logging.handlers import RotatingFileHandler
        BACKEND_DIR.joinpath("data").mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            BACKEND_DIR / "data" / log_name, maxBytes=1_000_000,
            backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%m-%d %H:%M:%S"))
    else:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S"))
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    # 必须先 close 旧 handler 再替换（V1.5.8 修复）。安装版 setup_logging 会被调用
    # 两次（cli.main() 的 WARNING + main.py lifespan 的 s.log_level），旧实现
    # root.handlers[:] = [handler] 只换引用不关句柄 → 两个 RotatingFileHandler
    # 同时占着 app.log，滚动时 PermissionError，日志行被冲掉（实测 1.1 万条
    # "Logging error"、app.log 涨到 18MB）。
    for old in list(root.handlers):
        root.removeHandler(old)
        try:
            old.close()
        except Exception:  # noqa: BLE001 — 关不掉也不能阻止新 handler 装上
            pass
    root.addHandler(handler)
    root.setLevel(level.upper())
    _tune_noisy_loggers()
