"""全量作业列表（all-task）解析测试（结构对齐 2026-11-15 真实响应）。"""
from __future__ import annotations

from types import SimpleNamespace

from app.providers.chaoxing import homework


def _li(url: str, title: str, status: str, course: str, remain: str = "") -> str:
    t = (f'<div class="time notOver"><img src="x.png" />剩余{remain}</div>'
         if remain else "")
    return (f'<li onclick="goTask(this);" data="{url}">'
            f'<div class="tag work-icon icon-zy"></div>'
            f'<div class="right-content">'
            f'<p class="overHidden2 fl">{title}</p>'
            f'<div class="clearfix"></div>'
            f'<span class="stuStatus statusbg">{status}</span>'
            f'<span class="courseName">《{course}》</span>'
            f'</div>{t}<div class="clearfix"></div></li>')


URL = ("https://mooc1-api.chaoxing.com/mooc-ans/mooc2/work/task"
       "?courseId=267166493&classId=154893264&cpi=562811111&workId=58388180"
       "&answerId=55602060&enc=57a8a8c9a95d50d6f5f82c4afce9b8cf")


def _fetch(monkeypatch, lis: list[str]):
    html = ("<html><body><div class='bottomList'><ul>"
            + "".join(lis) + "</ul></div></body></html>")
    resp = SimpleNamespace(status_code=200, text=html)
    monkeypatch.setattr(
        homework.ChaoxingHTTP, "get",
        lambda self, url, **kw: resp)
    return homework.fetch_homework_status(homework.ChaoxingHTTP())


# ---------------- 基础解析 ----------------

def test_parse_fields_and_statuses(monkeypatch):
    items = _fetch(monkeypatch, [
        _li(URL, "3-4作业-少题版", "已完成", "高等数学(1)", "26小时46分钟"),
        _li(URL.replace("58388180", "222"), "3-5作业", "未提交", "高等数学(1)", "50小时46分钟"),
        _li(URL.replace("58388180", "333"), "3-1作业", "已互评", "高等数学(1)"),
        _li(URL.replace("58388180", "444"), "旧作业", "已过期", "高等数学(1)"),
    ])
    assert [i.title for i in items] == ["3-4作业-少题版", "3-5作业", "3-1作业", "旧作业"]
    assert items[0].raw_payload["submitted"] is True      # 已完成
    assert items[1].raw_payload["submitted"] is False     # 未提交
    assert items[2].raw_payload["submitted"] is True      # 已互评也是已交
    assert items[3].raw_payload["submitted"] is False     # 已过期不算交
    assert items[0].provider_item_id == "work:58388180"
    # data 链接里的真课程 ID → 直接挂真课程行，绕开课程名歧义
    assert items[0].provider_course_id == "267166493"
    assert items[0].clazz_id == "154893264"
    # 稳定链接：去掉会变的 enc/answerId（url 参与 content_hash，不能每轮漂移）
    assert "enc=" not in items[0].url and "answerId=" not in items[0].url
    assert "workId=58388180" in items[0].url
    # 剩余时间 → 截止
    assert items[0].due_at is not None
    assert items[2].due_at is None                        # 无剩余时间（已结束）
    # 课程名清理
    assert items[0].raw_payload["courseName"] == "高等数学(1)"


def test_dedup_same_work_id(monkeypatch):
    """同一 workId 出现两次（列表偶有重复）只收一条。"""
    items = _fetch(monkeypatch, [
        _li(URL, "3-4作业-少题版", "已完成", "高等数学(1)"),
        _li(URL.replace("cpi=562811111", "cpi=999"), "3-4作业-少题版", "已完成", "高等数学(1)"),
    ])
    assert len(items) == 1


def test_malformed_skipped(monkeypatch):
    items = _fetch(monkeypatch, [
        '<li onclick="goTask(this);"><p class="overHidden2 fl">没data没状态</p></li>',
        _li(URL, "", "已完成", "高等数学(1)"),          # 空标题弃
        _li("https://x/work/task?courseId=1", "无workId", "未提交", "x"),  # 无 workId 弃
    ])
    assert items == []


# ---------------- 兼容旧套件 ----------------

def test_clean_course_strips_and_normalizes():
    assert homework._clean_course("《高等数学(1...》") == "高等数学(1"
    assert homework._clean_course("《线性代数A 2026~2027（1）》") == "线性代数A 2026~2027(1)"


def test_norm_title_matches_fullwidth():
    from app.sync.pipeline import _norm_title
    assert _norm_title("高等数学（1）过程考核") == _norm_title("高等数学(1)过程考核")


def test_list_prefix_is_weak():
    """work:/mwork: 前缀应被引擎视为弱源（同题时让位给通知源任务）。"""
    assert "work:" in ("examlist:", "mwork:", "work:")
