"""本地提醒引擎：截止前多档倒计时提醒（Windows Toast + 提示音）。

档位（PRD「截止之前不断提醒」+ FR-3.10 精神）：
  作业/测验：截止前 24h → 6h → 1h
  考试：     开考前 3天 → 1天 → 3小时 → 30分钟
去重：user_settings 记录 rm:{task_id}:{档位}，每档只发一次。
声音：winsound 系统提示音（可关闭 REMINDER_SOUND=0）；Toast 失败不影响声音/日志。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Course, SourceTask, UserSetting

log = logging.getLogger("sync.reminders")

REMINDER_OFFSETS: dict[str, list[tuple[str, timedelta]]] = {
    "homework": [("24h", timedelta(hours=24)), ("6h", timedelta(hours=6)),
                 ("1h", timedelta(hours=1))],
    "quiz": [("24h", timedelta(hours=24)), ("6h", timedelta(hours=6)),
             ("1h", timedelta(hours=1))],
    "exam": [("3d", timedelta(days=3)), ("1d", timedelta(days=1)),
             ("3h", timedelta(hours=3)), ("30m", timedelta(minutes=30))],
}
# 档位显示名
_OFFSET_LABEL = {"24h": "24 小时", "6h": "6 小时", "1h": "1 小时",
                 "3d": "3 天", "1d": "1 天", "3h": "3 小时", "30m": "30 分钟"}


def _naive_utc(d: datetime) -> datetime:
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def _sent_key(st_id: int, tag: str) -> str:
    return f"rm:{st_id}:{tag}"


SOUND_FILE = "data/reminder.mp3"  # 相对 backend 运行目录；自定义提示音


def _play_sound() -> None:
    """自定义提示音（mp3，MCI 播放）；文件缺失或失败回落系统蜂鸣。"""
    import os
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "data", "reminder.mp3")
    if os.path.exists(path):
        try:
            import ctypes
            w = ctypes.windll.winmm
            w.mciSendStringW("close ssRem", None, 0, None)
            if w.mciSendStringW(f'open "{path}" type mpegvideo alias ssRem',
                                None, 0, None) == 0:
                w.mciSendStringW("play ssRem", None, 0, None)
                return
        except Exception:  # noqa: BLE001
            pass
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:  # noqa: BLE001
        pass


def _notify(title: str, body: str, sound: bool) -> None:
    """Windows Toast + 自定义提示音；任何失败仅记日志。"""
    if sound:
        _play_sound()
    try:
        from windows_toasts import ToastTextFields, WindowsToaster

        toaster = WindowsToaster("StudySync AI")
        toast = toaster.text_toast(title, body)
        toaster.show_toast(toast)
    except Exception as e:  # noqa: BLE001
        log.info("提醒（Toast 不可用，仅日志/声音）：%s - %s (%s)", title, body, e)


def check_reminders(db: Session, sound: bool = True,
                    now: datetime | None = None) -> dict:
    """巡检所有未完成任务的多档提醒点，触发未发送的提醒。返回统计。"""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    stats = {"checked": 0, "fired": 0}
    for st in db.scalars(select(SourceTask).where(
            SourceTask.status.in_(["synced", "queued", "recorded"]),
            SourceTask.item_type.in_(["homework", "exam", "quiz"]))).all():
        try:
            import json
            data = json.loads(st.raw_json or "{}")
        except ValueError:
            continue
        # 考试锚点=开考（due_at 即开考），作业锚点=截止
        anchor_raw = data.get("due_at")
        if not anchor_raw:
            continue
        try:
            anchor = _naive_utc(datetime.fromisoformat(str(anchor_raw)))
        except ValueError:
            continue
        stats["checked"] += 1
        course = db.get(Course, st.course_id)
        cname = course.name if course else ""
        for tag, delta in REMINDER_OFFSETS.get(st.item_type, []):
            fire_at = anchor - delta
            # 已过提醒点但尚未发送（迟发窗口 2 小时，避免补发陈年提醒）
            if fire_at <= now <= fire_at + timedelta(hours=2):
                key = _sent_key(st.id, tag)
                if db.get(UserSetting, key) is not None:
                    continue
                db.merge(UserSetting(key=key, value="1"))
                db.commit()
                stats["fired"] += 1
                kind = "开考" if st.item_type == "exam" else "截止"
                _notify(
                    f"⏰ 还有{_OFFSET_LABEL.get(tag, tag)}{kind}：{st.title[:30]}",
                    f"{cname} · {anchor_raw[:16].replace('T', ' ')} {kind}",
                    sound)
                log.info("提醒触发：%s %s（%s，%s）", st.title, kind, cname, tag)
            elif now > fire_at + timedelta(hours=2):
                # 超过迟发窗口：直接标记已发送，防止未来补发
                key = _sent_key(st.id, tag)
                if db.get(UserSetting, key) is None:
                    db.merge(UserSetting(key=key, value="expired"))
                    db.commit()
    return stats
