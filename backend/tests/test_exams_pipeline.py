"""考试行解析 + 管线课程关联测试。"""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from app.providers.chaoxing import exams
from app.providers.chaoxing.exams import (
    extract_exam_url,
    find_submit_state,
    parse_exam_rows,
    row_to_task,
)
from app.schemas.canonical import CanonicalCourse
from app.sync.pipeline import resolve_course

UTC = UTC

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


# 2026-11-28 页面改版：9 列 → 10 列，提交状态从第 6 列挪到第 7 列。
# 「进行中」只是考试窗口状态，不是提交状态。
_ROW_DONE_10 = ["12", "指数函数的通关测试",
                "2026-08-01 00:00 至 2026-12-31 23:59", "40",
                "剩余806小时", "进行中", "已完成", "93.0", "未设置终端", "查看"]
_ROW_TODO_10 = ["1", "第三章单元测验",
                "2026-11-26 12:00 至 2026-12-02 21:00", "9180",
                "剩余107小时", "进行中", "未交", "---", "未设置终端", "开始考试"]


def test_ten_column_submitted_state_not_confused_with_window_status():
    assert find_submit_state(_ROW_DONE_10) == ("已完成", True)
    done = row_to_task(_ROW_DONE_10)
    assert done is not None
    assert done.raw_payload["submitted"] is True
    assert done.raw_payload["submit_state"] == "已完成"
    assert "进行中" not in done.raw_payload["submit_state"]

    todo = row_to_task(_ROW_TODO_10)
    assert todo is not None and todo.raw_payload["submitted"] is False
    assert todo.raw_payload["submit_state"] == "未交"


def _html(*rows: list[str]) -> str:
    return "<table>" + "".join(
        '<tr class="dataTr">' + "".join(f"<td>{c}</td>" for c in row) + "</tr>"
        for row in rows) + "</table>"


def test_exam_row_extracts_examnotes_url():
    """2026-12-13 实测行：最后一列 onclick go('/transfer?...&refer=<examnotes>')。"""
    refer = ("/exam-ans/exam/test/examnotes?examId=11510386&courseId=267166493"
             "&classId=154893264&cpi=562811111")
    encoded = refer.replace("&", "%26").replace("?", "%3F")
    onclick = (
        "onclick=\"go('/exam-ans/mycourse/transfer?moocId=267166493&amp;"
        "clazzid=154893264&amp;ut=s&amp;refer=" + encoded + "', '0')\""
    )
    row_html = (
        '<tr class="dataTr"><td>1</td><td>第四章单元测验</td>'
        '<td>2026-12-10 12:00 至 2026-12-16 22:00</td>'
        '<td>9240</td><td>剩余84小时</td><td>进行中</td><td>未交</td>'
        '<td>---</td><td>未设置终端</td><td><a class="col_blue" '
        'href="javascript:void(0);" ' + onclick + '>开始考试</a></td></tr>'
    )
    url = extract_exam_url(row_html)
    assert url is not None and "examnotes" in url and "examId=11510386" in url
    records = parse_exam_rows(row_html, with_raw=True)
    assert len(records) == 1
    t = row_to_task(records[0][0], extract_exam_url(records[0][1]))
    assert t is not None and t.url == url and t.item_type == "quiz"


def test_fetch_exams_reads_pending_view(monkeypatch):
    """采集直接读用户给的未交裸链；未交为空时用全部视图复核，避免空页面误判全交。"""
    gets: list[str] = []
    posts: list[dict] = []

    def fake_get(self, url, **kw):
        gets.append(url)
        return SimpleNamespace(text=_html(_ROW_TODO_10))

    monkeypatch.setattr(exams.ChaoxingHTTP, "get", fake_get)
    tasks = exams.fetch_exams(exams.ChaoxingHTTP())
    assert gets == [exams.URL_EXAMLIST_PENDING] and posts == []
    assert [t.title for t in tasks] == ["第三章单元测验"]

    gets.clear()
    monkeypatch.setattr(
        exams.ChaoxingHTTP, "get",
        lambda self, url, **kw: (gets.append(url), SimpleNamespace(text=""))[1])

    def fake_post(self, url, **kw):
        posts.append(kw["data"])
        return SimpleNamespace(text=_html(_ROW_TODO_10, _ROW_DONE_10))

    monkeypatch.setattr(exams.ChaoxingHTTP, "post", fake_post)
    tasks = exams.fetch_exams(exams.ChaoxingHTTP())
    assert len(gets) == 1 and posts[0]["status"] == "-1"
    assert [t.title for t in tasks] == ["第三章单元测验"]


def test_resolve_course_exact_then_partial():
    course_list = [
        CanonicalCourse(provider="chaoxing", provider_course_id="1", clazz_id="a",
                        name="2026级高等数学（1）过程考核"),
        CanonicalCourse(provider="chaoxing", provider_course_id="2", clazz_id="b",
                        name="程序设计基础B"),
    ]

    class _T:
        raw_payload: dict = {}

    # 伪任务对象（只需 raw_payload）— 精确匹配
    t1 = _T()
    t1.raw_payload = {"courseName": "程序设计基础B"}
    c1, ok1 = resolve_course(None, course_list, t1)  # type: ignore[arg-type]
    assert c1.provider_course_id == "2" and ok1

    # 包含匹配：通知课程名 ⊂ 完整课程名
    t2 = _T()
    t2.raw_payload = {"courseName": "高等数学（1）"}
    c2, ok2 = resolve_course(None, course_list, t2)  # type: ignore[arg-type]
    assert c2.provider_course_id == "1"

    # 无匹配 → 伪课程（名字保留）
    t3 = _T()
    t3.raw_payload = {"courseName": "神秘新课"}
    c3, _ = resolve_course(None, course_list, t3)  # type: ignore[arg-type]
    assert c3.provider_course_id == "_nc:神秘新课" and c3.name == "神秘新课"

    # 无课程名 → 通知中心桶
    t4 = _T()
    t4.raw_payload = {}
    c4, _ = resolve_course(None, course_list, t4)  # type: ignore[arg-type]
    assert c4.provider_course_id == "_notices"
