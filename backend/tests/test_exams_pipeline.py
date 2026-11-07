"""考试行解析 + 管线课程关联测试。"""
from __future__ import annotations

from datetime import datetime, timezone

from app.providers.chaoxing.exams import parse_exam_rows, row_to_task
from app.schemas.canonical import CanonicalCourse
from app.sync.pipeline import resolve_course

UTC = timezone.utc

_FAKE_ROW = ["1", "第二章章测", "2026-11-06 18:00 至 2026-11-08 23:59",
             "60", "进行中", "未交", "---", "学习通", "开始考试"]

_FAKE_HTML = f"""
<table><tr class="dataTr">
<td>{_FAKE_ROW[0]}</td><td>{_FAKE_ROW[1]}</td><td>{_FAKE_ROW[2]}</td>
<td>{_FAKE_ROW[3]}</td><td>{_FAKE_ROW[4]}</td><td>{_FAKE_ROW[5]}</td>
<td>{_FAKE_ROW[6]}</td><td>{_FAKE_ROW[7]}</td><td>{_FAKE_ROW[8]}</td>
</tr></table>"""


def test_exam_row_parse():
    rows = parse_exam_rows(_FAKE_HTML)
    assert rows == [_FAKE_ROW]
    t = row_to_task(_FAKE_ROW)
    assert t is not None
    assert t.item_type == "quiz"             # 「章测」→ 测验
    assert t.exam_start_at == datetime(2026, 11, 6, 10, 0, tzinfo=UTC)
    # 窗口 >12h = 自主考试 → due = 窗口关闭（FR-3.10 修正）
    assert t.due_at == t.exam_end_at == datetime(2026, 11, 8, 15, 59, tzinfo=UTC)
    assert t.provider_item_id.startswith("examlist:")
    # 同名同时窗 → 稳定哈希 ID
    assert row_to_task(_FAKE_ROW).provider_item_id == t.provider_item_id


def test_exam_row_final_exam_type():
    t = row_to_task(["2", "期末考试", "2027-01-10 08:00 至 2027-01-10 10:00",
                     "120", "未开始", "未交", "---", "学习通", "开始考试"])
    assert t is not None and t.item_type == "exam" and t.importance == "high"


def test_exam_row_garbage():
    assert row_to_task(["x", "坏行", "无时间", "1", "2", "3", "4", "5", "6"]) is None
    assert row_to_task(["x"]) is None


def test_resolve_course_exact_then_partial():
    db = None  # resolve_course 只在查 sync_enabled 时用 db；传 None 会崩——见下
    course_list = [
        CanonicalCourse(provider="chaoxing", provider_course_id="1", clazz_id="a",
                        name="2026级高等数学（1）过程考核"),
        CanonicalCourse(provider="chaoxing", provider_course_id="2", clazz_id="b",
                        name="程序设计基础B"),
    ]

    class _T:
        raw_payload: dict = {}

    # 伪任务对象（只需 raw_payload）— 精确匹配
    t1 = _T(); t1.raw_payload = {"courseName": "程序设计基础B"}
    c1, ok1 = resolve_course(None, course_list, t1)  # type: ignore[arg-type]
    assert c1.provider_course_id == "2" and ok1

    # 包含匹配：通知课程名 ⊂ 完整课程名
    t2 = _T(); t2.raw_payload = {"courseName": "高等数学（1）"}
    c2, ok2 = resolve_course(None, course_list, t2)  # type: ignore[arg-type]
    assert c2.provider_course_id == "1"

    # 无匹配 → 伪课程（名字保留）
    t3 = _T(); t3.raw_payload = {"courseName": "神秘新课"}
    c3, _ = resolve_course(None, course_list, t3)  # type: ignore[arg-type]
    assert c3.provider_course_id == "_nc:神秘新课" and c3.name == "神秘新课"

    # 无课程名 → 通知中心桶
    t4 = _T(); t4.raw_payload = {}
    c4, _ = resolve_course(None, course_list, t4)  # type: ignore[arg-type]
    assert c4.provider_course_id == "_notices"
