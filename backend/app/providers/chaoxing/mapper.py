"""时间与解析工具：北京时间 → UTC、无年份日期推断。

铁律：所有时间转换由本模块确定性代码完成，不经 AI（PRD §6 红线 #6）。
学习通所有时间均为北京时间（UTC+8）。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

BJ = timezone(timedelta(hours=8))

_DT_FULL = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?")
_DT_NOYEAR = re.compile(r"(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})")


def bj_to_utc(text: str) -> datetime | None:
    """'2026-11-06 09:36' / '2026-11-06 18:00:00'（北京时间）→ aware UTC。"""
    m = _DT_FULL.search(text)
    if not m:
        return None
    y, mo, d, h, mi, s = m.groups()
    local = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0), tzinfo=BJ)
    return local.astimezone(timezone.utc)


def bj_noyear_to_utc(text: str, reference: datetime) -> datetime | None:
    """'11-06 18:51'（无年份，作业详情页格式）→ aware UTC。

    年份推断规则：与参考时间（发布/当前）同年；若所得日期早于参考日 30 天以上，
    视为跨年场景取下一年（PRD FR-3.10）。
    """
    m = _DT_NOYEAR.search(text)
    if not m:
        return None
    mo, d, h, mi = (int(x) for x in m.groups())
    ref = reference.astimezone(BJ)
    try:
        local = datetime(ref.year, mo, d, h, mi, tzinfo=BJ)
    except ValueError:  # 如 02-29 落在平年
        return None
    if (local - ref).days < -30:  # 明显早于参考 → 跨年，取下一年
        local = local.replace(year=ref.year + 1)
    return local.astimezone(timezone.utc)
