"""轮询管线：Provider 采集 → 课程关联 → 引擎同步。

单轮流程（稳态请求预算 ≈ 探活1 + 课程1 + 通知1~2 + 考试1 ≈ 5 次）：
  ① 会话探活（失败→login_expired，绝不自动重登）
  ② 课程列表 upsert（含 sync_enabled 保留）
  ③ 通知（作业/考试发布事件，事实主源）→ 逐条解析关联课程 → push
  ④ 考试列表（全量对账，哈希去重）→ push
"""
from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Course, ParseRecord, SourceTask, UserSetting, utcnow
from app.providers.base import AntiSpiderError, LoginExpiredError
from app.providers.chaoxing import ChaoxingProvider
from app.providers.chaoxing.client import ChaoxingHTTP
from app.providers.chaoxing.homework_progress import refresh_homework_progress
from app.schemas.canonical import CanonicalCourse, CanonicalTask
from app.sync import progress as prog
from app.sync.engine import SyncEngine, _direct_url_rank, content_hash
from app.sync.graph_client import GraphClient

log = logging.getLogger("sync.pipeline")


def _norm_title(t: str) -> str:
    """跨源匹配归一化：去空白 + 全角括号/冒号转半角（'3-2作业' vs '3-2 作业'、
    '高等数学（1）' vs '高等数学(1)'）。"""
    s = "".join(str(t).split())
    return s.translate(str.maketrans("（）：，", "():,"))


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
        n = _norm_title(name)
        exact = next((c for c in course_list if _norm_title(c.name) == n), None)
        if exact:
            matched = exact
        else:
            partial = next((c for c in course_list
                            if n in _norm_title(c.name)
                            or _norm_title(c.name) in n), None)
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


def enrich_notice(task: CanonicalTask, llm, settings: Settings):
    """老师手写通知 → AI 分析 → 就地转化（accepted）或标记人工确认。

    返回 (task, analysis|None, verdict|None)。AI 失败/未启用 → 原样返回。
    独立成函数便于离线测试（FakeLLM）。
    """
    sender = str(task.raw_payload.get("sender", ""))
    if task.item_type != "notice" or sender == "学习通知":
        return task, None, None      # 系统通知走模板规则，非通知类不处理
    from datetime import date

    from app.parser.llm import NoticeAnalysis
    from app.parser.validate import TASK_WORTHY, validate_analysis

    a: NoticeAnalysis | None = llm.analyze_notice(
        course=str(task.raw_payload.get("courseName", "")),
        sender=sender,
        title=str(task.raw_payload.get("title", "")),
        content=str(task.raw_payload.get("content", "")),
        today=date.today())
    if a is None:
        return task, None, None
    v = validate_analysis(a, task.publish_at, settings.confidence_threshold)
    if a.classification in TASK_WORTHY and v.result == "accepted":
        task.item_type = a.classification            # type: ignore[assignment]
        task.title = (a.title or task.title)[:60]
        task.description = a.description or task.description
        if v.due_at:
            task.due_at = v.due_at
        task.importance = "high" if a.classification == "exam" else "normal"
    return task, a, v


# AI 调用节流：同一条通知失败后冷却 6 小时再试，超过 7 天的旧通知不再分析。
# 实测（2026-11-28）：不节流时每轮都对同一批旧通知重新请求 LLM，
# 网关 502 时一条通知串行重试两次 = 20 秒纯等待，整轮采集被拖到 40~60 秒。
AI_ATTEMPT_KEY = "ai_attempts"
AI_COOLDOWN = timedelta(hours=6)
AI_MAX_AGE = timedelta(days=7)


def _ai_key(t) -> str:
    return t.provider_item_id or f"{t.title}|{t.publish_at}"


def _load_ai_attempts(db: Session) -> dict[str, str]:
    row = db.get(UserSetting, AI_ATTEMPT_KEY)
    if row is None or not row.value:
        return {}
    try:
        attempts = json.loads(row.value)
    except (ValueError, TypeError):
        return {}
    cutoff = datetime.now(UTC) - AI_MAX_AGE
    kept = {}
    for k, v in attempts.items():
        try:
            ts = datetime.fromisoformat(v)
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=UTC)
        except (ValueError, TypeError):
            continue
        if ts >= cutoff:
            kept[k] = v
    return kept


def _save_ai_attempts(db: Session, attempts: dict[str, str]) -> None:
    db.merge(UserSetting(key=AI_ATTEMPT_KEY, value=json.dumps(attempts),
                         updated_at=utcnow()))
    db.commit()


def exam_pending_whitelist(db: Session, engine, all_tasks: list[CanonicalTask]) -> int:
    """考试未交白名单（V1.2.7，用户规则）：开考后、窗口未结束的考试型任务
    若不在考试列表的任何一行 → 已交卷。

    背景（2026-11-15 第三章章测案例）：交卷且批阅完的考试会从门户所有
    视图出列（未交/已完成/全部都不含），「窗口内却不在列表」只剩「已交」
    一种解释。刚发布未开考的通知源考试不处理（门户可能还没上架）；
    窗口已过的交给过期传播。返回标记条数。
    """
    from datetime import datetime as _dt
    from json import loads as _loads
    examlist_titles = {_norm_title(t.title) for t in all_tasks
                       if t.provider_item_id.startswith("examlist:")}
    now = _dt.now(UTC)

    def _iso(v):
        try:
            d = _dt.fromisoformat(v)
            return d if d.tzinfo else d.replace(tzinfo=UTC)
        except (ValueError, TypeError):
            return None

    n = 0
    for st in db.scalars(select(SourceTask).where(
            SourceTask.provider == "chaoxing",
            SourceTask.status.in_(["synced", "recorded"]),
            SourceTask.item_type.in_(["exam", "quiz"]))).all():
        if _norm_title(st.title) in examlist_titles:
            continue
        try:
            data = _loads(st.raw_json or "{}")
        except ValueError:
            continue
        start = _iso(data.get("exam_start_at"))
        end = _iso(data.get("exam_end_at") or data.get("due_at"))
        if start is None or end is None or not (start <= now < end):
            continue  # 未开考（门户可能没上架）/ 已结束（过期传播管）
        engine.mark_submitted(st)
        n += 1
        log.info("[skipped] 未交白名单：%s 已提交，待办自动完成（窗口内不在未交列表）",
                 st.title)
    return n


def retire_legacy_mwork(db: Session, engine) -> int:
    """清退旧手机作业源（mwork:）的僵尸行（V1.4.2）。

    stu-work 源已被 all-task（work:）取代，存量 mwork: 行永远不会再被推送：
    它们不进任何去重/提交检测，挂着 synced 状态与真任务重复显示、且没链接。
    规则：同课程名族存在同名孪生 → 让位（映射按需迁移给孪生，否则完成待办）；
    独行（无孪生）保留不动（作为静态待办仍有意义）。返回清退数。
    """
    from app.models import TodoTask
    from app.sync.engine import course_family
    n = 0
    for st in db.scalars(select(SourceTask).where(
            SourceTask.provider == "chaoxing",
            SourceTask.provider_item_id.like("mwork:%"),
            SourceTask.status.in_(["synced", "recorded", "queued",
                                   "retry_exhausted"]))).all():
        twins = [x for x in db.scalars(select(SourceTask).where(
            SourceTask.title == st.title,
            SourceTask.item_type == st.item_type,
            SourceTask.status != "superseded",
            ~SourceTask.provider_item_id.like("mwork:%"),
            SourceTask.id != st.id)).all()
            if (lambda c: c is not None and course_family(
                c.name, (db.get(Course, st.course_id).name
                         if db.get(Course, st.course_id) else "")))(db.get(Course, x.course_id))]
        if not twins:
            continue
        winner = twins[0]
        my_map = db.execute(select(TodoTask).where(
            TodoTask.source_task_id == st.id)).scalar_one_or_none()
        win_map = db.execute(select(TodoTask).where(
            TodoTask.source_task_id == winner.id)).scalar_one_or_none()
        if my_map is not None and win_map is None:
            my_map.source_task_id = winner.id
            my_map.last_synced_hash = winner.content_hash
            log.info("[清退] 映射迁移：%s → %s", st.title, winner.provider_item_id[:16])
        elif my_map is not None and engine is not None:
            engine.close_ended(st)   # 双映射：把这行的重复待办静默完成
        st.status = "superseded"
        db.commit()
        n += 1
        log.info("[清退] 旧源僵尸行让位：%s（%s）", st.title, st.provider_item_id[:14])
    return n


def propagate_task_urls(db: Session, all_tasks: list[CanonicalTask],
                        course_list) -> int:
    """直达链接向同族孪生传播（V1.4.2）：带 url 的采集项把链接补给
    同名同族、仍活跃但没有链接的行（通知源几乎都带不了链接）。返回补链数。
    """
    import json

    from app.sync.engine import course_family
    n = 0
    for t in all_tasks:
        if not t.url or t.item_type != "homework":
            continue
        c, _ = resolve_course(db, course_list, t)
        anchor_name = getattr(c, "name", "") or ""
        if not anchor_name:
            continue
        for st in db.scalars(select(SourceTask).where(
                SourceTask.title == t.title,
                SourceTask.item_type == "homework",
                SourceTask.status.in_(["synced", "recorded"]))).all():
            try:
                dj = json.loads(st.raw_json or "{}")
            except ValueError:
                continue
            # 已有带 enc 的链接才跳过；缺 enc 的旧「稳定链接」是坏的（无权限），升级
            if dj.get("url") and "enc=" in dj["url"]:
                continue
            sc = db.get(Course, st.course_id)
            if sc is None or not course_family(sc.name, anchor_name):
                continue
            dj["url"] = t.url
            st.raw_json = json.dumps(dj, ensure_ascii=False)
            db.commit()
            n += 1
            log.info("[补链] %s ← 作业列表直达链接", st.title)
    return n


def backfill_exam_urls(db: Session, all_tasks: list[CanonicalTask],
                       course_list) -> int:
    """V1.5.8：把本轮采到的考试/测验链接回填给库里缺链接的活跃行。

    匹配顺序：provider_item_id 完全相同（examlist 身份稳定）→ 同标题且同课程族
    （通知源 twin，id 不同但指同一场考试）。只升级链接质量，不把 examnotes
    降级成通知详情。返回补链条数。
    """
    from app.sync.engine import course_family

    fresh = [t for t in all_tasks
             if t.url and t.item_type in ("exam", "quiz")]
    by_id = {t.provider_item_id: t for t in fresh}
    if not fresh:
        return 0
    n = 0
    for st in db.scalars(select(SourceTask).where(
            SourceTask.provider == "chaoxing",
            SourceTask.item_type.in_(["exam", "quiz"]),
            SourceTask.status.in_(["synced", "recorded"]))).all():
        try:
            dj = json.loads(st.raw_json or "{}")
        except ValueError:
            continue
        old_url = dj.get("url") or ""
        donor = by_id.get(st.provider_item_id)
        if donor is None:
            sc = db.get(Course, st.course_id)
            for cand in fresh:
                if cand.title != st.title:
                    continue
                c, _ = resolve_course(db, course_list, cand)
                anchor = getattr(c, "name", "")
                if (not anchor or sc is None
                        or course_family(sc.name, anchor)
                        or sc.provider_course_id.startswith("_")):
                    donor = cand
                    break
        if donor is None or _direct_url_rank(donor.url) <= _direct_url_rank(old_url):
            continue
        dj["url"] = donor.url
        st.raw_json = json.dumps(dj, ensure_ascii=False)
        try:
            st.content_hash = content_hash(CanonicalTask.model_validate(dj))
        except Exception:  # noqa: BLE001  补链不因载荷异常失败
            pass
        n += 1
        log.info("[补链] %s ← %s", st.title,
                 "考试列表 examnotes" if "examnotes" in donor.url else "通知详情")
    if n:
        db.commit()   # 必须落盘：后面若没有别的写操作，本轮补链会随会话结束丢失
    return n


def propagate_homework_progress(db: Session, all_tasks: list[CanonicalTask],
                                course_list) -> int:
    """把作业列表源的答题卡进度补给同族幸存者（V1.5.5）。

    同一作业常同时有通知源（强源，用户看到的那条）和 work: 作业列表源
    （弱源，被判重复后标 superseded）。进度只从作业页读到弱源行上，
    不传播的话首页那条强源待办永远没有进度条。
    """
    from app.sync.engine import course_family

    n = 0
    for t in all_tasks:
        if t.item_type != "homework":
            continue
        progress = (t.raw_payload or {}).get("progress")
        if not progress or not t.url or "workId=" not in t.url:
            continue
        c, _ = resolve_course(db, course_list, t)
        anchor_name = getattr(c, "name", "") or ""
        if not anchor_name:
            continue
        for st in db.scalars(select(SourceTask).where(
                SourceTask.title == t.title,
                SourceTask.item_type == "homework",
                SourceTask.status.in_(["synced", "recorded"]))).all():
            try:
                dj = json.loads(st.raw_json or "{}")
            except ValueError:
                continue
            rp = dj.get("raw_payload") or {}
            if rp.get("progress") == progress:
                continue
            sc = db.get(Course, st.course_id)
            if sc is None or not course_family(sc.name, anchor_name):
                continue
            rp["progress"] = progress
            dj["raw_payload"] = rp
            st.raw_json = json.dumps(dj, ensure_ascii=False)
            db.commit()
            n += 1
            log.info("[进度补链] %s ← 作业答题卡 %s/%s", st.title,
                     progress.get("answered"), progress.get("total"))
    return n


def poll_once(db: Session, settings: Settings, push_to_todo: bool = True,
              llm=None) -> dict:
    # 生效配置 = .env + 设置页覆盖（AI 开关/模型/频率等界面改动即刻作用）
    # 【通知处理规则 2026-11-08 用户裁定】
    #   ① 系统模板通知（学习通知）→ 确定性解析进任务（主力，不经 AI）
    #   ② 老师手写·未读 → AI 分类，「该进任务的进任务」（低置信进人工确认）
    #   ③ 老师手写·已读（isread=1，用户在学习通看过了）→ 一律静默（status=viewed，
    #      不建任务、不提醒、不在默认列表出现）——「已经看过的就不要再来了」
    from app.core.settings_service import effective_settings
    prog.start("连接学习通")
    settings = effective_settings(db, settings)
    provider = ChaoxingProvider(
        ChaoxingHTTP(min_interval=settings.http_min_interval))
    engine = SyncEngine(
        db, GraphClient(settings) if push_to_todo else None, settings.todo_list_name)
    if llm is None and settings.ai_enabled:
        from app.parser.llm import LLMClient
        candidate = LLMClient(settings)
        llm = candidate if candidate.available else None
    stats: dict = {"tasks": 0, "created": 0, "updated": 0, "skipped": 0,
                   "recorded": 0, "errors": 0, "requests": 0,
                   "ai_parsed": 0, "ai_manual": 0, "viewed": 0,
                   "timings_s": {}}
    timings = stats["timings_s"]
    try:
        t0 = time.time()
        if not provider.is_healthy():
            stats["error"] = "login_expired"
            prog.fail("学习通会话过期，请重新扫码", kind="login_expired")
            log.warning("学习通会话过期，本轮跳过（等待人工重新扫码）")
            return stats
        prog.update("读取课程列表")
        course_list = provider.fetch_courses()
        for c in course_list:
            engine.upsert_course(c)
        stats["courses"] = len(course_list)
        # 首次运行（库内无通知记录）回溯多页，避免漏掉更早的重要通知
        from sqlalchemy import func as _fn
        notice_rows = db.scalar(select(_fn.count()).select_from(SourceTask).where(
            SourceTask.provider == "chaoxing",
            SourceTask.item_type == "notice")) or 0
        pages = settings.notice_pages if notice_rows > 0 else 5
        stats["backfill"] = pages > 1
        prog.update("读取通知 / 消息 / 作业列表")
        from app.core.settings_service import read_overrides
        extra_ai_urls = str(read_overrides(db).get("ai_practice_urls") or "")
        all_tasks = provider.fetch_tasks(notice_pages=pages,
                                         extra_ai_urls=extra_ai_urls)
        stats["ai_practice"] = sum(1 for t in all_tasks
                                   if t.provider_item_id.startswith("aipractice:"))
        prog.update("识别 AI 实践作业", message=f"共 {len(all_tasks)} 条候选")
        # V1.5.5：作业答题卡进度（只读作业页右侧 answerSheet，考试/测验不读取）。
        # 10 分钟缓存，单条失败降级为旧值，不拖垮整轮采集。
        prog.update("刷新作业答题卡进度")
        stats["progress"] = refresh_homework_progress(db, provider.http, all_tasks)
        timings["fetch"] = round(time.time() - t0, 1)

        # ---- AI 预分析：只处理新通知；已分析过的、失败仍在冷却期内的、过期的都跳过 ----
        # 原先在下面的 push 循环里对每条手写通知同步调用 LLM——同一条通知每轮都会被
        # 重新分析，网关故障时整轮采集被拖到 40~60 秒。现在并发分析且按通知去重。
        flags = [(t.item_type == "notice"
                  and t.raw_payload.get("sender") not in ("学习通知", ""),
                  bool(t.raw_payload.get("viewed"))) for t in all_tasks]
        ai_results: dict[int, tuple] = {}
        stats["ai_skipped"] = 0
        if llm is not None:
            prog.update("AI 分析新通知")
            now_utc = datetime.now(UTC)
            analyzed = {row[0] for row in db.execute(select(
                SourceTask.provider_item_id).join(
                    ParseRecord, ParseRecord.source_task_id == SourceTask.id).where(
                        ParseRecord.verdict.in_(("accepted", "manual_required"))))}
            attempts = _load_ai_attempts(db)

            def _needs_ai(i: int) -> bool:
                t = all_tasks[i]
                if not flags[i][0] or flags[i][1]:
                    return False
                key = _ai_key(t)
                if key in analyzed:
                    return False                     # 已成功分析过，永不重复
                last = attempts.get(key)
                if last:
                    try:
                        ts = datetime.fromisoformat(last)
                        if ts.tzinfo is None:
                            ts = ts.replace(tzinfo=UTC)
                    except (ValueError, TypeError):
                        ts = None
                    if ts and now_utc - ts < AI_COOLDOWN:
                        return False                 # 上次失败，冷却中
                pub = t.publish_at
                if pub:
                    if pub.tzinfo is None:
                        pub = pub.replace(tzinfo=UTC)
                    if now_utc - pub > AI_MAX_AGE:
                        return False                 # 太旧，不再分析
                return True

            need = [i for i in range(len(all_tasks)) if _needs_ai(i)]
            stats["ai_skipped"] = sum(
                1 for i, (teacher, viewed) in enumerate(flags)
                if teacher and not viewed and i not in need)
            if need:
                t_ai = time.time()

                def _analyze(i: int):
                    _, a, v = enrich_notice(all_tasks[i], llm, settings)
                    return i, a, v

                # 并发上限 3：多条新通知不串行累加延迟，也不把网关打爆
                with ThreadPoolExecutor(max_workers=min(3, len(need))) as ex:
                    for i, a, v in ex.map(_analyze, need):
                        ai_results[i] = (a, v)
                        attempts[_ai_key(all_tasks[i])] = now_utc.isoformat()
                _save_ai_attempts(db, attempts)
                stats["ai_attempted"] = len(need)
                timings["ai"] = round(time.time() - t_ai, 1)

        t_process = time.time()
        prog.update("任务入库与同步", done=0, total=len(all_tasks))
        for idx, raw_task in enumerate(all_tasks):
            prog.update("任务入库与同步", done=idx + 1, total=len(all_tasks))
            task = raw_task
            teacher_handwritten, _viewed = flags[idx]
            analysis, verdict = ai_results.get(idx, (None, None))
            # 已读闸门：老师手写通知且用户已读 → 静默
            if teacher_handwritten and _viewed:
                course, enabled = resolve_course(db, course_list, task)
                r = engine.push(course, task, allow_sync=False)
                from app.models import SourceTask as _ST
                st = db.get(_ST, r.source_task_id)
                if st is not None and st.status in ("ignored", "recorded", "discovered"):
                    st.status = "viewed"
                stats["tasks"] += 1
                stats["viewed"] += 1
                stats[r.action] = stats.get(r.action, 0) + 1
                db.commit()
                continue
            # 未读的老师手写通知 → 使用上面预分析的 AI 结果（该进任务的进任务）
            course, enabled = resolve_course(db, course_list, task)
            r = engine.push(course, task, allow_sync=enabled)
            stats["tasks"] += 1
            if r.action == "error":
                stats["errors"] += 1
            else:
                stats[r.action] = stats.get(r.action, 0) + 1
            # AI 审计 + 人工确认队列落库
            if analysis is not None:
                stats["ai_parsed"] += 1
                db.add(ParseRecord(
                    source_task_id=r.source_task_id,
                    model=getattr(llm, "model", "fake"),
                    prompt_version=llm.prompt_version() if hasattr(llm, "prompt_version") else "",
                    input_excerpt=str(task.raw_payload.get("content", ""))[:200],
                    output_json=analysis.model_dump_json(),
                    confidence=analysis.confidence,
                    verdict=verdict.result if verdict else "error",
                    error="; ".join(verdict.issues) if verdict else "LLM 调用失败"))
                if verdict is not None and verdict.result == "manual_required" \
                        and task.item_type == "notice":
                    st = db.get(SourceTask, r.source_task_id)
                    if st is not None and st.status == "ignored":
                        st.status = "manual_required"
                        stats["ai_manual"] += 1
                db.commit()
            log.info("[%s] %s %s %s", r.action, task.item_type, task.title, r.detail)
        timings["process"] = round(time.time() - t_process, 1)

        # 撤回/自然结束/已交检测（考试列表源）。实测（2026-11-08 章测案例）：
        # 该列表默认只列「未交」考试——学生交卷后行直接消失！因此行消失的语义：
        #   考试已结束（exam_end 已过）     → close_ended（静默完成）
        #   考试未结束但行消失             → 已交卷 → mark_submitted（绝不是撤回）
        #   （真正的撤回目前无独立信号，宁可不误判）
        from datetime import datetime as _dt
        from json import loads as _loads
        present_rows = {t.provider_item_id: t for t in all_tasks
                        if t.provider_item_id.startswith("examlist:")}
        present = set(present_rows)
        for st in db.scalars(select(SourceTask).where(
                SourceTask.provider == "chaoxing",
                SourceTask.provider_item_id.like("examlist:%"),
                SourceTask.status == "synced")).all():
            if st.provider_item_id in present:
                continue
            try:
                end = (_loads(st.raw_json or "{}").get("exam_end_at"))
                ended = end is not None and _dt.fromisoformat(end) <= _dt.now(UTC)
            except (ValueError, TypeError):
                ended = False
            if ended:
                r2 = engine.close_ended(st)
                stats["withdrawn"] = stats.get("withdrawn", 0) + 1
            else:
                # 未结束而消失 = 已交卷（列表默认筛「未交」）
                r2 = engine.mark_submitted(st)
                stats["submitted"] = stats.get("submitted", 0) + 1
            log.info("[%s] 考试列表消失检测：%s %s", r2.action, st.title, r2.detail)

        # 考试未交白名单（V1.2.7，用户规则）：窗口内却不在考试列表 → 已交卷
        stats["submitted"] = stats.get("submitted", 0) + exam_pending_whitelist(
            db, engine, all_tasks)

        # V1.4.2：清退旧源僵尸行 + 直达链接补链
        stats["retired"] = retire_legacy_mwork(db, engine)
        stats["linked"] = propagate_task_urls(db, all_tasks, course_list)
        stats["exam_linked"] = backfill_exam_urls(db, all_tasks, course_list)
        stats["progress_linked"] = propagate_homework_progress(
            db, all_tasks, course_list)

        # 提交状态处理（FR-3.11）：「已交」标注按 课程+标题 传播到活跃任务
        # （可能是被去重保留的通知源任务）；手机作业列表/考试列表都走此通道
        submitted_map: dict[str, set[str]] = {}
        for t in all_tasks:
            if t.item_type in ("homework", "exam", "quiz") \
                    and t.raw_payload.get("submitted"):
                c, _ = resolve_course(db, course_list, t)
                submitted_map.setdefault(_norm_title(c.name), set()).add(
                    _norm_title(t.title))
        for st in db.scalars(select(SourceTask).where(
                SourceTask.provider == "chaoxing",
                SourceTask.status.in_(["synced", "recorded"]),
                SourceTask.item_type.in_(["homework", "exam", "quiz"]))).all():
            c = db.get(Course, st.course_id)
            cname = _norm_title(c.name) if c else ""
            if _norm_title(st.title) in submitted_map.get(cname, set()):
                r3 = engine.mark_submitted(st)
                stats["submitted"] = stats.get("submitted", 0) + 1
                log.info("[%s] 提交检测：%s %s", r3.action, st.title, r3.detail)
        # 自愈：补推历史遗留的 recorded 待办（回溯轮 no-push 或滑出通知窗口的行）
        for st in db.scalars(select(SourceTask).where(
                SourceTask.status == "recorded",
                SourceTask.item_type.in_(["homework", "exam", "quiz"]),
                SourceTask.provider == "chaoxing")).all():
            try:
                task = CanonicalTask.model_validate_json(st.raw_json or "{}")
            except Exception:
                continue
            course_row = db.get(Course, st.course_id)
            if course_row is None:
                continue
            course = CanonicalCourse(
                provider=course_row.provider,
                provider_course_id=course_row.provider_course_id,
                clazz_id=course_row.clazz_id, name=course_row.name,
                teacher=course_row.teacher)
            r4 = engine.push(course, task)
            stats["healed"] = stats.get("healed", 0) + (1 if r4.action != "skipped" else 0)
            log.info("[自愈] %s %s → %s", r4.action, st.title, r4.detail)
        # 过期传播：已过截止/考试结束的活跃待办自动完成（不依赖 push 路径，
        # 覆盖已滑出通知窗口的历史任务）；考试用结束时间（窗口未关不算过期）
        from datetime import datetime as _dt2
        from json import loads as _jloads
        for st in db.scalars(select(SourceTask).where(
                SourceTask.status.in_(["synced", "recorded"]),
                SourceTask.item_type.in_(["homework", "exam", "quiz"]))).all():
            if st.provider == "manual":
                continue  # 手动任务不自动过期
            try:
                data = _jloads(st.raw_json or "{}")
            except (ValueError, TypeError):
                continue
            eff = data.get("exam_end_at") if st.item_type in ("exam", "quiz") else None
            eff = eff or data.get("due_at")
            if not eff:
                continue
            try:
                due = _dt2.fromisoformat(str(eff))
                due = due.astimezone(UTC).replace(tzinfo=None) if due.tzinfo else due
            except ValueError:
                continue
            if due < _dt2.now(UTC).replace(tzinfo=None):
                r5 = engine.close_ended(st)
                stats["expired"] = stats.get("expired", 0) + 1
                log.info("[过期] %s → %s", st.title, r5.detail)

        # 跨课程重复清理：伪课程（_nc:）与真课程同名任务并存时，处理伪课程侧
        # （无论真课程行是 synced 还是已 submitted/ended），避免 To Do 重复或残留。
        # 只认「真课程侧已有同名」——伪课程之间同名不动：手动重复任务（recurrence）
        # 的每一轮实例就是同名不同实例，不能互杀。
        rows = db.scalars(select(SourceTask).where(
            SourceTask.status.in_(["synced", "recorded", "submitted", "ended"]),
            SourceTask.item_type.in_(["homework", "exam", "quiz"]))).all()

        def _is_real(s) -> bool:
            c = db.get(Course, s.course_id)
            return bool(c) and not c.provider_course_id.startswith("_")

        seen_real: set[tuple] = set()
        for st in sorted(rows, key=lambda s: 0 if _is_real(s) else 1):
            key = (st.item_type, _norm_title(st.title))
            if _is_real(st):
                seen_real.add(key)
            elif key in seen_real and st.status in ("synced", "recorded"):
                engine.close_ended(st)          # 完成其 To Do 待办
                st.status = "superseded"        # 让位真课程行
                db.commit()
                stats["dup_closed"] = stats.get("dup_closed", 0) + 1
                log.info("[跨课程去重] %s（伪课程侧完成）", st.title)
        stats["ok"] = True
    except LoginExpiredError:
        stats["error"] = "login_expired"
        prog.fail("学习通会话过期，请重新扫码", kind="login_expired")
        log.warning("学习通会话过期（采集途中），本轮中止")
    except AntiSpiderError as e:
        stats["error"] = "antispider"
        stats["message"] = str(e)
        prog.fail("触发反爬验证页，已停止", kind="antispider")
        log.error("触发反爬验证页，立即停止：%s", e)
    except Exception:
        prog.fail("采集异常，详见日志", kind="error")
        raise
    finally:
        stats["requests"] = provider.http.request_count
        if not stats.get("error"):
            prog.finish(stats)
    return stats


# 全局采集互斥：手动 /api/poll、调度器 poll_job、启动轮三条路径共用。
# 实测（2026-12-13）：无锁时手动采集撞上定时轮次 → SQLite 写锁争用，
# POST /api/poll 直接 500 `database is locked`。前端禁用按钮只是 UI 层，
# 挡不住「手机点采集 + PC 定时轮次」这种跨端并发。
_poll_lock = threading.Lock()


def poll_once_guarded(db: Session, settings: Settings, push_to_todo: bool = True,
                      llm=None) -> dict:
    """同一时刻只允许一轮采集；已有轮次在跑时立即返回（不排队、不叠加请求）。"""
    if not _poll_lock.acquire(blocking=False):
        log.info("已有采集在进行，本轮跳过")
        return {"ok": False, "error": "poll_running",
                "message": "已有采集正在进行，请等它结束"}
    try:
        return poll_once(db, settings, push_to_todo=push_to_todo, llm=llm)
    finally:
        _poll_lock.release()
