"""博客联动：把脱敏学习快照导出到 Hexo source 目录（博客纯展示，零隐私出本机）。

隐私边界（刻意收紧）：
- 只导聚合数字：专注分钟数/热度分档、streak、任务完成计数与类型分布。
- 课程名、任务标题、备注、知识库内容一概不出本机。
- 类型词 homework/exam/quiz 是通用分类词，无隐私。

产物：{blog}/source/studysync/snapshot.json（Hexo 原样拷贝到 public，
由同目录 index.html 零依赖渲染）。配置：UserSetting "blog:path"（空=未启用）。
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.models import SourceTask, UserSetting

log = logging.getLogger("sync.blog_export")

BJ = ZoneInfo("Asia/Shanghai")
SETTING_KEY = "blog:path"
_SNAPSHOT_SUBDIR = Path("source") / "studysync"


def get_blog_path(db) -> str:
    row = db.get(UserSetting, SETTING_KEY)
    return (row.value or "").strip() if row else ""


def set_blog_path(db, value: str) -> None:
    db.merge(UserSetting(key=SETTING_KEY, value=value.strip()))
    db.commit()


def build_snapshot(db) -> dict:
    """聚合脱敏快照（专注统计复用 focus_service.stats_payload）。"""
    from app.focus_service import stats_payload

    focus = stats_payload(db, days=182)
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(weeks=26)
    by_type: dict[str, int] = {}
    done_26w = 0
    for it_type, changed in db.execute(
            select(SourceTask.item_type, SourceTask.last_changed_at)
            .where(SourceTask.status == "completed")).all():
        if it_type not in ("homework", "exam", "quiz"):
            continue
        by_type[it_type] = by_type.get(it_type, 0) + 1
        if changed and changed >= cutoff:
            done_26w += 1
    return {
        "generated_at": datetime.now(BJ).isoformat(timespec="seconds"),
        "focus": {
            "streak": focus["streak"],
            "best_streak": focus["best_streak"],
            "week_min": focus["week_min"],
            "total_min": focus["total_min"],
            "active_days": focus["active_days"],
            "days": focus["days"],
            "heatmap": focus["heatmap"],  # [{date, minutes, level}, ...]
        },
        "tasks": {"done_26w": done_26w, "by_type": by_type,
                  "done_total": sum(by_type.values())},
    }


def export_snapshot(db, blog_path: str | None = None) -> dict:
    """写快照到 {blog}/source/studysync/snapshot.json；返回 {ok, path, cells}。"""
    path = (blog_path or get_blog_path(db)).strip()
    if not path:
        return {"ok": False, "error": "未配置博客目录（设置页「博客联动」）"}
    out_dir = Path(path) / _SNAPSHOT_SUBDIR
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        payload = build_snapshot(db)
        out = out_dir / "snapshot.json"
        out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        log.info("博客快照已导出：%s（%d 格热力图）", out, len(payload["focus"]["heatmap"]))
        return {"ok": True, "path": str(out),
                "cells": len(payload["focus"]["heatmap"])}
    except OSError as e:
        log.exception("博客快照导出失败")
        return {"ok": False, "error": str(e)}


def snapshot_info(blog_path: str) -> dict:
    """已导出快照的元信息（设置页显示「上次导出」）。路径空/文件缺失不炸。"""
    out = {"last_export": "", "cells": 0, "has_page": False}
    if not blog_path:
        return out
    try:
        d = Path(blog_path) / _SNAPSHOT_SUBDIR
        f = d / "snapshot.json"
        if f.is_file():
            data = json.loads(f.read_text(encoding="utf-8"))
            out["last_export"] = str(data.get("generated_at", ""))
            out["cells"] = len((data.get("focus") or {}).get("heatmap") or [])
        out["has_page"] = (d / "index.html").is_file()
    except (OSError, ValueError):
        pass
    return out


def blog_export_job() -> dict | None:
    """调度器每日任务：配置了博客目录才导出。"""
    from app.db import make_session

    try:
        db = make_session()
        if not get_blog_path(db):
            return None
        return export_snapshot(db)
    except Exception:
        log.exception("博客快照定时导出异常")
        return None
