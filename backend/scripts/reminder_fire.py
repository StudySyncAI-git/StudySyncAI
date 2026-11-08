# -*- coding: utf-8 -*-
"""系统计划任务触发的提醒执行器（pythonw 无窗口运行；StudySync 主程序无需开启）。

用法: pythonw reminder_fire.py <task_id> <stage_label>
动作: 查库取任务信息 → 播放自定义提示音 → Windows Toast（进通知中心）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from app.sync.reminders import fire_notification


def main() -> int:
    if len(sys.argv) < 3:
        return 1
    task_id = int(sys.argv[1])
    stage = sys.argv[2]
    fire_notification(task_id, stage)
    return 0


if __name__ == "__main__":
    sys.exit(main())
