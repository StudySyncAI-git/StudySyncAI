"""AI 解析管线测试：校验层规则 + enrich_notice（FakeLLM，离线）。"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.core.config import Settings
from app.parser.llm import NoticeAnalysis
from app.parser.validate import validate_analysis
from app.schemas.canonical import CanonicalTask
from app.sync.pipeline import enrich_notice

UTC = UTC

# 相对当前日期取 30 天后，避免固定日期随时间推移变成「过去」而被校验层拒绝
_FUTURE = datetime.now(UTC) + timedelta(days=30)
_FUTURE_BJ = _FUTURE.strftime("%Y-%m-%dT18:00")
_FUTURE_UTC = datetime(_FUTURE.year, _FUTURE.month, _FUTURE.day, 10, 0, tzinfo=UTC)


def _analysis(**kw) -> NoticeAnalysis:
    base = dict(classification="homework", title="实验报告", description="交报告",
                due_at=None, confidence=0.9, reason="布置了作业")
    base.update(kw)
    return NoticeAnalysis(**base)


# ---------------- 校验层 ----------------

def test_validate_accepted():
    v = validate_analysis(_analysis(due_at=_FUTURE_BJ), None)
    assert v.result == "accepted" and v.due_at is not None
    assert v.due_at == _FUTURE_UTC  # 北京18点=UTC10点


def test_validate_low_confidence_to_manual():
    v = validate_analysis(_analysis(confidence=0.4), None)
    assert v.result == "manual_required"


def test_validate_bad_time_dropped_to_manual():
    v = validate_analysis(_analysis(due_at="2026-05-01T00:00"),
                          publish_at=datetime(2026, 11, 7, tzinfo=UTC))
    assert v.result == "manual_required" and v.due_at is None  # 半年前=不合理


def test_validate_unparseable_time():
    v = validate_analysis(_analysis(due_at="下周吧大概"), None)
    assert v.result == "manual_required" and v.due_at is None


def test_validate_announcement_always_accepted():
    v = validate_analysis(_analysis(classification="announcement", confidence=0.3),
                          None)
    assert v.result == "accepted"  # 公告无需人工，保持 ignored 流向


def test_validate_future_bound():
    v = validate_analysis(_analysis(due_at="2027-12-31T23:00"),
                          publish_at=datetime(2026, 11, 7, tzinfo=UTC))
    assert v.result == "manual_required"  # 超 180 天


# ---------------- enrich_notice（FakeLLM） ----------------

class FakeLLM:
    model = "fake"
    analysis: NoticeAnalysis | None = None

    def analyze_notice(self, course, sender, title, content, today):
        return self.analysis

    @staticmethod
    def prompt_version():
        return "test"


def _notice_task(sender="华冬英") -> CanonicalTask:
    return CanonicalTask(
        provider="chaoxing", provider_course_id="", clazz_id="",
        item_type="notice", provider_item_id="N-AI-1",
        title="关于实验报告的通知",
        raw_payload={"sender": sender, "title": "关于实验报告的通知",
                     "content": "各位同学，实验报告请在下周五前交给课代表",
                     "courseName": "程序设计基础B"})


def test_enrich_transforms_task():
    llm = FakeLLM()
    llm.analysis = _analysis(due_at=_FUTURE_BJ)
    task, a, v = enrich_notice(_notice_task(), llm, Settings())
    assert a is not None and v is not None and v.result == "accepted"
    assert task.item_type == "homework"
    assert task.title == "实验报告"
    assert task.due_at == _FUTURE_UTC


def test_enrich_low_confidence_keeps_notice():
    llm = FakeLLM()
    llm.analysis = _analysis(confidence=0.3)
    task, a, v = enrich_notice(_notice_task(), llm, Settings())
    assert v is not None and v.result == "manual_required"
    assert task.item_type == "notice"          # 不转化，留给人工


def test_enrich_system_notice_skipped():
    llm = FakeLLM()
    llm.analysis = _analysis()
    task, a, v = enrich_notice(_notice_task(sender="学习通知"), llm, Settings())
    assert a is None and task.item_type == "notice"  # 系统通知不走 AI


def test_enrich_llm_failure_passthrough():
    llm = FakeLLM()
    llm.analysis = None
    task, a, v = enrich_notice(_notice_task(), llm, Settings())
    assert a is None and v is None and task.item_type == "notice"
