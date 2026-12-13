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
from app.sync.pipeline import poll_once_guarded

log = logging.getLogger("scheduler")
_last_ok = 0.0
_sched: BackgroundScheduler | None = None


def _in_quiet_window(hour: int, start: int, end: int) -> bool:
    return start <= hour < end if start <= end else (hour >= start or hour < end)


def poll_job(push_to_todo: bool = True) -> dict | None:
    global _last_ok
    from app.core.settings_service import effective_settings
    db = make_session()
    s = effective_settings(db)  # 尊重设置页覆盖（夜间间隔等可热改）
    now = datetime.now()
    if _in_quiet_window(now.hour, s.quiet_start, s.quiet_end) and \
            time.time() - _last_ok < s.poll_interval_night_minutes * 60:
        log.debug("夜间静默窗口，跳过本轮")
        return None
    try:
        stats = poll_once_guarded(db, s, push_to_todo=push_to_todo)
    except Exception:
        log.exception("轮询任务异常（不中断调度器）")
        return None
    if stats.get("error") == "poll_running":
        return stats          # 手动轮次在跑：本轮让路，不算失败
    if stats.get("ok"):
        _last_ok = time.time()
    try:                       # 看板的实时缓存失效（V1.5.9）：定时轮次也要回源
        from app.api.routes import _progress_invalidate
        _progress_invalidate()
    except Exception:
        pass
    log.info("轮询完成：%s", stats)
    # AI 学习计划自动触发（FR-6.2）：考试距开考 ≥3 天且无计划
    try:
        from app.sync.graph_client import GraphClient
        from app.sync.planner import auto_plan
        g = GraphClient(s)
        planned = auto_plan(make_session(), g if g.has_refresh_token() else None)
        if planned:
            log.info("AI 计划：自动生成 %d 份", planned)
    except Exception:
        log.exception("AI 计划自动触发异常（不中断轮询）")
    return stats


def retry_job() -> dict | None:
    """到期失败记录的重试（退避由引擎管理）。"""
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphClient

    s = get_settings()
    g = GraphClient(s)
    if not g.has_refresh_token():
        return None
    try:
        engine = SyncEngine(make_session(), g, s.todo_list_name)
        stats = engine.retry_failed()
        if stats.get("retried"):
            log.info("重试队列：%s", stats)
        return stats
    except Exception:
        log.exception("重试任务异常（不中断调度器）")
        return None


def reconcile_job(mode: str = "delta") -> dict | None:
    """对端对账：delta 每小时 / full 每日一次。"""
    from app.sync.engine import SyncEngine
    from app.sync.graph_client import GraphClient

    s = get_settings()
    g = GraphClient(s)
    if not g.has_refresh_token():
        return None
    try:
        engine = SyncEngine(make_session(), g, s.todo_list_name)
        stats = engine.reconcile(mode=mode)
        if stats.get("deleted") or stats.get("completed"):
            log.info("对账（%s）：%s", mode, stats)
        return stats
    except Exception:
        log.exception("对账任务异常（不中断调度器）")
        return None


def reminder_job() -> dict | None:
    """本地提醒巡检（多档倒计时 Toast + 提示音）+ 重复任务下一轮巡检。"""
    from app.sync.recurrence import sweep
    from app.sync.reminders import check_reminders

    s = get_settings()
    if not getattr(s, "reminder_enabled", True):
        return None
    try:
        db = make_session()
        stats = check_reminders(db, sound=getattr(s, "reminder_sound", True))
        if stats.get("fired"):
            log.info("提醒：%s", stats)
        # 重复任务：完成（含在 To Do 端勾掉，由对账发现）但尚未生成下一轮的 → 补生成
        try:
            from app.sync.graph_client import GraphClient
            g = GraphClient(s)
            spawned = sweep(db, g if g.has_refresh_token() else None)
            if spawned:
                log.info("重复任务：生成 %d 个下一轮", spawned)
        except Exception:
            log.exception("重复任务巡检异常（不中断提醒）")
        return stats
    except Exception:
        log.exception("提醒任务异常（不中断调度器）")
        return None


def start_scheduler() -> BackgroundScheduler:
    """构建并启动调度器（幂等：已存在则先关旧的再建新的）。

    V1.2.2 起调度器常驻——「自动轮询」只控制 poll 这一个 job，
    提醒/重试/对账/博客导出不再被轮询开关连坐（此前 POLL_ENABLED=0 会全灭）。
    配置一律走 effective_settings（.env + 设置页覆盖合并）。
    """
    global _sched
    from app.core.settings_service import effective_settings
    s = effective_settings(make_session())

    if _sched is not None:
        stop_scheduler()
    sched = BackgroundScheduler(timezone="Asia/Shanghai")
    if s.poll_enabled:
        sched.add_job(
            poll_job, "interval", minutes=s.poll_interval_minutes, jitter=30,
            max_instances=1, coalesce=True, next_run_time=datetime.now(),
            id="poll", name="chaoxing-poll")
    sched.add_job(
        retry_job, "interval", seconds=60, max_instances=1, coalesce=True,
        id="retry", name="sync-retry")
    if s.reconcile_enabled:
        sched.add_job(
            reconcile_job, "interval", hours=1, max_instances=1, coalesce=True,
            kwargs={"mode": "delta"}, id="reconcile-delta", name="reconcile-delta")
        sched.add_job(
            reconcile_job, "cron", hour=4, minute=30, kwargs={"mode": "full"},
            id="reconcile-full", name="reconcile-full")
    sched.add_job(
        reminder_job, "interval", seconds=60, max_instances=1, coalesce=True,
        id="reminders", name="deadline-reminders")
    # 博客快照每日导出（未配置博客目录时 job 内部自动跳过）
    from app.sync.blog_export import blog_export_job
    sched.add_job(
        blog_export_job, "cron", hour=0, minute=15,
        max_instances=1, coalesce=True, id="blog-export", name="blog-snapshot")
    sched.start()
    _sched = sched
    log.info("调度器已启动：%s / retry=60s / reconcile=%s / reminders=60s / blog-export=每日00:15"
             "，夜间 %d-%d 点降频为 %d 分钟",
             (f"poll={s.poll_interval_minutes}min(±30s)" if s.poll_enabled
              else "poll=关（仅手动采集）"),
             "1h(delta)+每日04:30(full)" if s.reconcile_enabled else "关",
             s.quiet_start, s.quiet_end, s.poll_interval_night_minutes)
    return sched


def startup_poll_once() -> bool:
    """程序启动时采集一轮（V1.5.7 开关 poll_on_startup）。

    与周期轮询独立：关掉「自动轮询」也仍可在每次开程序时抓一次。
    在后台线程执行，不阻塞 FastAPI 启动/窗口显示；复用 poll_job 的全部
    前置逻辑（夜间窗口判定、异常吞掉、AI 计划触发）。返回是否实际派发。
    """
    from app.core.settings_service import effective_settings
    s = effective_settings(make_session())
    if not getattr(s, "poll_on_startup", False):
        return False
    # 周期轮询已开时，调度器的 poll job 以 next_run_time=now 在启动即跑一轮，
    # 这里再派发就是重复采集（且两条线程可能并发写库）→ 让调度器那条负责。
    if s.poll_enabled:
        log.debug("poll_on_startup=on 但自动轮询已开：启动轮由调度器负责，跳过")
        return False
    import threading
    log.info("启动时自动采集一轮（poll_on_startup=on，自动轮询关闭）")
    threading.Thread(target=poll_job, name="startup-poll", daemon=True).start()
    return True


def stop_scheduler() -> None:
    global _sched
    if _sched is not None:
        try:
            _sched.shutdown(wait=False)
        except Exception:
            pass
        _sched = None


def restart_scheduler() -> BackgroundScheduler:
    """设置页改了轮询相关配置后调用：按新配置重建调度器，无需重启程序。"""
    stop_scheduler()
    return start_scheduler()
