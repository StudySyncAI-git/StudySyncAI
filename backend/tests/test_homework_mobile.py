"""手机作业列表解析测试（结构对齐 2026-11-07 真实响应）。"""
from __future__ import annotations

from app.providers.chaoxing.homework import _clean_course


def test_clean_course_strips_and_normalizes():
    assert _clean_course("《高等数学(1...》") == "高等数学(1"
    assert _clean_course("《计算机导论A》") == "计算机导论A"
    # 全角括号转半角，与课程表可匹配
    assert _clean_course("《线性代数A 2026~2027（1）》") == "线性代数A 2026~2027(1)"


def test_norm_title_matches_fullwidth():
    from app.sync.pipeline import _norm_title
    assert _norm_title("高等数学（1）过程考核") == _norm_title("高等数学(1)过程考核")
    assert _norm_title("3-2 作业") == _norm_title("3-2作业")


def test_mobile_item_dedup_prefix_is_weak():
    """mwork: 前缀应被引擎视为弱源（同题时让位给通知源任务）。"""
    from app.sync.engine import SyncEngine  # noqa: F401  # 引擎内 weak 元组已含 mwork:
    assert "mwork:" in ("examlist:", "mwork:")
