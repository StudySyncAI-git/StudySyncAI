"""同步引擎（V0.1 范围：create / update + 幂等 + 映射）。

三重防重复：
  1. source_tasks 唯一约束 (provider, course_id, item_type, provider_item_id)
  2. todo_tasks.source_task_id 唯一 → 同一任务至多一条映射
  3. sync_records.idempotency_key 唯一 → 重试/重推不重复副作用

FR-3.10 截止时间双写：dueDateTime + reminderDateTime 必须齐备。
提醒规则：作业/测验 = 截止前 24h；考试 = 开考前 24h（开考前 3 天的二次提醒
由本地 Windows Toast 在 V1.0 补充——To Do 单任务仅支持一个提醒时间）。
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Course, SourceTask, SyncRecord, TodoTask, UserSetting, utcnow
from app.schemas.canonical import CanonicalCourse, CanonicalTask
from app.sync.graph_client import GraphClient, GraphError

log = logging.getLogger("sync.engine")

PREFIX = {"homework": "[作业] ", "exam": "[考试] ", "quiz": "[测验] ",
          "notice": "[通知] ", "important_notice": "[通知] "}

# 失败退避（分钟）：第 1~5 次重试的间隔；超过次数转 retry_exhausted
RETRY_BACKOFF_MIN = [1, 5, 15, 60, 360]


def content_hash(t: CanonicalTask) -> str:
    blob = json.dumps(t.semantic_dict(), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def _direct_url_rank(url: str | None) -> int:
    """链接质量：带 enc 的作业链接 / 带 examId 的考试链接 > 普通通知详情链接。

    去重让位时用它决定谁覆盖谁——通知详情能打开，但 examnotes 直达更贴近任务。
    """
    if not url:
        return 0
    if "enc=" in url or "examnotes" in url or "examId=" in url:
        return 3
    return 1


def _work_id_from_raw(provider_item_id: str, raw_json: str = "") -> str:
    """从 SourceTask 行取 workId（身份/载荷/链接三处任一均可）。"""
    if provider_item_id.startswith("work:"):
        return provider_item_id[5:]
    try:
        data = json.loads(raw_json or "{}")
    except (ValueError, TypeError):
        data = {}
    rp = data.get("raw_payload") or {}
    if rp.get("workId"):
        return str(rp["workId"])
    m = re.search(r"[?&]workId=(\d+)", str(data.get("url") or ""))
    return m.group(1) if m else ""


def _work_id_of(t: CanonicalTask) -> str:
    """从 CanonicalTask 取 workId。"""
    if t.provider_item_id.startswith("work:"):
        return t.provider_item_id[5:]
    if t.raw_payload.get("workId"):
        return str(t.raw_payload["workId"])
    m = re.search(r"[?&]workId=(\d+)", t.url or "")
    return m.group(1) if m else ""


def _norm_course_family(name: str) -> str:
    """课程名族归一：同一门课在系统里常有双行（如「高等数学(1)」与
    「2026级高等数学（1）过程考核」——课程列表源与通知挂靠各认各的名）。
    归一规则：全角括号→半角、去空格、去「20XX级」前缀、去「过程考核」。
    括号内学期序号保留（高数(1)/(2) 是不同门课，不能并入同族）。
    """
    s = name.translate(str.maketrans("（）", "()")).replace(" ", "")
    s = re.sub(r"^\d{4}级", "", s)
    return s.replace("过程考核", "")


def course_family(a: str, b: str) -> bool:
    return bool(a) and bool(b) and _norm_course_family(a) == _norm_course_family(b)


def compute_reminder(item_type: str, due_at: datetime) -> datetime:
    hours = 24
    return due_at - timedelta(hours=hours)


def _dtz(v: datetime | None) -> dict | None:
    """aware UTC datetime → Graph DateTimeTimeZone（统一 UTC）。"""
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return {"dateTime": v.astimezone(UTC)
            .replace(tzinfo=None).isoformat(timespec="seconds") + ".0000000",
            "timeZone": "UTC"}


def build_payload(t: CanonicalTask, course_name: str) -> dict:
    title = f"{PREFIX.get(t.item_type, '')}{course_name}：{t.title}"
    body_parts = [t.description] if t.description else []
    if t.exam_end_at:
        body_parts.append(f"考试结束：{t.exam_end_at:%Y-%m-%d %H:%M} (UTC)")
    payload: dict = {
        "title": title[:255],
        "importance": t.importance,
        "body": {"content": "\n".join(body_parts)[:1000], "contentType": "text"},
    }
    due = _dtz(t.due_at)
    if due:
        payload["dueDateTime"] = due
        payload["reminderDateTime"] = _dtz(compute_reminder(t.item_type, t.due_at))
        payload["isReminderOn"] = True
    if t.url:
        payload["linkedResource"] = {
            "applicationName": "StudySync AI",
            "displayName": "在学习通中打开",
            "webUrl": t.url,
        }
    return payload


@dataclass
class SyncResult:
    action: str          # created / updated / skipped / error
    source_task_id: int
    detail: str = ""


class SyncEngine:
    def __init__(self, db: Session, graph: GraphClient | None, list_name: str) -> None:
        self.db = db
        self.graph = graph
        self.list_name = list_name
        self._list_id: str | None = None

    @property
    def list_id(self) -> str:
        """目标列表 ID：优先用 user_settings 缓存，避免每轮轮询都查询列表。

        背景（实测踩坑）：Graph 读副本存在短暂延迟，改名/建列表后立即列表查询
        可能读到旧数据，导致 ensure_list 误判而重复建列表。缓存 ID 后稳态零查询。
        """
        if self._list_id:
            return self._list_id
        if self.graph is None:
            raise RuntimeError("graph 未连接（仅入库模式）")
        row_id = self.db.get(UserSetting, "ms_list_id")
        row_name = self.db.get(UserSetting, "ms_list_name")
        if row_id is not None and row_id.value and row_name is not None \
                and row_name.value == self.list_name:
            self._list_id = row_id.value
            return self._list_id
        self._list_id = self.graph.ensure_list(self.list_name)
        self.db.merge(UserSetting(key="ms_list_id", value=self._list_id,
                                  updated_at=utcnow()))
        self.db.merge(UserSetting(key="ms_list_name", value=self.list_name,
                                  updated_at=utcnow()))
        self.db.commit()
        return self._list_id

    def invalidate_list_cache(self) -> None:
        """列表疑似消失（404）或配置变更时清缓存，下轮重新解析。"""
        self._list_id = None
        for key in ("ms_list_id", "ms_list_name"):
            row = self.db.get(UserSetting, key)
            if row is not None:
                self.db.delete(row)
        self.db.commit()

    # ---------------- 入口 ----------------

    def push(self, course: CanonicalCourse, task: CanonicalTask,
             allow_sync: bool = True) -> SyncResult:
        course_row = self.upsert_course(course)
        st = self._upsert_source_task(course_row.id, task)

        # 已提交（FR-3.11 / V1.2.7 广播）：手机作业列表是提交状态的权威源。
        # 必须放在跨源去重之前——弱源让位的 return 短路会把提交状态一起埋掉
        # （用户报「学习通已提交、待办仍挂着」的根因）；且同名任务常散在
        # 双课程行/双数据源（通知源+手机源），只标自己一条，用户界面上
        # 挂着的那条（幸存者）依然不动——要向同课程名族的孪生广播。
        if task.raw_payload.get("submitted"):
            return self._submitted_broadcast(st, task, course_row.name)

        # 跨源去重（FR-3.6 最小实现）：通知源与考试列表源可能描述同一考试
        # （同课程+同标题）。确定性规则：examlist/mwork（弱源，无课程信息）
        # 永远让位；两个同强源同标题 → 先到者胜（新来的让位，对应老师重发）。
        # V0.4 升级为模糊判重（时间窗重叠度）。
        # V1.2.7：弱源没有课程信息、课程挂靠有歧义（同名双课程行），
        # 同名任务在课程名族的另一行也存在时同样算重复。
        # 手动任务豁免：用户自建（含重复任务的下一轮）同名同课程是合法的
        # 不同实例，不做跨源去重。
        if task.provider != "manual" and task.item_type in ("homework", "exam", "quiz"):
            candidates = list(self.db.scalars(select(SourceTask).where(
                SourceTask.course_id == course_row.id,
                SourceTask.title == task.title,
                SourceTask.item_type.in_(["homework", "exam", "quiz"]),
                SourceTask.provider_item_id != task.provider_item_id,
                SourceTask.status != "superseded",
                SourceTask.id != st.id)).all())
            if not candidates and task.provider_item_id.startswith(
                    ("work:", "mwork:", "examlist:")):
                fam_ids = [c.id for c in self.db.scalars(select(Course)).all()
                           if c.id != course_row.id
                           and course_family(c.name, course_row.name)]
                if fam_ids:
                    candidates = list(self.db.scalars(select(SourceTask).where(
                        SourceTask.course_id.in_(fam_ids),
                        SourceTask.title == task.title,
                        SourceTask.item_type.in_(["homework", "exam", "quiz"]),
                        SourceTask.provider_item_id != task.provider_item_id,
                        SourceTask.status != "superseded",
                        SourceTask.id != st.id)).all())
            # 同课同名但 workId 不同 = 老师布置的多份不同作业（实测有 4 份
            # 同名「期末实验作业」），不能按标题折叠成一条。只有双方 workId
            # 一致或其中一方未知时才按老规则视为同一任务。
            incoming_wid = _work_id_of(task)
            dup = None
            for cand in candidates:
                cand_wid = _work_id_from_raw(cand.provider_item_id, cand.raw_json)
                if incoming_wid and cand_wid and incoming_wid != cand_wid:
                    continue
                dup = cand
                break
            if dup is not None:
                weak = ("examlist:", "mwork:", "work:")  # 弱源：无发布信息的数据源
                i_am_weak = task.provider_item_id.startswith(weak)
                dup_is_weak = dup.provider_item_id.startswith(weak)
                if i_am_weak or not dup_is_weak:
                    st.status = "superseded"
                    # 幸存者才是用户在待办里看到的那条：同步刷新它的最近可见时间，
                    # 否则首页「最近同步」会被刚拉到的弱源淹没，看起来像作业消失了
                    dup.last_seen_at = utcnow()
                    # 映射迁移：弱源已建 To Do 而强源没有时，把映射转移给强源
                    # （同一真实任务换了数据源描述，不丢待办、不重复建）
                    my_mapping = self.db.execute(select(TodoTask).where(
                        TodoTask.source_task_id == st.id)).scalar_one_or_none()
                    dup_mapping = self.db.execute(select(TodoTask).where(
                        TodoTask.source_task_id == dup.id)).scalar_one_or_none()
                    if my_mapping is not None and dup_mapping is None:
                        my_mapping.source_task_id = dup.id
                        my_mapping.last_synced_hash = dup.content_hash
                        dup.status = "synced"
                        log.info("映射迁移：%s → 通知源", st.title)
                    # V1.4.1 直达链接转移：弱源让位时把「学习通直达 URL」带给
                    # 幸存者。V1.5.8 扩展：旧逻辑只认带 enc 的作业链接，考试
                    # examnotes / 通知详情链接全被丢掉，考试任务因此永远点不开。
                    if task.url and st.status == "superseded":
                        try:
                            dj = json.loads(dup.raw_json or "{}")
                        except ValueError:
                            dj = {}
                        old_url = dj.get("url") or ""
                        if _direct_url_rank(task.url) > _direct_url_rank(old_url):
                            dj["url"] = task.url
                            dup.raw_json = json.dumps(dj, ensure_ascii=False)
                            try:
                                dup.content_hash = content_hash(
                                    CanonicalTask.model_validate(dj))
                            except Exception:  # noqa: BLE001  补链接不因校验失败卡住
                                pass
                            log.info("直达链接转移：%s → %s",
                                     task.title, dup.provider_item_id[:16])
                    self.db.commit()
                    return SyncResult("skipped", st.id,
                                      f"与既有任务重复（{dup.provider_item_id[:24]}）")
                dup.status = "superseded"   # 对方是弱源，让对方让位
                self.db.commit()

        mapping = self.db.execute(
            select(TodoTask).where(TodoTask.source_task_id == st.id)).scalar_one_or_none()

        # 已截止过滤（先筛再上待办）：过期任务不新建；已建的自动完成。
        # 考试/测验用考试结束时间判断（开考后窗口未关不算过期）。
        # 手动任务豁免：用户想加就加（补记录场景），不自动拦截/完成。
        _eff_due = task.exam_end_at if (
            task.item_type in ("exam", "quiz") and task.exam_end_at) else task.due_at
        if task.provider == "manual":
            _eff_due = None
        if _eff_due is not None:
            _due = _eff_due.astimezone(UTC).replace(tzinfo=None) \
                if _eff_due.tzinfo else _eff_due
            if _due < utcnow():
                if mapping is not None and self.graph is not None \
                        and mapping.remote_status == "active":
                    try:
                        self.graph.update_task(mapping.ms_list_id, mapping.ms_task_id,
                                               {"status": "completed", "isReminderOn": False})
                        mapping.remote_status = "completed"
                    except GraphError:
                        pass  # 下轮对账再补
                st.status = "ended"
                self.db.commit()
                return SyncResult("skipped", st.id,
                                  "已截止" + ("，待办自动完成" if mapping else "，不建待办"))

        if self.graph is None:
            st.status = "recorded"
            self.db.commit()
            return SyncResult("recorded", st.id, "仅入库（未连接 To Do）")
        if task.raw_payload.get("viewed") and task.item_type == "notice":
            st.status = "viewed"  # 已读通知：静默（不建待办、不进默认列表）
            self.db.commit()
            return SyncResult("skipped", st.id, "已读通知，静默")
        if not allow_sync:
            st.status = "course_disabled"
            self.db.commit()
            return SyncResult("skipped", st.id, "课程同步已关闭")
        if task.item_type == "notice":
            st.status = "ignored"
            self.db.commit()
            return SyncResult("skipped", st.id, "普通公告不进待办")

        try:
            if mapping is None:
                return self._create(st, course_row.name, task)
            return self._update(st, mapping, course_row.name, task)
        except GraphError as e:
            if e.status == 404:  # 列表/任务对端消失 → 清缓存，下轮重建关联
                self.invalidate_list_cache()
            self._record(st.id, "update" if mapping else "create", "failed",
                         f"{st.id}:fail:{content_hash(task)}", error=str(e))
            self.db.commit()
            return SyncResult("error", st.id, str(e))
        except Exception as e:  # AuthError/网络
            self._record(st.id, "update" if mapping else "create", "failed",
                         f"{st.id}:fail:{content_hash(task)}", error=str(e))
            self.db.commit()
            return SyncResult("error", st.id, str(e))

    # ---------------- 人工确认队列 ----------------

    def apply_manual(self, st_id: int, item_type: str | None = None,
                     title: str | None = None, due_at_iso: str | None = None,
                     importance: str | None = None) -> SyncResult:
        """人工确认一条 manual_required 任务：原地改写并推送 To Do。

        时间字符串按北京时间解析（与 AI/用户输入习惯一致），确定性转换。
        """
        st = self.db.get(SourceTask, st_id)
        if st is None:
            return SyncResult("error", st_id, "任务不存在")
        if st.status not in ("manual_required", "ignored", "parse_failed"):
            return SyncResult("error", st_id, f"状态 {st.status} 不可人工确认")
        course_row = self.db.get(Course, st.course_id)

        from datetime import datetime

        from app.providers.chaoxing.mapper import BJ
        due_at = None
        if due_at_iso:
            t = due_at_iso.strip().replace(" ", "T")
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
                try:
                    naive = datetime.strptime(t, fmt)
                    due_at = naive.replace(tzinfo=BJ).astimezone(UTC)
                    break
                except ValueError:
                    continue

        old = {}
        try:
            old = json.loads(st.raw_json)
        except (json.JSONDecodeError, TypeError):
            pass
        task = CanonicalTask(
            provider=st.provider,
            provider_course_id=old.get("provider_course_id", ""),
            clazz_id=old.get("clazz_id", ""),
            item_type=item_type or st.item_type,          # type: ignore[arg-type]
            provider_item_id=st.provider_item_id,
            title=title or st.title,
            description=old.get("description"),
            url=old.get("url"),
            due_at=due_at,
            importance=importance or ("high" if item_type == "exam" else "normal"),  # type: ignore[arg-type]
            raw_payload=old.get("raw_payload", {}))
        st.item_type = task.item_type
        st.title = task.title
        st.content_hash = content_hash(task)
        st.status = "queued"
        # 人工确认 = 该任务此刻重新活跃：bump 时间戳，否则老任务的 last_seen_at
        # 还停在几天前发现时，主页「最近同步」按时间排序永远轮不到它
        st.last_seen_at = utcnow()
        st.last_changed_at = utcnow()
        self.db.commit()
        try:
            return self._create(st, course_row.name, task)
        except GraphError as e:
            if e.status == 404:
                self.invalidate_list_cache()
            self._record(st.id, "create", "failed",
                         f"{st.id}:fail:{st.content_hash}", error=str(e))
            self.db.commit()
            return SyncResult("error", st.id, str(e))

    def reject_manual(self, st_id: int) -> SyncResult:
        st = self.db.get(SourceTask, st_id)
        if st is None:
            return SyncResult("error", st_id, "任务不存在")
        st.status = "ignored"
        self.db.commit()
        return SyncResult("skipped", st_id, "已人工驳回")

    # ---------------- 撤回 / 自然结束 ----------------

    def handle_withdrawn(self, st: SourceTask, strategy: str) -> SyncResult:
        """老师撤回任务 → 按策略处理 To Do 端（默认标记完成并加 [已撤回] 标注）。"""
        course = self.db.get(Course, st.course_id)
        mapping = self.db.execute(select(TodoTask).where(
            TodoTask.source_task_id == st.id)).scalar_one_or_none()
        detail = "无映射，仅改状态"
        if mapping is not None and self.graph is not None:
            try:
                if strategy == "delete_todo":
                    self.graph.delete_task(mapping.ms_list_id, mapping.ms_task_id)
                    mapping.remote_status, detail = "deleted", "已删除 To Do 任务"
                elif strategy != "keep":
                    title = f"{PREFIX.get(st.item_type, '')}{course.name}：{st.title} [已撤回]"
                    self.graph.update_task(mapping.ms_list_id, mapping.ms_task_id, {
                        "title": title[:255], "status": "completed",
                        "isReminderOn": False})
                    mapping.remote_status, detail = "completed", "已标记完成 [已撤回]"
                else:
                    detail = "策略=保留不动"
                mapping.status = "withdrawn"
            except GraphError as e:
                self._record(st.id, "delete" if strategy == "delete_todo" else "complete",
                             "failed", f"{st.id}:withdrawn", error=str(e))
                self.db.commit()
                return SyncResult("error", st.id, str(e))
        if mapping is not None:
            self._record(st.id, "complete" if strategy != "delete_todo" else "delete",
                         "success", f"{st.id}:withdrawn")
        st.status = "withdrawn"
        self.db.commit()
        log.info("withdrawn: %s（%s）", st.title, detail)
        return SyncResult("skipped", st.id, f"任务撤回：{detail}")

    def close_ended(self, st: SourceTask) -> SyncResult:
        """考试/测验自然结束（时间已过且从列表消失）→ 静默标记完成，不加撤回标注。"""
        mapping = self.db.execute(select(TodoTask).where(
            TodoTask.source_task_id == st.id)).scalar_one_or_none()
        if mapping is not None and self.graph is not None:
            try:
                if mapping.remote_status == "active":
                    self.graph.update_task(mapping.ms_list_id, mapping.ms_task_id,
                                           {"status": "completed", "isReminderOn": False})
                mapping.remote_status = "completed"
            except GraphError as e:
                return SyncResult("error", st.id, str(e))
        st.status = "ended"
        self.db.commit()
        return SyncResult("skipped", st.id, "已结束，标记完成")

    def reopen(self, st: SourceTask) -> SyncResult:
        """撤销完成（取消勾选）：任务回到进行中，远端待办重新激活，提醒标记清除。"""
        if st.status not in ("submitted", "ended"):
            return SyncResult("error", st.id, f"状态 {st.status} 不可恢复")
        mapping = self.db.execute(select(TodoTask).where(
            TodoTask.source_task_id == st.id)).scalar_one_or_none()
        if mapping is not None and self.graph is not None \
                and mapping.remote_status == "completed":
            try:
                patch = {"status": "notStarted"}
                try:
                    data = json.loads(st.raw_json or "{}")
                    due = data.get("due_at")
                    if due:
                        from datetime import datetime as _dt
                        d = _dt.fromisoformat(due)
                        if d.tzinfo is None:
                            d = d.replace(tzinfo=UTC)
                        if d > _dt.now(UTC):  # 截止仍在未来 → 重设提醒
                            patch["reminderDateTime"] = _dtz(d - timedelta(hours=24))
                            patch["isReminderOn"] = True
                except (ValueError, KeyError):
                    pass
                self.graph.update_task(mapping.ms_list_id, mapping.ms_task_id, patch)
                mapping.remote_status = "active"
            except GraphError as e:
                return SyncResult("error", st.id, str(e))
        st.status = "synced"
        # 清除已触发的提醒标记，恢复后可再次提醒；
        # 同时清重复任务的轮次 marker——撤销完成后再次完成会重新生成下一轮
        for row in self.db.scalars(select(UserSetting).where(
                UserSetting.key.like(f"rm:{st.id}:%"))).all():
            self.db.delete(row)
        rc = self.db.get(UserSetting, f"rc:{st.id}")
        if rc is not None:
            self.db.delete(rc)
        self.db.commit()
        log.info("reopened: %s（回到进行中）", st.title)
        return SyncResult("updated", st.id, "已恢复为进行中")

    def mark_submitted(self, st: SourceTask) -> SyncResult:
        """任务在源端已提交（FR-3.11）→ To Do 待办自动打勾完成（不加任何标注）。"""
        if st.status == "submitted":
            return SyncResult("skipped", st.id, "已是提交状态")
        mapping = self.db.execute(select(TodoTask).where(
            TodoTask.source_task_id == st.id)).scalar_one_or_none()
        if mapping is not None and self.graph is not None:
            try:
                if mapping.remote_status == "active":
                    self.graph.update_task(mapping.ms_list_id, mapping.ms_task_id,
                                           {"status": "completed", "isReminderOn": False})
                mapping.remote_status = "completed"
            except GraphError as e:
                return SyncResult("error", st.id, str(e))
        st.status = "submitted"
        self.db.commit()
        log.info("submitted: %s（待办自动完成）", st.title)
        return SyncResult("skipped", st.id, "已提交，待办自动完成")

    def _submitted_broadcast(self, st: SourceTask, task: CanonicalTask,
                             course_name: str) -> SyncResult:
        """「已提交」广播（V1.2.7）：标记自己 + 课程名族下的同名孪生。

        场景：同一份作业/考试在库里常有多个孪生行——
          · 双课程行（「高等数学(1)」vs「2026级高等数学（1）过程考核」）
          · 双数据源（通知源 hex 行 vs 列表源 examlist:/work: 行）
          · 类型还不一定一致（通知判 exam、考试列表判 quiz 的章测）
        只标来源行自己一条，界面上挂着的幸存者永远不动——用户报的
        「3-1、3-4 都提交了怎么还在」「第三章章测还在」就是它。

        匹配：同名 + 类型∈(作业/考试/测验) + 课程名族相同。
        家族锚点：st 的课程名 + raw_payload.courseName（作业列表行内嵌）。
        锚点全空（考试列表挂在「通知中心」伪课程、无课程名）时，若
        未匹配的活跃同名任务只涉及一个课程族 → 唯一族兜底（防同名
        跨课误伤：线代也有「第三章章测」时就不猜了）。手动任务豁免。
        """
        self.mark_submitted(st)
        siblings = self.db.scalars(select(SourceTask).where(
            SourceTask.title == task.title,
            SourceTask.item_type.in_(["homework", "exam", "quiz"]),
            SourceTask.id != st.id,
            SourceTask.provider != "manual",
            SourceTask.status.in_(("synced", "queued", "recorded", "retry_exhausted",
                                   "manual_required", "parse_failed", "discovered")),
        )).all()
        anchors = [course_name]
        cn = str((task.raw_payload or {}).get("courseName") or "").strip()
        if cn:
            anchors.append(cn)
        anchored = any(a and "通知中心" not in a for a in anchors)
        incoming_wid = _work_id_of(task)
        n = 0
        unmatched: list[tuple[SourceTask, str]] = []
        for sib in siblings:
            # 同名但我交的是另一份作业（不同 workId）→ 不要连坐
            sib_wid = _work_id_from_raw(sib.provider_item_id, sib.raw_json)
            if incoming_wid and sib_wid and incoming_wid != sib_wid:
                continue
            c = self.db.get(Course, sib.course_id)
            if c is None:
                continue
            if anchored:
                if any(course_family(c.name, a) for a in anchors):
                    self.mark_submitted(sib)
                    n += 1
                continue
            unmatched.append((sib, c.name))  # 无锚点：先收集待兜底
        if not anchored and unmatched:
            fams = {_norm_course_family(name) for _, name in unmatched}
            if len(fams) == 1:  # 唯一族才兜底，两个不同课程都有同名 → 不猜
                for sib, _ in unmatched:
                    self.mark_submitted(sib)
                    n += 1
        if n:
            log.info("submitted 广播：%s 联动 %d 条同族孪生", task.title, n)
        return SyncResult("skipped", st.id,
                          f"已提交，待办自动完成（联动 {n} 条同名任务）" if n
                          else "已提交，待办自动完成")

    # ---------------- 失败重试 ----------------

    def retry_failed(self) -> dict:
        """重试到期的失败记录：从 raw_json 重建任务走 push 路径（幂等安全）。"""
        stats = {"retried": 0, "resolved": 0, "exhausted": 0}
        now = utcnow()
        from datetime import timedelta
        recs = self.db.scalars(select(SyncRecord).where(
            SyncRecord.status == "failed",
            SyncRecord.next_retry_at.is_not(None),
            SyncRecord.next_retry_at <= now)).all()
        for rec in recs:
            st = self.db.get(SourceTask, rec.source_task_id)
            if st is None or st.status in ("ignored", "superseded", "withdrawn",
                                           "ended", "manual_required",
                                           "course_disabled", "retry_exhausted"):
                rec.status, rec.next_retry_at = "resolved", None
                self.db.commit()
                continue
            try:
                data = json.loads(st.raw_json) if st.raw_json else {}
                task = CanonicalTask.model_validate(data)
            except Exception:
                rec.status, rec.next_retry_at = "resolved", None
                self.db.commit()
                continue
            course_row = self.db.get(Course, st.course_id)
            if course_row is None:
                rec.status, rec.next_retry_at = "resolved", None
                self.db.commit()
                continue
            course = CanonicalCourse(
                provider=course_row.provider,
                provider_course_id=course_row.provider_course_id,
                clazz_id=course_row.clazz_id, name=course_row.name,
                teacher=course_row.teacher)
            stats["retried"] += 1
            r = self.push(course, task)
            if r.action == "error":
                # push 失败路径已在 _record 中 attempt+=1；安排下次退避或转人工
                rec.next_retry_at = None
                if rec.attempt > len(RETRY_BACKOFF_MIN):
                    st.status = "retry_exhausted"
                    stats["exhausted"] += 1
                    log.error("重试超限转人工: %s", st.title)
                else:
                    rec.next_retry_at = utcnow() + timedelta(
                        minutes=RETRY_BACKOFF_MIN[min(rec.attempt - 1,
                                                      len(RETRY_BACKOFF_MIN) - 1)])
            else:
                rec.status, rec.next_retry_at = "resolved", None
                if st.status == "synced":
                    stats["resolved"] += 1
            self.db.commit()
        return stats

    # ---------------- 对端对账 ----------------

    def reconcile(self, mode: str = "delta") -> dict:
        """与 To Do 对账：发现对端删除/完成 → 更新映射状态，尊重用户操作（不复活）。

        mode=delta 用 Graph delta query（增量）；mode=full 全量拉取比对（每日兜底）。
        """
        stats = {"checked": 0, "deleted": 0, "completed": 0}
        if self.graph is None:
            return stats
        list_id = self.list_id
        if mode == "delta":
            link_row = self.db.get(UserSetting, "ms_delta_link")
            items, new_link = self.graph.tasks_delta(
                list_id, link_row.value if link_row else None)
            if new_link:
                self.db.merge(UserSetting(key="ms_delta_link", value=new_link,
                                          updated_at=utcnow()))
        else:
            items = self.graph.list_tasks(list_id)
        stats["checked"] = len(items)
        by_remote = {}
        for it in items:
            if "@removed" in it:
                by_remote[it["id"]] = "deleted"
            elif it.get("status") == "completed":
                by_remote[it["id"]] = "completed"
            else:
                by_remote[it["id"]] = "active"
        for m in self.db.scalars(select(TodoTask).where(
                TodoTask.ms_list_id == list_id,
                TodoTask.remote_status == "active")).all():
            state = by_remote.get(m.ms_task_id)
            if state in ("deleted", "completed"):
                m.remote_status = state
                m.status = "orphaned" if state == "deleted" else m.status
                # 状态联动（修「已完成仍在首页挂着」）：对端已完成的任务，
                # 本地状态同步为 submitted——首页/待办统计随即不再计入
                if state == "completed":
                    st_r = self.db.get(SourceTask, m.source_task_id)
                    if st_r is not None and st_r.status in ("synced", "recorded"):
                        st_r.status = "submitted"
                stats[state] += 1
                log.info("对账：%s 在对端被%s（尊重用户操作）",
                         m.ms_task_id[:16], "删除" if state == "deleted" else "完成")
        # full 模式额外检查：映射声称存在但全量列表里没有 → 视为已删除
        if mode == "full":
            for m in self.db.scalars(select(TodoTask).where(
                    TodoTask.ms_list_id == list_id,
                    TodoTask.remote_status == "active")).all():
                if m.ms_task_id not in by_remote:
                    m.remote_status, m.status = "deleted", "orphaned"
                    stats["deleted"] += 1
        self.db.commit()
        return stats

    # ---------------- 内部 ----------------

    def upsert_course(self, c: CanonicalCourse) -> Course:
        row = self.db.execute(select(Course).where(
            Course.provider == c.provider,
            Course.provider_course_id == c.provider_course_id,
            Course.clazz_id == c.clazz_id)).scalar_one_or_none()
        if row is None:
            row = Course(provider=c.provider, provider_course_id=c.provider_course_id,
                         clazz_id=c.clazz_id, name=c.name, teacher=c.teacher, term=c.term)
            self.db.add(row)
            self.db.flush()
        else:
            row.name, row.teacher = c.name, c.teacher
            row.last_seen_at = utcnow()
        self.db.commit()
        return row

    def _upsert_source_task(self, course_id: int, t: CanonicalTask) -> SourceTask:
        h = content_hash(t)
        # provider_item_id 是全局任务身份（如通知 idCode 全局唯一）：先全局查重，
        # 命中则沿用旧行——避免课程解析漂移（同名课程歧义）导致同一任务分裂。
        # 历史数据可能存在多行（漂移遗留），优先取活跃行、再取最早行。
        row = self.db.scalars(select(SourceTask).where(
            SourceTask.provider == t.provider,
            SourceTask.item_type == t.item_type,
            SourceTask.provider_item_id == t.provider_item_id,
            SourceTask.status != "superseded").order_by(SourceTask.id).limit(1)).first()
        if row is None:
            row = self.db.scalars(select(SourceTask).where(
                SourceTask.provider == t.provider,
                SourceTask.item_type == t.item_type,
                SourceTask.provider_item_id == t.provider_item_id)
                .order_by(SourceTask.id).limit(1)).first()
        if row is None:
            row = SourceTask(
                provider=t.provider, course_id=course_id, item_type=t.item_type,
                provider_item_id=t.provider_item_id, title=t.title,
                raw_json=json.dumps(t.model_dump(mode="json"), ensure_ascii=False),
                content_hash=h, status="discovered")
            self.db.add(row)
        else:
            row.last_seen_at = utcnow()
            if row.content_hash != h:
                row.content_hash = h
                row.last_changed_at = utcnow()
            row.title = t.title
            row.raw_json = json.dumps(t.model_dump(mode="json"), ensure_ascii=False)
        self.db.commit()
        return row

    def _idempotent(self, key: str) -> SyncRecord | None:
        """已存在同 key 的成功记录 → 直接跳过（幂等）。"""
        rec = self.db.execute(select(SyncRecord).where(
            SyncRecord.idempotency_key == key)).scalar_one_or_none()
        return rec if rec and rec.status == "success" else None

    def _create(self, st: SourceTask, course_name: str, t: CanonicalTask) -> SyncResult:
        key = f"{st.id}:create"
        if self._idempotent(key):
            return SyncResult("skipped", st.id, "已创建过（幂等命中）")
        remote = self.graph.create_task(self.list_id, build_payload(t, course_name))
        self.db.add(TodoTask(source_task_id=st.id, ms_list_id=self.list_id,
                             ms_task_id=remote["id"], last_synced_hash=st.content_hash))
        self._record(st.id, "create", "success", key, etag=remote.get("@odata.etag", ""))
        st.status = "synced"
        self.db.commit()
        log.info("created todo task: %s → %s", st.title, remote["id"])
        # 新任务到手：播放音效 + 系统通知（所有创建路径统一经过此处）
        try:
            from app.sync.reminders import play_asset, toast
            play_asset("new_task.mp3", "ssNew")
            due_txt = ""
            if t.due_at:
                due_txt = f"\n截止：{t.due_at.astimezone():%m-%d %H:%M}（本地时间）"
            toast(f"🎉 新任务：{st.title[:32]}",
                  f"{course_name}{due_txt}")
        except Exception:  # noqa: BLE001  通知失败不影响同步
            pass
        return SyncResult("created", st.id, remote["id"])

    def _update(self, st: SourceTask, mapping: TodoTask, course_name: str,
                t: CanonicalTask) -> SyncResult:
        if mapping.last_synced_hash == st.content_hash:
            if st.status not in ("synced",):  # 修正历史遗留（如 recorded）：
                st.status = "synced"          # 有映射+无变化 = 事实上的已同步
                self.db.commit()
            return SyncResult("skipped", st.id, "无变化")
        key = f"{st.id}:update:{st.content_hash}"
        if self._idempotent(key):
            return SyncResult("skipped", st.id, "该变更已同步（幂等命中）")
        remote = self.graph.update_task(self.list_id, mapping.ms_task_id,
                                        build_payload(t, course_name))
        mapping.last_synced_hash = st.content_hash
        mapping.last_synced_at = utcnow()
        self._record(st.id, "update", "success", key, etag=remote.get("@odata.etag", ""))
        st.status = "synced"
        self.db.commit()
        log.info("updated todo task: %s", st.title)
        return SyncResult("updated", st.id, mapping.ms_task_id)

    def _record(self, source_task_id: int, action: str, status: str, key: str,
                error: str = "", etag: str = "") -> None:
        from datetime import timedelta
        existing = self.db.execute(select(SyncRecord).where(
            SyncRecord.idempotency_key == key)).scalar_one_or_none()
        if existing:
            existing.status, existing.error = status, error
            existing.attempt += 1
            rec = existing
        else:
            rec = SyncRecord(source_task_id=source_task_id, action=action,
                             status=status, idempotency_key=key,
                             error=error, graph_etag=etag, attempt=1)
            self.db.add(rec)
        if status == "failed":  # 退避：首次失败 1 分钟后可重试
            rec.next_retry_at = utcnow() + timedelta(minutes=RETRY_BACKOFF_MIN[0])
