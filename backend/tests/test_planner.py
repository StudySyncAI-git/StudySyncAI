"""AI 学习计划（planner）测试：日期规则引擎 + 生成落地（AI 调用打桩）。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from app.models import Course, ParseRecord, SourceTask, UserSetting
from app.schemas.canonical import CanonicalTask
from app.sync.planner import auto_plan, generate_plan, schedule_dates


def _mk_exam(db, due_at: datetime, status: str = "synced") -> SourceTask:
    c = Course(provider="mock", provider_course_id=str(datetime.now().timestamp()),
               clazz_id="a", name="数据结构")
    db.add(c)
    db.flush()
    task = CanonicalTask(
        provider="chaoxing", provider_course_id=c.provider_course_id,
        clazz_id="a", item_type="exam", provider_item_id=f"exam:{c.id}",
        title="期末考试", due_at=due_at,
        raw_payload={"source": "examlist"})
    st = SourceTask(
        provider="chaoxing", course_id=c.id, item_type="exam",
        provider_item_id=task.provider_item_id, title=task.title,
        raw_json=json.dumps(task.model_dump(mode="json"), ensure_ascii=False),
        content_hash="h1", status=status)
    db.add(st)
    db.commit()
    return st


# ---------------- 日期规则引擎 ----------------

def test_schedule_dates_even_and_clamped():
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    end = datetime(2026, 11, 15, tzinfo=timezone.utc)
    ds = schedule_dates(start, end, 4)
    assert len(ds) == 4
    assert all(start <= d <= end for d in ds)   # 全部落在窗口内（校验红线）
    assert ds == sorted(ds)                      # 时间递增
    gaps = [(ds[i + 1] - ds[i]).days for i in range(3)]
    assert max(gaps) - min(gaps) <= 1            # 间隔均匀（±1 天容差）


def test_schedule_dates_narrow_window():
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    ds = schedule_dates(start, start + timedelta(hours=1), 5)  # 窗口坍缩
    assert all(start <= d <= start + timedelta(hours=1) for d in ds)


# ---------------- 生成落地（AI 打桩） ----------------

def test_generate_plan_writes_steps_and_audit(db, monkeypatch):
    due = datetime.now(timezone.utc) + timedelta(days=10)
    st = _mk_exam(db, due)
    monkeypatch.setattr("app.sync.planner._call_llm",
                        lambda db_, prompt: [
                            {"title": "过一遍树与二叉树", "note": "重点章节"},
                            {"title": "重做期中错题", "note": "整理错因"},
                            {"title": "完成一套历年卷", "note": "计时模拟"}])
    r = generate_plan(db, st, graph=None)
    plan = r["plan"]
    assert len(plan["steps"]) == 3
    # 每步日期都是合法 ISO 日期且不晚于截止（规则引擎排布）
    for s in plan["steps"]:
        d = datetime.strptime(s["date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        assert d <= due + timedelta(days=1)
    # 本地持久化 + 审计记录
    assert json.loads(db.get(SourceTask, st.id).plan_json)["steps"][0]["title"] \
        == "过一遍树与二叉树"
    rec = db.query(ParseRecord).filter(ParseRecord.source_task_id == st.id).one()
    assert rec.verdict == "accepted"


def test_generate_plan_needs_due(db):
    st = _mk_exam(db, None)  # raw due_at=None
    r = generate_plan(db, st, graph=None)
    assert "error" in r


# ---------------- 自动触发 ----------------

def test_auto_plan_far_exam_only(db, monkeypatch):
    far = _mk_exam(db, datetime.now(timezone.utc) + timedelta(days=7))
    near = _mk_exam(db, datetime.now(timezone.utc) + timedelta(days=1))
    monkeypatch.setattr("app.sync.planner._call_llm",
                        lambda db_, prompt: [{"title": f"步骤{i}", "note": ""}
                                             for i in range(3)])
    n = auto_plan(db, graph=None)
    assert n == 1  # 只处理距开考 ≥3 天的
    assert json.loads(db.get(SourceTask, far.id).plan_json)["steps"]
    assert not db.get(SourceTask, near.id).plan_json


def test_auto_plan_disabled_by_setting(db, monkeypatch):
    _mk_exam(db, datetime.now(timezone.utc) + timedelta(days=7))
    db.merge(UserSetting(key="plan_auto", value="0"))
    db.commit()
    called = []
    monkeypatch.setattr("app.sync.planner._call_llm",
                        lambda db_, prompt: called.append(1) or [])
    assert auto_plan(db, graph=None) == 0
    assert called == []


# ---------------- 课程模式 ----------------

def test_course_plan_generates_and_persists(db, monkeypatch):
    from app.models import Course as CourseRow
    from app.sync.planner import course_plan_of, generate_course_plan

    c = CourseRow(provider="manual", provider_course_id="_nc:lx", clazz_id="",
                  name="线性代数")
    db.add(c)
    db.commit()
    monkeypatch.setattr("app.sync.planner._call_llm",
                        lambda db_, prompt, **kw: [
                            {"title": f"阶段{i}：过内容", "note": ""}
                            for i in range(1, 6)])
    r = generate_course_plan(db, c.id, graph=None)
    assert len(r["plan"]["steps"]) == 5
    p = course_plan_of(db, c.id)
    assert p["steps"][0]["date"]  # 日期由规则引擎排上
    assert p["end"]
    # 重新生成沿用（幂等，不炸）
    r2 = generate_course_plan(db, c.id, graph=None)
    assert len(r2["plan"]["steps"]) == 5


def test_course_plan_bad_end_date(db):
    from app.models import Course as CourseRow
    from app.sync.planner import generate_course_plan

    c = CourseRow(provider="manual", provider_course_id="_nc:lx2", clazz_id="",
                  name="高数")
    db.add(c)
    db.commit()
    assert "error" in generate_course_plan(db, c.id, end_date="not-a-date", graph=None)
