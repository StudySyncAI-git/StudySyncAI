"""AI 实践作业补采（消息/通知里的 ai-evaluate 链接）。

背景（用户实测）：AI 实践作业不出现在 mooc2/work/all-task 作业列表，只出现在
收件箱/消息里，且链接形如：
  https://mooc2-ans.chaoxing.com/mooc2-ans/ai-evaluate/v2/answer?courseid=...&clazzid=...&cpi=...&publishRelationUuid=...
本模块做两件事：
  1. 从消息（notices）正文里自行识别「是否为作业」——命中 ai-evaluate 链接即按作业处理；
  2. 用公开的 load-data 接口补齐标题、起止时间与要求，产出与作业列表同形态的 CanonicalTask。
"""
from __future__ import annotations

import html as html_mod
import logging
import re
from urllib.parse import parse_qsl, urlsplit

from app.providers.chaoxing.client import ChaoxingHTTP
from app.providers.chaoxing.mapper import bj_to_utc
from app.schemas.canonical import CanonicalCourse, CanonicalTask

log = logging.getLogger("cx.ai_practice")

URL_LOAD_DATA = "https://mooc2-ans.chaoxing.com/mooc2-ans/ai-evaluate/v2/answer/load-data"
_URL_RE = re.compile(r"https?://[^\s<>\"']*ai-evaluate[^\s<>\"']*", re.I)
# 消息文本里「AI实践」+ 作业语义但没直接链接的，也记一笔日志便于人工核对
_HOMEWORK_HINT = re.compile(r"(作业|任务|提交|截止|实践报告|课程报告)")


def _answer_url(text: str) -> str:
    raw = html_mod.unescape(text or "")
    m = _URL_RE.search(raw)
    return m.group(0).rstrip(".,;)】》\"'") if m else ""


def parse_extra_urls(text: str) -> list[str]:
    """设置页手工填写的 AI 实践链接：换行/空白/逗号分隔均可。"""
    if not text:
        return []
    parts = re.split(r"[\s,，;；]+", str(text))
    return [p for p in parts if _URL_RE.fullmatch(p)]


def is_homework_message(raw: dict) -> bool:
    """消息是否为作业：带 AI 实践作答链接的一律算；无链接不臆造任务。"""
    text = f"{raw.get('title', '')} {raw.get('content', '')}"
    return bool(_answer_url(text))


def task_from_url(http: ChaoxingHTTP, url: str,
                  courses: list[CanonicalCourse]) -> CanonicalTask | None:
    q = dict(parse_qsl(urlsplit(url).query))
    uuid = (q.get("publishRelationUuid") or "").strip()
    if not uuid:
        return None
    referer = url
    try:
        r = http.get(URL_LOAD_DATA, params=q, headers={
            "Referer": referer, "X-Requested-With": "XMLHttpRequest"})
        data = (r.json() or {}).get("data") or {}
    except Exception as e:  # noqa: BLE001 — 单条失败不影响其他任务
        log.warning("AI 实践任务详情拉取失败（%s）：%s", uuid[:8], e)
        data = {}
    title = str(data.get("title") or "").strip()
    if not title:
        return None
    course = next((c for c in courses
                   if str(c.provider_course_id) == q.get("courseid", "")), None)
    req = str(data.get("requirement") or "").replace("\r", "").strip()
    return CanonicalTask(
        provider="chaoxing",
        provider_course_id=q.get("courseid", ""),
        clazz_id=q.get("clazzid", ""),
        item_type="homework",
        provider_item_id=f"aipractice:{uuid}",
        title=title[:60],
        description=(req[:400] or "AI 实践作业（来自消息）"),
        url=url,
        due_at=bj_to_utc(str(data.get("endTime") or "")),
        publish_at=bj_to_utc(str(data.get("startTime") or "")),
        importance="normal",
        raw_payload={
            "source": "message:ai_practice",
            "courseName": course.name if course else "",
            "publishRelationUuid": uuid,
            "submitted": bool(data.get("answerRecords")) or str(
                data.get("taskEndedFlag")) == "1",
            "submit_state": "AI实践",
            "workId": f"aipractice-{uuid[:8]}",
        },
    )


def fetch_ai_practice(http: ChaoxingHTTP, notices: list[dict],
                      courses: list[CanonicalCourse]) -> list[CanonicalTask]:
    """从消息列表里找 AI 实践作业，按 publishRelationUuid 去重。"""
    urls: dict[str, str] = {}
    for raw in notices:
        if not is_homework_message(raw):
            # 仅记录线索：老师口头说「在 AI 实践里提交」但没有链接，不建任务
            text = f"{raw.get('title', '')} {raw.get('content', '')}"
            if "AI实践" in text and _HOMEWORK_HINT.search(text):
                log.debug("消息提及 AI 实践但无直达链接：%s", raw.get("title"))
            continue
        url = _answer_url(f"{raw.get('title', '')} {raw.get('content', '')}")
        q = dict(parse_qsl(urlsplit(url).query))
        uuid = q.get("publishRelationUuid") or url
        urls.setdefault(uuid, url)
    tasks: list[CanonicalTask] = []
    for _uuid, url in urls.items():
        t = task_from_url(http, url, courses)
        if t is not None:
            tasks.append(t)
    log.info("消息中的 AI 实践作业：%d 条（候选链接 %d）", len(tasks), len(urls))
    return tasks
