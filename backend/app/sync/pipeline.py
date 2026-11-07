"""轮询管线：Provider 采集 → 课程关联 → 引擎同步。

单轮流程（稳态请求预算 ≈ 探活1 + 课程1 + 通知1~2 + 考试1 ≈ 5 次）：
  ① 会话探活（失败→login_expired，绝不自动重登）
  ② 课程列表 upsert（含 sync_enabled 保留）
  ③ 通知（作业/考试发布事件，事实主源）→ 逐条解析关联课程 → push
  ④ 考试列表（全量对账，哈希去重）→ push
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Course, SourceTask
from app.providers.base import AntiSpiderError, LoginExpiredError
from app.providers.chaoxing import ChaoxingProvider
from app.providers.chaoxing.client import ChaoxingHTTP
from app.schemas.canonical import CanonicalCourse, CanonicalTask
from app.sync.engine import SyncEngine
from app.sync.graph_client import GraphClient

log = logging.getLogger("sync.pipeline")

# 无课程归属的通知统一挂到「通知中心」桶
NOTICE_BUCKET = CanonicalCourse(provider="chaoxing", provider_course_id="_notices",
                                clazz_id="", name="通知中心")


def resolve_course(db: Session, course_list: list[CanonicalCourse],
                   task: CanonicalTask) -> tuple[CanonicalCourse, bool]:
    """任务 → (关联课程, 是否允许同步)。

    匹配顺序：精确名称 → 包含匹配（通知「高等数学（1）」⊂ 课程「2026级高等数学（1）过程考核」）
    → 伪课程（notice-course:<名>）。已入库课程尊重其 sync_enabled 开关。
    """
    name = str(task.raw_payload.get("courseName", ""))
    if not name and db is not None and task.item_type in ("exam", "quiz"):
        # 考试列表行不带课程名：按标题关联已入库的同名任务（如「第二章章测」
        # 先经考试发布通知入库并获得课程），避免落进通知中心桶
        row = db.execute(
            select(Course).join(SourceTask, SourceTask.course_id == Course.id)
            .where(SourceTask.title == task.title,
                   Course.provider_course_id.notlike(r"\_%"),
                   SourceTask.provider == task.provider)
            .limit(1)).scalar_one_or_none()
        if row is not None:
            name = row.name
    if not name:
        matched = NOTICE_BUCKET
    else:
        exact = next((c for c in course_list if c.name == name), None)
        if exact:
            matched = exact
        else:
            partial = next((c for c in course_list
                            if name in c.name or c.name in name), None)
            matched = partial or CanonicalCourse(
                provider="chaoxing", provider_course_id=f"_nc:{name}",
                clazz_id="", name=name)
    row = None
    if db is not None:
        row = db.execute(select(Course).where(
            Course.provider == matched.provider,
            Course.provider_course_id == matched.provider_course_id,
            Course.clazz_id == matched.clazz_id)).scalar_one_or_none()
    return matched, (row.sync_enabled if row is not None else True)


def poll_once(db: Session, settings: Settings, push_to_todo: bool = True) -> dict:
    provider = ChaoxingProvider(
        ChaoxingHTTP(min_interval=settings.http_min_interval))
    engine = SyncEngine(
        db, GraphClient(settings) if push_to_todo else None, settings.todo_list_name)
    stats: dict = {"tasks": 0, "created": 0, "updated": 0, "skipped": 0,
                   "recorded": 0, "errors": 0, "requests": 0}
    try:
        if not provider.is_healthy():
            stats["error"] = "login_expired"
            log.warning("学习通会话过期，本轮跳过（等待人工重新扫码）")
            return stats
        course_list = provider.fetch_courses()
        for c in course_list:
            engine.upsert_course(c)
        stats["courses"] = len(course_list)
        for task in provider.fetch_tasks():
            course, enabled = resolve_course(db, course_list, task)
            r = engine.push(course, task, allow_sync=enabled)
            stats["tasks"] += 1
            if r.action == "error":
                stats["errors"] += 1
            else:
                stats[r.action] = stats.get(r.action, 0) + 1
            log.info("[%s] %s %s %s", r.action, task.item_type, task.title, r.detail)
        stats["ok"] = True
    except LoginExpiredError:
        stats["error"] = "login_expired"
        log.warning("学习通会话过期（采集途中），本轮中止")
    except AntiSpiderError as e:
        stats["error"] = "antispider"
        stats["message"] = str(e)
        log.error("触发反爬验证页，立即停止：%s", e)
    finally:
        stats["requests"] = provider.http.request_count
    return stats
