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

import json
import logging
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import FROZEN, BACKEND_DIR, exe_path
from app.models import Course, SourceTask, UserSetting

log = logging.getLogger("sync.reminders")

# 安装版是 windowed 程序（无控制台），subprocess 调 schtasks 这类控制台程序
# 若不加 CREATE_NO_WINDOW，每次调用都会闪一个黑色命令行窗口——同步巡检
# 每分钟跑、每任务注册 4 个档位，就是用户看到的「task.exe 弹窗刷屏」。
# 非 Windows 平台无此标志，取 0 不影响。
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _fire_command(task_id: int, stage: str) -> str:
    """计划任务到点要执行的命令行。

    开发期：venv pythonw + scripts/reminder_fire.py（无窗口）。
    安装版：直接调 StudySync.exe --reminder <id> <stage>。
    """
    if FROZEN:
        return f'"{exe_path()}" --reminder {task_id} {stage}'
    pythonw = BACKEND_DIR / ".venv" / "Scripts" / "pythonw.exe"
    fire = BACKEND_DIR / "scripts" / "reminder_fire.py"
    return f'"{pythonw}" "{fire}" {task_id} {stage}'

# 提醒档位（用户定义）：截止前 3h / 2h / 1h / 15min
REMINDER_STAGES: list[tuple[str, timedelta]] = [
    ("3h", timedelta(hours=3)),
    ("2h", timedelta(hours=2)),
    ("1h", timedelta(hours=1)),
    ("15m", timedelta(minutes=15)),
]
_STAGE_LABEL = {"3h": "3 小时", "2h": "2 小时", "1h": "1 小时", "15m": "15 分钟"}


def stage_label(stage: str) -> str:
    """档位名 → 中文标签（覆盖全局档与自定义分钟档「180m」）。"""
    if stage in _STAGE_LABEL:
        return _STAGE_LABEL[stage]
    if stage.endswith("m"):
        try:
            m = int(stage[:-1])
        except ValueError:
            return stage
        if m >= 60 and m % 60 == 0:
            return f"{m // 60} 小时"
        return f"{m} 分钟"
    return stage


def stages_for(st: SourceTask) -> list[tuple[str, timedelta]]:
    """任务的提醒档位：reminder_minutes 列（JSON 分钟数组）优先，空则全局档。

    自定义档位名 = 「{分钟}m」（如 45m / 180m），schtasks 任务名安全且与
    全局档（3h/15m…）不冲突。
    """
    raw = (st.reminder_minutes or "").strip()
    if raw:
        try:
            import json
            minutes = sorted({int(m) for m in json.loads(raw) if 0 < int(m) <= 43200},
                             reverse=True)
            if minutes:
                return [(f"{m}m", timedelta(minutes=m)) for m in minutes]
        except (ValueError, TypeError, json.JSONDecodeError):
            pass  # 坏数据 → 退回全局档
    return list(REMINDER_STAGES)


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

    label = stage_label(stage)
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
    r = subprocess.run(["schtasks", *args], capture_output=True, text=True,
                       creationflags=NO_WINDOW)
    return r.returncode == 0


def register_jobs(task_id: int, due_utc: datetime,
                  stages: list[tuple[str, timedelta]] | None = None) -> int:
    """为任务注册到点计划任务（只注册未来时刻）。返回注册数。"""
    due_local = due_utc.astimezone()  # 转本机时区（schtask 用本地时间）
    n = 0
    for stage, delta in stages or REMINDER_STAGES:
        fire_at = due_local - delta
        if fire_at <= datetime.now().astimezone() + timedelta(minutes=1):
            continue  # 已过时刻不注册
        tr = _fire_command(task_id, stage)
        ok = _schtasks("/Create", "/F", "/TN", _job_name(task_id, stage),
                       "/TR", tr, "/SC", "ONCE",
                       "/SD", fire_at.strftime("%Y/%m/%d"),
                       "/ST", fire_at.strftime("%H:%M"))
        n += ok
    return n


def clear_jobs(task_id: int,
               stages: list[tuple[str, timedelta]] | None = None) -> None:
    """注销任务的提醒计划任务；stages 给定时精确删（自定义档位名不定）。"""
    for stage, _ in stages or REMINDER_STAGES:
        _schtasks("/Delete", "/F", "/TN", _job_name(task_id, stage))


def _clear_recorded_jobs(task_id: int, marker_value: str) -> None:
    """按 rj:{id} marker 里记录的档位名精确注销（档位随任务自定义而变）。"""
    try:
        names = json.loads(marker_value or "{}").get("stages") or []
    except json.JSONDecodeError:
        names = []
    for name in names:
        _schtasks("/Delete", "/F", "/TN", _job_name(task_id, str(name)))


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
        stages = stages_for(st)
        sig = json.dumps({"due": str(due_raw),
                          "stages": [s for s, _ in stages]}, ensure_ascii=False)
        key = f"rj:{st.id}"
        reg = db.get(UserSetting, key)
        if (reg.value if reg else None) != sig:  # 新任务/截止或档位变更 →（重）注册
            if reg is not None:
                _clear_recorded_jobs(st.id, reg.value)
            n = register_jobs(st.id, due, stages)
            db.merge(UserSetting(key=key, value=sig))
            db.commit()
            if n:
                stats["registered"] += 1
                log.info("已注册 %d 个系统提醒：%s（截止 %s）", n, st.title, due_raw)
    # 清理：不再需要提醒的任务（完成/结束/删除/已截止）
    for reg in db.scalars(select(UserSetting).where(
            UserSetting.key.like("rj:%"))).all():
        tid = int(reg.key.split(":")[1])
        if tid not in active_ids:
            _clear_recorded_jobs(tid, reg.value)
            clear_jobs(tid)  # 防御：全局档位名再扫一遍（坏 marker 时兜底）
            db.delete(reg)
            stats["cleared"] += 1
    if stats["cleared"]:
        db.commit()
    return stats
