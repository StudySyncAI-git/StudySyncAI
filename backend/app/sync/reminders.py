"""系统级提醒：OS 计划任务驱动（主程序是否运行都会响）。

架构（2026-11-08 按用户需求重构）：
  注册：check_reminders() 每分钟巡检——为每个「进行中且有截止时间」的任务注册
        4 个一次性计划任务（截止前 3小时/2小时/1小时/15分钟），到点由
        Windows 直接运行 scripts/reminder_fire.py（pythonw 无窗口）：
        播放自定义提示音 + Toast（进 Windows 通知中心）。
  撤销：任务完成/结束/删除时注销其全部计划任务；截止时间变更则重注册。
  状态：user_settings 键 rj:{id} 记录已注册的截止时间（变化即重注册）。

StudySync 主程序关闭不影响已注册的提醒——由操作系统保证触发。
"""
from __future__ import annotations

import logging
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Course, SourceTask, UserSetting

log = logging.getLogger("sync.reminders")

BACKEND_DIR = Path(__file__).resolve().parents[2]
PYTHONW = BACKEND_DIR / ".venv" / "Scripts" / "pythonw.exe"
FIRE_SCRIPT = BACKEND_DIR / "scripts" / "reminder_fire.py"

# 提醒档位（用户定义）：截止前 3h / 2h / 1h / 15min
REMINDER_STAGES: list[tuple[str, timedelta]] = [
    ("3h", timedelta(hours=3)),
    ("2h", timedelta(hours=2)),
    ("1h", timedelta(hours=1)),
    ("15m", timedelta(minutes=15)),
]
_STAGE_LABEL = {"3h": "3 小时", "2h": "2 小时", "1h": "1 小时", "15m": "15 分钟"}


# ---------------- 声音与通知 ----------------

def play_asset(filename: str, alias: str = "ssSnd") -> None:
    """播放 data/ 目录下的音频资产（mp3/wav，MCI）；失败静默。"""
    path = BACKEND_DIR / "data" / filename
    if not path.exists():
        return
    try:
        import ctypes
        w = ctypes.windll.winmm
        w.mciSendStringW(f"close {alias}", None, 0, None)
        if w.mciSendStringW(f'open "{path}" type mpegvideo alias {alias}',
                            None, 0, None) == 0:
            w.mciSendStringW(f"play {alias}", None, 0, None)
    except Exception:  # noqa: BLE001
        pass


def toast(title: str, body: str) -> None:
    """Windows Toast（进通知中心）；失败仅记日志。"""
    try:
        from windows_toasts import WindowsToaster
        toaster = WindowsToaster("StudySync AI")
        toaster.show_toast(toaster.text_toast(title, body))
    except Exception as e:  # noqa: BLE001
        log.info("Toast 不可用: %s", e)


def _play_sound() -> None:
    """提醒提示音（自定义 mp3 → 系统蜂鸣兜底）。"""
    if (BACKEND_DIR / "data" / "reminder.mp3").exists():
        play_asset("reminder.mp3", "ssRem")
        return
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:  # noqa: BLE001
        pass


def fire_notification(task_id: int, stage: str) -> None:
    """由系统计划任务触发：查库取任务信息 → 声音 + Toast。"""
    from app.db import make_session

    label = _STAGE_LABEL.get(stage, stage)
    try:
        db = make_session()
        st = db.get(SourceTask, task_id)
        title = st.title if st else "学习任务"
        due = ""
        course = db.get(Course, st.course_id) if st else None
        if st and st.raw_json:
            import json
            try:
                due = str(json.loads(st.raw_json).get("due_at") or "")[:16].replace("T", " ")
            except ValueError:
                pass
        body = f"{course.name if course else ''} · 截止 {due}（北京时间请自行换算）"
    except Exception as e:  # noqa: BLE001
        title, body = "学习任务", f"任务 #{task_id}（{e}）"
    _play_sound()
    try:
        from windows_toasts import WindowsToaster
        toaster = WindowsToaster("StudySync AI")
        toast = toaster.text_toast(f"⏰ 还有 {label}截止：{title[:30]}", body[:80])
        toaster.show_toast(toast)
    except Exception as e:  # noqa: BLE001
        log.info("Toast 不可用（仅声音）: %s", e)


# ---------------- 计划任务注册 ----------------

def _job_name(task_id: int, stage: str) -> str:
    return f"StudySyncRM_{task_id}_{stage}"


def _schtasks(*args: str) -> bool:
    r = subprocess.run(["schtasks", *args], capture_output=True, text=True)
    return r.returncode == 0


def register_jobs(task_id: int, due_utc: datetime) -> int:
    """为任务注册 4 个到点计划任务（只注册未来时刻）。返回注册数。"""
    due_local = due_utc.astimezone()  # 转本机时区（schtask 用本地时间）
    n = 0
    for stage, delta in REMINDER_STAGES:
        fire_at = due_local - delta
        if fire_at <= datetime.now().astimezone() + timedelta(minutes=1):
            continue  # 已过时刻不注册
        tr = (f'"{PYTHONW}" "{FIRE_SCRIPT}" {task_id} {stage}')
        ok = _schtasks("/Create", "/F", "/TN", _job_name(task_id, stage),
                       "/TR", tr, "/SC", "ONCE",
                       "/SD", fire_at.strftime("%Y/%m/%d"),
                       "/ST", fire_at.strftime("%H:%M"))
        n += ok
    return n


def clear_jobs(task_id: int) -> None:
    for stage, _ in REMINDER_STAGES:
        _schtasks("/Delete", "/F", "/TN", _job_name(task_id, stage))


# ---------------- 巡检（调度器每 60s 调用）----------------

def check_reminders(db: Session, sound: bool = True,  # noqa: ARG001 兼容旧签名
                    now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    stats = {"checked": 0, "registered": 0, "cleared": 0}
    rows = db.scalars(select(SourceTask).where(
        SourceTask.status.in_(["synced", "queued", "recorded"]),
        SourceTask.item_type.in_(["homework", "exam", "quiz"]))).all()
    active_ids = set()
    for st in rows:
        if st.provider == "manual" and False:
            continue
        stats["checked"] += 1
        active_ids.add(st.id)
        try:
            import json
            data = json.loads(st.raw_json or "{}")
            due_raw = data.get("due_at")
            if not due_raw:
                continue
            due = datetime.fromisoformat(str(due_raw))
            due = due.replace(tzinfo=timezone.utc) if due.tzinfo is None else due
        except (ValueError, TypeError):
            continue
        if due <= datetime.now(timezone.utc):
            continue  # 已截止的无需提醒
        key = f"rj:{st.id}"
        reg = db.get(UserSetting, key)
        recorded_due = reg.value if reg else None
        if recorded_due != str(due_raw):  # 新任务或截止时间变更 → （重）注册
            if reg is not None:
                clear_jobs(st.id)
            n = register_jobs(st.id, due)
            db.merge(UserSetting(key=key, value=str(due_raw)))
            db.commit()
            if n:
                stats["registered"] += 1
                log.info("已注册 %d 个系统提醒：%s（截止 %s）", n, st.title, due_raw)
    # 清理：不再需要提醒的任务（完成/结束/删除/已截止）
    for reg in db.scalars(select(UserSetting).where(
            UserSetting.key.like("rj:%"))).all():
        tid = int(reg.key.split(":")[1])
        if tid not in active_ids:
            clear_jobs(tid)
            db.delete(reg)
            stats["cleared"] += 1
    if stats["cleared"]:
        db.commit()
    return stats
