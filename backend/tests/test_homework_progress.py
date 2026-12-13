"""作业答题卡进度：截图语义 + 缓存 + 类型隔离。"""
from __future__ import annotations

import json
from types import SimpleNamespace

from app.models import SourceTask
from app.providers.chaoxing.homework_progress import (
    parse_answer_card,
    refresh_homework_progress,
)
from app.schemas.canonical import CanonicalCourse, CanonicalTask
from app.sync.engine import SyncEngine
from app.sync.pipeline import propagate_homework_progress


def _cards(states: dict[int, str]) -> str:
    return "".join(
        f'<li id="answerSheet{i}"' + (f' class="{cls}"' if cls else "")
        + f' data="{i}">{i}</li>'
        for i, cls in states.items()
    )


def _page(cards: str, hidden: str = "") -> str:
    return (f'<div class="topicNumber" id="topicNumberScroll">'
            f'<ul class="topicNumber_list clearfix">{cards}</ul></div>{hidden}')


def test_parse_answer_card_screenshot_shape():
    """用户截图：1 深蓝(current)、2 浅蓝(active)、3~9 描边 → 1/9。"""
    states = {i: ("current" if i == 1 else "active" if i == 2 else "")
              for i in range(1, 10)}
    got = parse_answer_card(_page(_cards(states)))
    assert got == {"answered": 1, "total": 9, "percent": 11}


def test_parse_answer_card_current_alone_is_not_answered():
    got = parse_answer_card(_page(_cards({1: "current", 2: "active"})))
    assert got == {"answered": 1, "total": 2, "percent": 50}


def test_hidden_answers_fallback():
    """active class 缺失时按隐藏答案域兜底；空 JSON/空文本不算已答。"""
    hidden = (
        '<input type="hidden" id="answer1" name="answer1" value="A" />'
        '<input type="hidden" id="answer2" name="answer2" value="[]" />'
        '<input type="hidden" id="answer3" name="answer3" value=\'[{"name":1,"content":""}]\' />'
        '<input type="hidden" id="answer4" name="answer4" value=\'[{"name":1,"content":"解"}]\' />'
        '<textarea id="answer5" name="answer5">   </textarea>'
    )
    got = parse_answer_card(_page(_cards({i: "" for i in range(1, 6)}), hidden))
    assert got == {"answered": 2, "total": 5, "percent": 40}


def test_no_answer_card_returns_none():
    assert parse_answer_card("<html><body>没有答题卡</body></html>") is None


class FakeHTTP:
    def __init__(self, html: str, fail: bool = False) -> None:
        self.html = html
        self.fail = fail
        self.calls = 0

    def get(self, url: str, **kw):
        self.calls += 1
        if self.fail:
            raise RuntimeError("模拟作业页打不开")
        return SimpleNamespace(text=self.html)


def _task(item_type: str, wid: int = 111) -> CanonicalTask:
    return CanonicalTask(
        provider="chaoxing", provider_course_id="c1", clazz_id="",
        item_type=item_type, provider_item_id=f"{item_type}:{wid}",
        title=f"任务{wid}",
        url=f"https://mooc1-api.chaoxing.com/mooc-ans/mooc2/work/task?workId={wid}&enc=abc",
    )


def test_refresh_only_homework_and_uses_cache(db):
    page = _page(_cards({1: "active", 2: "", 3: ""}))
    http = FakeHTTP(page)
    tasks = [_task("homework"), _task("exam", 222), _task("quiz", 333)]
    clock = iter([1000.0, 1001.0, 2000.0])

    first = refresh_homework_progress(db, http, tasks, now_fn=lambda: next(clock))
    assert first == {"refreshed": 1, "cached": 0, "failed": 0, "skipped": 2}
    assert tasks[0].raw_payload["progress"]["answered"] == 1
    assert tasks[0].raw_payload["progress"]["total"] == 3
    assert tasks[0].raw_payload["progress"]["percent"] == 33
    assert "progress" not in tasks[1].raw_payload   # 考试不读
    assert "progress" not in tasks[2].raw_payload   # 测验不读
    assert http.calls == 1

    second = refresh_homework_progress(db, http, tasks, now_fn=lambda: next(clock))
    assert second["cached"] == 1
    assert http.calls == 1                          # TTL 内不再请求


def test_progress_propagates_to_survivor(db):
    """通知源幸存者才在首页显示；work 源的进度必须补给同名的它。"""
    course = CanonicalCourse(provider="chaoxing", provider_course_id="c1",
                             clazz_id="", name="程序设计基础B")
    notice = CanonicalTask(
        provider="chaoxing", provider_course_id="c1", clazz_id="",
        item_type="homework", provider_item_id="notice:1", title="4-2作业")
    work = _task("homework", 666)
    work.title = "4-2作业"
    work.raw_payload["courseName"] = "程序设计基础B"  # all-task 真实载荷带课程名
    engine = SyncEngine(db, None, "任务")
    survivor = engine.push(course, notice)

    refresh_homework_progress(db, FakeHTTP(_page(_cards({1: "active", 2: ""}))),
                              [work], now_fn=lambda: 1000.0)
    engine.push(course, work)  # 同题弱源 → superseded
    n = propagate_homework_progress(db, [notice, work], [course])
    assert n >= 1

    row = db.get(SourceTask, survivor.source_task_id)
    progress = json.loads(row.raw_json)["raw_payload"]["progress"]
    assert progress["answered"] == 1
    assert progress["total"] == 2


def test_progress_survives_engine_push_in_raw_payload(db):
    """进度落在 CanonicalTask.raw_payload；dashboard 必须从这个层级读取。"""
    task = _task("homework", 555)
    refresh_homework_progress(db, FakeHTTP(_page(_cards({1: "active", 2: ""}))),
                              [task], now_fn=lambda: 1000.0)
    course = CanonicalCourse(provider="chaoxing", provider_course_id="c1",
                             clazz_id="", name="课程")
    result = SyncEngine(db, None, "任务").push(course, task)
    row = db.get(SourceTask, result.source_task_id)
    progress = json.loads(row.raw_json)["raw_payload"]["progress"]
    assert progress["answered"] == 1
    assert progress["total"] == 2
    assert progress["percent"] == 50


def test_refresh_failure_keeps_cached_progress(db):
    page = _page(_cards({1: "active", 2: "active"}))
    tasks = [_task("homework", 444)]
    clock = iter([1000.0, 2000.0])
    ok = refresh_homework_progress(db, FakeHTTP(page), tasks,
                                   now_fn=lambda: next(clock))
    assert ok["refreshed"] == 1
    before = dict(tasks[0].raw_payload["progress"])

    bad = refresh_homework_progress(db, FakeHTTP(page, fail=True), tasks,
                                    now_fn=lambda: next(clock))
    assert bad["failed"] == 1
    assert tasks[0].raw_payload["progress"] == before
