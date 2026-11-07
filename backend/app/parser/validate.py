"""AI 输出的确定性校验层（PRD 红线：AI 建议未经校验不生效）。

裁决：accepted（自动生效）/ manual_required（进人工确认队列）/ rejected（弃用）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.parser.llm import NoticeAnalysis

TASK_WORTHY = ("homework", "exam", "quiz", "important_notice")
MAX_FUTURE_DAYS = 180
MAX_PAST_DAYS = 7


@dataclass
class Verdict:
    result: str                      # accepted / manual_required / rejected
    issues: list[str] = field(default_factory=list)
    due_at: datetime | None = None   # 校验通过的时间（aware UTC），未通过为 None


def validate_analysis(a: NoticeAnalysis, publish_at: datetime | None,
                      threshold: float = 0.75) -> Verdict:
    """校验 AI 分析结果。

    时间规则：due_at 必须可解析、且落在 [发布日-7天, 发布日+180天] 区间；
    不合规则剔除时间并降级为人工确认（宁可人工也不要错误时间进 To Do）。
    """
    issues: list[str] = []

    if a.classification not in TASK_WORTHY + ("announcement",):
        return Verdict("rejected", [f"未知分类: {a.classification}"])

    if not (0.0 <= a.confidence <= 1.0):
        return Verdict("rejected", [f"置信度非法: {a.confidence}"])

    due_utc: datetime | None = None
    if a.due_at:
        parsed = _parse_bj(a.due_at)
        if parsed is None:
            issues.append(f"时间无法解析: {a.due_at!r}")
        else:
            from datetime import timezone
            ref = publish_at or datetime.now(timezone.utc)
            if ref.tzinfo is None:
                ref = ref.replace(tzinfo=timezone.utc)
            lo, hi = ref - timedelta(days=MAX_PAST_DAYS), ref + timedelta(days=MAX_FUTURE_DAYS)
            if not (lo <= parsed <= hi):
                issues.append(f"时间超出合理区间: {a.due_at}")
            else:
                due_utc = parsed
    if a.classification == "announcement":
        return Verdict("accepted", issues)  # 公告无需时间；保持 ignored 流向

    low_conf = a.confidence < threshold
    if low_conf:
        issues.append(f"置信度 {a.confidence:.2f} < 阈值 {threshold}")
    bad_time = a.due_at is not None and due_utc is None

    if low_conf or bad_time:
        return Verdict("manual_required", issues, due_at=due_utc if not bad_time else None)
    return Verdict("accepted", issues, due_at=due_utc)


def _parse_bj(s: str) -> datetime | None:
    """北京时间字符串 → aware UTC。容忍 '2026-11-20T18:00' / '2026-11-20 18:00:00' 等。"""
    from datetime import timezone
    from app.providers.chaoxing.mapper import BJ
    t = s.strip().replace(" ", "T")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(t, fmt).replace(tzinfo=BJ).astimezone(timezone.utc)
        except ValueError:
            continue
    return None
