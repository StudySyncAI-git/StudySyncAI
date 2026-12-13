"""任务中心聚合（FR-8 V1.2）：local / todo / both 三模式统一视图。

- local：本地 SourceTask（学习通采集 + 手动创建），无微软账号也完整可用
- todo：直接枚举 Microsoft To Do 全部列表与任务（只读展示 + 勾选联动）
- both：本地为主，补上 todo-only（未与本地任务映射的远端待办）

前后端契约见 _local_item / _todo_item：分组与过滤在前端做（数据量百级），
后端一次给全量 items + lists。
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Course, SourceTask, TodoTask
from app.sync.graph_client import GraphClient

log = logging.getLogger("sync.center")

ACTIVE_STATUSES = ("synced", "queued", "manual_required", "recorded")
DONE_STATUSES = ("submitted", "ended", "withdrawn")

# 已完成条目只保留最近这些（both/todo 模式下 Graph 全量拉回后截断）
MAX_DONE = 100


def _raw_of(t: SourceTask) -> tuple[str | None, str | None]:
    try:
        data = json.loads(t.raw_json or "{}") or {}
    except json.JSONDecodeError:
        data = {}
    return data.get("due_at") or None, data.get("url") or None


def _sort_key(item: dict[str, Any]) -> tuple:
    """未完成在前；截止时间解析后升序（无截止沉底）；同级按 key 稳定排序。"""
    raw = item.get("due_at")
    ts = None
    if raw:
        try:
            d = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            ts = (d.replace(tzinfo=UTC) if d.tzinfo is None else d).timestamp()
        except ValueError:
            pass
    return (item["done"], ts is None, ts if ts is not None else 0, item.get("key", ""))


def _local_item(t: SourceTask, course: Course | None, m: TodoTask | None,
                default_list_name: str) -> dict[str, Any]:
    due, url = _raw_of(t)
    return {
        "key": f"L{t.id}",
        "source": "local",
        "st_id": t.id,
        "provider": course.provider if course else "",  # manual/todo 可拖拽改期；chaoxing 不可
        "title": t.title,
        "item_type": t.item_type,
        "status": t.status,
        "course": course.name if course else "",
        "list_name": default_list_name,
        "due_at": due,
        "url": url,
        "done": t.status in DONE_STATUSES,
        "important": t.item_type == "exam",
        "recurrence": t.recurrence or "",
        "ms_task_id": m.ms_task_id if m else None,
        "list_id": m.ms_list_id if m else None,
        "task_id": m.ms_task_id if m else None,
        "completed_at": None,
    }


def _todo_item(lst: dict[str, Any], task: dict[str, Any]) -> dict[str, Any]:
    due = (task.get("dueDateTime") or {}).get("dateTime") or None
    # To Do 会把 dueDateTime 归一化为纯日期（0001-01-01 也出现过，视为无截止）
    if due and due.startswith("0001"):
        due = None
    done = task.get("status") == "completed"
    return {
        "key": f"T:{lst['id']}:{task['id']}",
        "source": "todo",
        "st_id": None,
        "title": task.get("title", ""),
        "item_type": "todo",
        "status": "completed" if done else "notStarted",
        "course": "",
        "list_name": lst.get("displayName", ""),
        "due_at": due,
        "url": None,
        "done": done,
        "important": task.get("importance") == "high",
        "recurrence": "",
        "ms_task_id": task["id"],
        "list_id": lst["id"],
        "task_id": task["id"],
        "completed_at": task.get("completedDateTime", {}).get("dateTime")
        if isinstance(task.get("completedDateTime"), dict) else None,
    }


def _local_items(db: Session, default_list_name: str) -> list[dict[str, Any]]:
    rows = db.execute(
        select(SourceTask, Course, TodoTask)
        .outerjoin(Course, SourceTask.course_id == Course.id)
        .outerjoin(TodoTask, TodoTask.source_task_id == SourceTask.id)
        .where(SourceTask.status.notin_(("ignored", "superseded", "deleted")))
        .order_by(SourceTask.id)
    ).all()
    return [_local_item(t, c, m, default_list_name) for t, c, m in rows]


def _todo_items(g: GraphClient) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """拉全量 To Do 列表+任务。返回 (items, lists)；lists 供前端做分组导航。"""
    lists = g.list_lists()
    items: list[dict[str, Any]] = []
    for lst in lists:
        for task in g.list_tasks(lst["id"]):
            items.append(_todo_item(lst, task))
    return items, [{"id": x["id"], "name": x.get("displayName", "")} for x in lists]


def center_payload(db: Session, settings, mode: str = "both") -> dict[str, Any]:
    """任务中心一次取全：{authed, mode, lists, items, default_list_name}。"""
    if mode not in ("local", "todo", "both"):
        mode = "both"
    out: dict[str, Any] = {
        "mode": mode, "authed": False, "lists": [],
        "default_list_name": settings.todo_list_name or "任务", "items": [],
    }
    local: list[dict[str, Any]] = []
    todo: list[dict[str, Any]] = []
    authed = False
    if mode in ("local", "both"):
        local = _local_items(db, out["default_list_name"])
    if mode in ("todo", "both"):
        g = GraphClient(settings)
        authed = g.has_refresh_token()
        out["authed"] = authed
        if authed:
            try:
                todo, out["lists"] = _todo_items(g)
            except Exception as e:  # noqa: BLE001 — 远端故障不拖垮本地视图
                log.warning("任务中心拉取 To Do 失败（降级为本地）: %s", e)
                todo, out["lists"] = [], []

    if mode == "local":
        items = local
    elif mode == "todo":
        items = todo
    else:  # both：本地为主 + todo-only（按 ms_task_id 映射去重）
        mapped = {i["ms_task_id"] for i in local if i["ms_task_id"]}
        items = local + [i for i in todo if i["ms_task_id"] not in mapped]

    done_count = sum(1 for i in items if i["done"])
    if done_count > MAX_DONE:  # 已完成的只留最近 MAX_DONE 条，控制载荷
        kept_done = sorted((i for i in items if i["done"]),
                           key=lambda x: x.get("completed_at") or "",
                           reverse=True)[:MAX_DONE]
        items = [i for i in items if not i["done"]] + kept_done
    out["items"] = sorted(items, key=_sort_key)
    out["total_active"] = sum(1 for i in out["items"] if not i["done"])
    out["fetched_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    return out
