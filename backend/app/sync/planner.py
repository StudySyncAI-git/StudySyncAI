"""AI 学习计划（FR-6）：把大任务拆成分步执行计划，附在 To Do 待办内。

分工（FR-6.4 红线）：
  AI 只产出「步骤内容 + 简要说明」（3~7 步）；
  日期由本地规则引擎确定性排布并校验（发布日 ≤ 步骤日 ≤ 截止/开考日，间隔均匀），
  未经校验的日期一律不写。
落地（FR-6.1）：
  步骤写入 To Do 任务 checklistItems（清单项，不新增顶层任务）；
  完整计划同时写入任务正文（body），保证各端可见；本地存 source_tasks.plan_json。
审计（FR-6.5）：AI 调用记 parse_records。
自动触发（FR-6.2）：考试距开考 ≥3 天自动生成（UserSetting plan_auto=0 可关）。
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.core.settings_service import effective_settings
from app.models import Course, ParseRecord, SourceTask, TodoTask, UserSetting, utcnow

log = logging.getLogger("sync.planner")

PLAN_SYSTEM_PROMPT = """你是学习规划助教。给定一个学习任务，把它拆解成 3~7 步可执行的计划。

规则：
1. 每步是一个当天就能做完的具体动作（如「重做第 3 章错题」），不是空泛目标
2. 考试复习按「过内容 → 练题 → 模拟卷」的节奏排布
3. 若给了参考资料列表，步骤尽量落到具体资料
4. 最终答案是一个 JSON 数组，用 ```json 围栏包裹，不要在围栏外输出任何内容：
```json
[{"title": "步骤（≤20字）", "note": "一句话说明（≤40字）"}, ...]
```"""

COURSE_SYSTEM_PROMPT = """你是课程复习规划助教。给定一门课程（可能附老师上传的资料清单），制定一份 4~8 步的复习计划。

规则：
1. 按「过内容 → 练习巩固 → 模拟检验」的节奏排布，重难点章节优先
2. 资料清单非空时，步骤尽量落到具体资料；为空则按课程名做常规安排
3. 每步是一个阶段性的复习目标（粒度比单任务计划粗，覆盖面优先）
4. 最终答案是一个 JSON 数组，用 ```json 围栏包裹，不要在围栏外输出任何内容：
```json
[{"title": "阶段（≤20字）", "note": "覆盖内容与优先级说明（≤40字）"}, ...]
```"""

MAX_STEPS = 7
MIN_STEPS = 3
COURSE_MAX_STEPS = 8
COURSE_MIN_STEPS = 4


# ---------------- 日期规则引擎（确定性） ----------------

def schedule_dates(start: datetime, end: datetime, n: int) -> list[datetime]:
    """n 个步骤日期在 [start, end] 上均匀排布（i=1..n 内点），并钳制校验。"""
    if end <= start:
        end = start + timedelta(hours=1)
    span = (end - start) / (n + 1)
    out = []
    for i in range(1, n + 1):
        d = start + span * i
        if d < start:
            d = start
        if d > end:
            d = end
        out.append(d)
    return out


def _window(st: SourceTask) -> tuple[datetime, datetime] | None:
    """排布窗口：今天（或发布日，取晚者）→ 截止/开考。取不到截止 → None。"""
    try:
        data = json.loads(st.raw_json or "{}")
    except (ValueError, TypeError, json.JSONDecodeError):
        data = {}
    end_raw = data.get("due_at") or data.get("exam_start_at")
    if not end_raw:
        return None
    end = datetime.fromisoformat(str(end_raw))
    end = end.replace(tzinfo=timezone.utc) if end.tzinfo is None else end
    start_raw = data.get("publish_at")
    start = None
    if start_raw:
        try:
            start = datetime.fromisoformat(str(start_raw))
            start = start.replace(tzinfo=timezone.utc) if start.tzinfo is None else start
        except ValueError:
            start = None
    now = datetime.now(timezone.utc)
    start = max(filter(None, [start, now]), default=now)
    if end <= start:  # 快到期/已过：窗口收缩为今天到明天，日期全部落在未来
        end = start + timedelta(days=1)
    return start, end


# ---------------- AI 生成 ----------------

def _call_llm(db: Session, prompt: str, system: str = PLAN_SYSTEM_PROMPT,
              min_steps: int = MIN_STEPS, max_steps: int = MAX_STEPS) -> list[dict]:
    """调用户配置的 AI（与知识库问答同一套 effective_settings）。"""
    s = effective_settings(db)
    api_key = security.get_secret(security.K_AI_KEY) or s.aihubmix_api_key
    if not api_key:
        raise RuntimeError("未配置 AI 接口（设置 → AI 接口）")
    r = httpx.post(
        f"{s.aihubmix_base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=120,
        json={"model": s.llm_model, "temperature": 0.3,
              "max_tokens": 4096,  # 推理模型的思考也计入额度，给足
              "messages": [{"role": "system", "content": system},
                           {"role": "user", "content": prompt}]})
    if r.status_code != 200:
        raise RuntimeError(f"AI 调用失败 {r.status_code}: {r.text[:200]}")
    choice = r.json()["choices"][0]
    if choice.get("finish_reason") == "length":
        raise RuntimeError("AI 输出被截断（额度不足），请重试")
    msg = choice["message"]
    # 推理模型正文可能在 reasoning_content（content 为空）
    content = msg.get("content") or msg.get("reasoning_content") or ""
    # 从回复里抠 JSON 数组：先找 ```json 围栏，再退回首个 [...] 块
    m = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", content, re.S) \
        or re.search(r"\[.*\]", content, re.S)
    if not m:
        raise RuntimeError("AI 没有返回有效的计划结构（请重试）")
    try:
        steps = json.loads(m.group(1) if m.re.pattern.startswith("```") else m.group(0))
    except json.JSONDecodeError:
        raise RuntimeError("AI 返回的计划不是合法 JSON（请重试）") from None
    out = []
    for it in steps[:max_steps] if isinstance(steps, list) else []:
        if not isinstance(it, dict):
            continue
        t = str(it.get("title") or "").strip()[:40]
        if not t:
            continue
        out.append({"title": t, "note": str(it.get("note") or "").strip()[:80]})
    if len(out) < min_steps:
        raise RuntimeError(f"AI 只给出了 {len(out)} 步（至少 {min_steps} 步），请重试")
    return out


# ---------------- 计划生成与落地 ----------------

def _kb_materials(db: Session, course_id: int) -> list[str]:
    """该课程知识库里已入库的资料名（有据可依 FR-7.4 的轻量版）。"""
    from app.knowledge.models import KbDocument

    docs = db.scalars(select(KbDocument).where(
        KbDocument.course_id == course_id,
        KbDocument.status == "indexed").limit(20)).all()
    return [d.name for d in docs]


def generate_plan(db: Session, st: SourceTask, graph=None) -> dict:
    """为任务生成计划：AI 出步骤 → 规则引擎排日期 → 写库/审计/To Do。"""
    win = _window(st)
    if win is None:
        return {"error": "该任务没有截止/开考时间，无从排布计划日期"}
    start, end = win
    course = db.get(Course, st.course_id)
    course_name = course.name if course else ""
    materials = _kb_materials(db, st.course_id) if st.course_id else []

    type_label = {"exam": "考试复习", "quiz": "测验准备",
                  "homework": "作业完成"}.get(st.item_type, "任务完成")
    prompt = (f"任务：{st.title}\n类型：{type_label}\n课程：{course_name}\n"
              f"今天：{datetime.now().astimezone():%Y-%m-%d}\n"
              f"截止：{end.astimezone():%Y-%m-%d %H:%M}（本地时间）\n")
    if materials:
        prompt += "参考资料：\n" + "\n".join(f"- {m}" for m in materials) + "\n"

    raw_steps = _call_llm(db, prompt)
    dates = schedule_dates(start, end, len(raw_steps))
    steps = [{**s, "date": dates[i].astimezone().strftime("%Y-%m-%d")}
             for i, s in enumerate(raw_steps)]

    plan = {"steps": steps, "generated_at": utcnow().isoformat(),
            "model": effective_settings(db).llm_model}
    st.plan_json = json.dumps(plan, ensure_ascii=False)
    db.add(ParseRecord(source_task_id=st.id, model=plan["model"],
                       prompt_version="plan-v1", input_excerpt=prompt[:2000],
                       output_json=st.plan_json, confidence=0.9,
                       verdict="accepted"))
    db.commit()

    # 落到 To Do：正文写完整计划 + 清单项（不新增顶层任务）
    mapping = db.execute(select(TodoTask).where(
        TodoTask.source_task_id == st.id)).scalar_one_or_none()
    todo_detail = ""
    if mapping is not None and graph is not None:
        try:
            body = "📖 学习计划（AI 生成）：\n" + "\n".join(
                f"{i}. [{s['date']}] {s['title']}——{s['note']}"
                for i, s in enumerate(steps, 1))
            graph.update_task(mapping.ms_list_id, mapping.ms_task_id,
                              {"body": {"content": body[:1000], "contentType": "text"}})
            for old in graph.list_checklist_items(mapping.ms_list_id,
                                                  mapping.ms_task_id):
                graph.delete_checklist_item(mapping.ms_list_id,
                                            mapping.ms_task_id, old["id"])
            for s in steps:
                graph.add_checklist_item(mapping.ms_list_id, mapping.ms_task_id,
                                         f"[{s['date']}] {s['title']}")
            todo_detail = "，已写入 To Do（正文+清单项）"
        except Exception as e:  # noqa: BLE001  To Do 失败不影响本地计划
            log.warning("计划写 To Do 失败（本地已保存）：%s", e)
            todo_detail = "（To Do 写入失败，本地已保存）"
    log.info("已生成计划：%s（%d 步）%s", st.title[:40], len(steps), todo_detail)
    return {"plan": plan, "todo": todo_detail}


# ---------------- 课程模式（FR-7.4 有据复习计划）----------------

def course_plan_of(db: Session, course_id: int) -> dict | None:
    row = db.get(UserSetting, f"plan:course:{course_id}")
    if row is None or not row.value:
        return None
    try:
        return json.loads(row.value)
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def _course_end_hint(db: Session, course_id: int) -> datetime:
    """终点建议：该课程未来 60 天内最晚任务截止；否则 14 天后。"""
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=14)
    for st in db.scalars(select(SourceTask).where(
            SourceTask.course_id == course_id,
            SourceTask.status.in_(["synced", "queued"]))).all():
        try:
            raw = json.loads(st.raw_json or "{}").get("due_at")
            if not raw:
                continue
            d = datetime.fromisoformat(str(raw))
            d = d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d
            if now < d <= now + timedelta(days=60):
                end = max(end, d)
        except (ValueError, TypeError, json.JSONDecodeError):
            continue
    return end


def _gdt(v: datetime) -> dict:
    """aware datetime → Graph DateTimeTimeZone（UTC）。"""
    vv = v.astimezone(timezone.utc).replace(tzinfo=None)
    return {"dateTime": vv.isoformat(timespec="seconds") + ".0000000",
            "timeZone": "UTC"}


def generate_course_plan(db: Session, course_id: int, end_date: str | None = None,
                         graph=None) -> dict:
    """按课程生成复习计划：基于知识库资料，落在 To Do 一条独立待办上。

    与任务模式的差别：不挂在某个任务上，而是课程级的阶段计划；重新生成时
    更新同一条 To Do 待办（不重复建）。
    """
    course = db.get(Course, course_id)
    if course is None:
        return {"error": "课程不存在"}
    now = datetime.now(timezone.utc)
    if end_date:
        try:
            from app.providers.chaoxing.mapper import BJ
            end = datetime.strptime(str(end_date)[:10], "%Y-%m-%d") \
                .replace(hour=23, minute=59, tzinfo=BJ).astimezone(timezone.utc)
        except ValueError:
            return {"error": "终点日期格式不对（示例 2026-12-20）"}
    else:
        end = _course_end_hint(db, course_id)
    if end <= now:
        end = now + timedelta(days=1)

    materials = _kb_materials(db, course_id)
    prompt = (f"课程：{course.name}\n今天：{datetime.now().astimezone():%Y-%m-%d}\n"
              f"复习终点：{end.astimezone():%Y-%m-%d}（本地时间）\n")
    if materials:
        prompt += "老师上传的资料：\n" + "\n".join(f"- {m}" for m in materials) + "\n"
    else:
        prompt += "（知识库暂无该课程资料，按课程名常规安排）\n"

    raw_steps = _call_llm(db, prompt, system=COURSE_SYSTEM_PROMPT,
                          min_steps=COURSE_MIN_STEPS, max_steps=COURSE_MAX_STEPS)
    dates = schedule_dates(now, end, len(raw_steps))
    steps = [{**s, "date": dates[i].astimezone().strftime("%Y-%m-%d")}
             for i, s in enumerate(raw_steps)]

    prev = course_plan_of(db, course_id) or {}
    plan = {"steps": steps, "generated_at": utcnow().isoformat(),
            "model": effective_settings(db).llm_model,
            "end": end.isoformat(), "ms": prev.get("ms"),
            "materials": len(materials)}

    todo_detail = ""
    if graph is not None:
        try:
            from app.core.config import get_settings
            from app.sync.engine import SyncEngine
            from app.sync.graph_client import GraphError
            list_id = SyncEngine(db, graph, get_settings().todo_list_name).list_id
            title = f"📖 {course.name}：复习计划"[:255]
            body = "📖 课程复习计划（AI 生成）：\n" + "\n".join(
                f"{i}. [{s['date']}] {s['title']}——{s['note']}"
                for i, s in enumerate(steps, 1))
            ms = plan.get("ms") or {}
            if ms.get("task"):  # 重新生成：更新同一条待办，不重复建
                try:
                    graph.update_task(ms["list"], ms["task"], {
                        "title": title,
                        "body": {"content": body[:1000], "contentType": "text"},
                        "dueDateTime": _gdt(end)})
                except GraphError:  # 对端被删 → 重建
                    ms = {}
            if not ms.get("task"):
                remote = graph.create_task(list_id, {
                    "title": title,
                    "body": {"content": body[:1000], "contentType": "text"},
                    "dueDateTime": _gdt(end), "importance": "normal"})
                ms = {"list": list_id, "task": remote["id"]}
            for old in graph.list_checklist_items(ms["list"], ms["task"]):
                graph.delete_checklist_item(ms["list"], ms["task"], old["id"])
            for s in steps:
                graph.add_checklist_item(ms["list"], ms["task"],
                                         f"[{s['date']}] {s['title']}")
            plan["ms"] = ms
            todo_detail = "，已写入 To Do（复习计划待办 + 清单项）"
        except Exception as e:  # noqa: BLE001  To Do 失败不影响本地计划
            log.warning("课程计划写 To Do 失败（本地已保存）：%s", e)
            todo_detail = "（To Do 写入失败，本地已保存）"

    db.merge(UserSetting(key=f"plan:course:{course_id}",
                         value=json.dumps(plan, ensure_ascii=False),
                         updated_at=utcnow()))
    db.commit()
    log.info("已生成课程计划：%s（%d 步，%d 份资料）%s",
             course.name, len(steps), len(materials), todo_detail)
    return {"plan": plan, "todo": todo_detail}


def plan_of(st: SourceTask) -> dict | None:
    if not st.plan_json:
        return None
    try:
        return json.loads(st.plan_json)
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def auto_plan(db: Session, graph=None) -> int:
    """自动触发巡检（FR-6.2）：考试距开考 ≥3 天且尚无计划 → 生成。
    UserSetting plan_auto=0 整体关闭。"""
    row = db.get(UserSetting, "plan_auto")
    if row is not None and row.value == "0":
        return 0
    n = 0
    now = datetime.now(timezone.utc)
    rows = db.scalars(select(SourceTask).where(
        SourceTask.item_type == "exam",
        SourceTask.status == "synced",
        SourceTask.plan_json.is_(None) | (SourceTask.plan_json == ""))).all()
    for st in rows:
        try:
            data = json.loads(st.raw_json or "{}")
            end_raw = data.get("due_at") or data.get("exam_start_at")
            if not end_raw:
                continue
            end = datetime.fromisoformat(str(end_raw))
            end = end.replace(tzinfo=timezone.utc) if end.tzinfo is None else end
            if end - now < timedelta(days=3):  # 距开考不足 3 天不自动生成
                continue
            r = generate_plan(db, st, graph)
            if r.get("plan"):
                n += 1
        except Exception:  # noqa: BLE001  单个失败不拖垮巡检
            log.exception("自动计划失败：%s", st.title[:40])
    return n
