"""作业答题卡进度（只读）。

数据源：学习通作业作答页右侧的答题卡（#topicNumberScroll）。页面 CSS 语义：
  li.active  = 已作答（浅蓝）
  li.current = 当前正在看的那题（深蓝，**不算已答**）
  li 无 class = 未作答（蓝色描边）

截图核对：判断题 1 深蓝(current)、2 浅蓝(active)、3~5 描边；
单选题 6~8、计算题 9 描边 → 1/9 已答。

只在 homework 类型上调用，exam/quiz 一律不读取。答题内容本身不解析，
只数答题卡格子；页面另带隐藏答案输入框，作为 active class 缺失时的兜底。
"""
from __future__ import annotations

import html as html_mod
import json
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models import UserSetting
from app.providers.chaoxing.client import ChaoxingHTTP
from app.schemas.canonical import CanonicalTask

log = logging.getLogger("cx.homework_progress")

DESKTOP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

CACHE_PREFIX = "hwprogress:"
CACHE_TTL_SECONDS = 600  # 10 分钟；与默认轮询周期一致

_CARD_RE = re.compile(
    r'(<li\b[^>]*\bid=["\']answerSheet(\d+)["\'][^>]*>)(.*?)</li>', re.S | re.I)
_CLASS_RE = re.compile(r'\bclass\s*=\s*(["\'])(.*?)\1', re.S | re.I)
_INPUT_RE = re.compile(r'<input\b[^>]*\bid=["\']answer(\d+)["\'][^>]*>', re.I)
_TEXTAREA_RE = re.compile(
    r'<textarea\b[^>]*\bid=["\']answer(\d+)["\'][^>]*>(.*?)</textarea>', re.S | re.I)
_VALUE_RE = re.compile(r'\bvalue\s*=\s*(["\'])(.*?)\1', re.S | re.I)
_WORK_ID_RE = re.compile(r"[?&]workId=(\d+)")

_SKIP_KEYS = {"type", "name", "id", "qid", "questionId", "index",
              "score", "minWordCount", "grade", "subject"}


def _json_has_text(value: Any) -> bool:
    """判断隐藏答案 JSON 里是否真有作答内容（忽略 type/name 等元数据）。"""
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple)):
        return any(_json_has_text(v) for v in value)
    if isinstance(value, dict):
        for k, v in value.items():
            if k in _SKIP_KEYS:
                continue
            if _json_has_text(v):
                return True
    return False


def _has_answer(raw: str | None) -> bool:
    v = html_mod.unescape(raw or "").strip()
    if not v:
        return False
    if v[0] in "[{":
        try:
            return _json_has_text(json.loads(v))
        except (ValueError, TypeError):
            return True  # 非标准 JSON 但非空 → 视作已答
    return True


def _collect_hidden_answers(page_html: str) -> dict[int, bool]:
    """隐藏域 <input id="answer{题ID}" value="..."> / <textarea id="answer...">。"""
    found: dict[int, bool] = {}
    for m in _INPUT_RE.finditer(page_html):
        qid = int(m.group(1))
        vm = _VALUE_RE.search(m.group(0))
        found[qid] = found.get(qid, False) or _has_answer(vm.group(2) if vm else "")
    for m in _TEXTAREA_RE.finditer(page_html):
        qid = int(m.group(1))
        text = re.sub(r"<[^>]+>", "", m.group(2))
        found[qid] = found.get(qid, False) or _has_answer(text)
    return found


def parse_answer_card(page_html: str) -> dict[str, int] | None:
    """从作业作答页 HTML 解析 {answered,total,percent}；没有答题卡返回 None。"""
    cards = _CARD_RE.findall(page_html)
    if not cards:
        return None
    hidden = _collect_hidden_answers(page_html)
    answered = 0
    for tag, qid, _inner in cards:
        cm = _CLASS_RE.search(tag)
        classes = set(cm.group(2).split()) if cm else set()
        # active = 已答；current 只是当前定位，不能算已答
        if "active" in classes or hidden.get(int(qid), False):
            answered += 1
    total = len(cards)
    return {
        "answered": min(answered, total),
        "total": total,
        "percent": round(answered * 100 / total),
    }


def _load_cache(db: Session, key: str) -> dict | None:
    row = db.get(UserSetting, key)
    if not row or not row.value:
        return None
    try:
        data = json.loads(row.value)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _save_cache(db: Session, key: str, data: dict) -> None:
    db.merge(UserSetting(key=key, value=json.dumps(data, ensure_ascii=False)))


def _public(progress: dict) -> dict:
    return {k: progress[k] for k in ("answered", "total", "percent", "checked_at")
            if k in progress}


def refresh_homework_progress(
    db: Session,
    http: ChaoxingHTTP,
    tasks: list[CanonicalTask],
    ttl_seconds: int = CACHE_TTL_SECONDS,
    now_fn: Callable[[], float] = time.time,
) -> dict[str, int]:
    """批量刷新待办作业的答题卡进度，写回 raw_payload['progress']。

    考试/测验/通知/手动任务全部跳过；提交完成的作业也不再读（进度视为 100%）。
    单条失败不影响整轮采集：保留旧缓存，没有缓存就不显示。
    """
    stats = {"refreshed": 0, "cached": 0, "failed": 0, "skipped": 0}
    for task in tasks:
        if task.item_type != "homework" or task.provider != "chaoxing":
            stats["skipped"] += 1
            continue
        if task.raw_payload.get("submitted"):
            stats["skipped"] += 1
            continue
        m = _WORK_ID_RE.search(task.url or "")
        if not m:
            stats["skipped"] += 1
            continue
        work_id = m.group(1)
        key = f"{CACHE_PREFIX}{work_id}"
        cached = _load_cache(db, key)
        now = now_fn()
        if cached and now - float(cached.get("checked_ts") or 0) < ttl_seconds:
            task.raw_payload["progress"] = _public(cached)
            stats["cached"] += 1
            continue
        try:
            r = http.get(task.url, headers={"User-Agent": DESKTOP_UA})
            parsed = parse_answer_card(r.text)
        except Exception as e:  # noqa: BLE001 — 单个作业打不开不能拖垮整轮
            log.warning("作业答题卡读取失败 work=%s: %s", work_id, e)
            parsed = None
        if parsed is None:
            if cached:
                task.raw_payload["progress"] = _public(cached)
            else:
                task.raw_payload.pop("progress", None)
            stats["failed"] += 1
            continue
        parsed["checked_ts"] = now
        parsed["checked_at"] = datetime.fromtimestamp(now, UTC).astimezone().isoformat(
            timespec="seconds")
        _save_cache(db, key, parsed)
        task.raw_payload["progress"] = _public(parsed)
        stats["refreshed"] += 1
    db.commit()
    return stats
