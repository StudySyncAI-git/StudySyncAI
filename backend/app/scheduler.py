"""APScheduler 定时轮询：默认 10 分钟 + 30s 抖动；夜间静默窗口自动降频。

风控姿态（R2）：抖动打散请求时间；单实例（max_instances=1）防重叠；
夜间（默认 0:00–6:30）将有效轮询间隔拉长到 poll_interval_night_minutes。
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler

from app.core.config import get_settings
from app.db import make_session
from app.sync.pipeline import poll_once

log = logging.getLogger("scheduler")
_last_ok = 0.0


def _in_quiet_window(hour: int, start: int, end: int) -> bool:
    return start <= hour < end if start <= end else (hour >= start or hour < end)


def poll_job(push_to_todo: bool = True) -> dict | None:
    global _last_ok
    s = get_settings()
    now = datetime.now()
    if _in_quiet_window(now.hour, s.quiet_start, s.quiet_end) and \
            time.time() - _last_ok < s.poll_interval_night_minutes * 60:
        log.debug("夜间静默窗口，跳过本轮")
        return None
    try:
        stats = poll_once(make_session(), s, push_to_todo=push_to_todo)
    except Exception:
        log.exception("轮询任务异常（不中断调度器）")
        return None
    if stats.get("ok"):
        _last_ok = time.time()
    log.info("轮询完成：%s", stats)
    return stats


def start_scheduler() -> BackgroundScheduler | None:
    s = get_settings()
    if not s.poll_enabled:
        log.info("轮询未启用（POLL_ENABLED=0）")
        return None
    sched = BackgroundScheduler(timezone="Asia/Shanghai")
    sched.add_job(
        poll_job, "interval", minutes=s.poll_interval_minutes, jitter=30,
        max_instances=1, coalesce=True, next_run_time=datetime.now(),
        id="poll", name="chaoxing-poll")
    sched.start()
    log.info("调度器已启动：每 %d 分钟（±30s 抖动），夜间 %d-%d 点降频为 %d 分钟",
             s.poll_interval_minutes, s.quiet_start, s.quiet_end,
             s.poll_interval_night_minutes)
    return sched
