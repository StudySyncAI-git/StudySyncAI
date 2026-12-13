"""通知中心采集 + 系统通知模板规则解析（V0.0 实测：作业/考试的**事实主源**）。

系统通知（发送人「学习通知」）正文为严格模板：
  课程名称：X作业名称：Y开始时间：2026-11-06 09:36结束时间：2026-11-10 23:55
  课程名称：X考试名称：Y开始时间：…结束时间：…考试形式：…
→ 确定性正则提取，零 AI 成本（PRD FR-2.1 第①级）。
老师手写通知不在本模块处理（走 V0.3 AI 解析管线，本阶段一律按 notice 入库）。
"""
from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime

from app.providers.chaoxing.client import ChaoxingHTTP
from app.providers.chaoxing.mapper import bj_noyear_to_utc, bj_to_utc
from app.schemas.canonical import CanonicalTask

log = logging.getLogger("cx.notices")

URL_NOTICELIST = "https://notice.chaoxing.com/pc/notice/getNoticeList"
URL_NOTICE_DETAIL = "https://notice.chaoxing.com/pc/notice/{uuid}/detail"
QUIZ_WORDS = ("章测", "小测", "测验", "随堂练", "测试")

_TIME = r"\d{4}-\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?"
_SHORT_TIME = r"\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?"
# 三种「发布型」系统通知模板（字段间无分隔符，非贪婪逐字段截取）
_T_HOMEWORK = re.compile(
    r"课程名称[:：](?P<course>.{1,40}?)作业名称[:：](?P<title>.{1,80}?)"
    rf"开始时间[:：](?P<start>{_TIME})结束时间[:：](?P<end>{_TIME})")
_T_EXAM = re.compile(
    r"课程名称[:：](?P<course>.{1,40}?)考试名称[:：](?P<title>.{1,80}?)"
    rf"开始时间[:：](?P<start>{_TIME})结束时间[:：](?P<end>{_TIME})")
# 2026-12 学习通新版「考试通知」模板：无课程名、无年份，时间只到秒：
#   试卷名称：第四章单元测验考试时间：12-10 12:00:00 至 12-16 22:00:00答题时长：9240分钟
# 旧版 _T_EXAM 完全不匹配 → 新考试全被当普通公告，已读后静默（考试消失的主因）。
_T_EXAM_V2 = re.compile(
    r"试卷名称[:：]\s*(?P<title>.{1,80}?)考试时间[:：]\s*"
    rf"(?P<start>{_SHORT_TIME})\s*至\s*(?P<end>{_SHORT_TIME})")


def notice_detail_url(raw: dict) -> str | None:
    """通知直达链接：uuid 是 $CACG$... 形式，直接拼进 detail 路径即可。"""
    uuid = str(raw.get("uuid") or "").strip()
    if not uuid:
        return None
    send_tag = raw.get("sendTag")
    send_tag = "0" if send_tag is None else str(send_tag)
    return f"{URL_NOTICE_DETAIL.format(uuid=uuid)}?sendTag={send_tag}&noticeIframe=true"


def _exam_content_meta(raw: dict) -> dict:
    """新版通知 extendParam.cparams 里带权威考试元数据（课程名/时间戳/examId）。"""
    ext = raw.get("extendParam")
    cparams = ext.get("cparams") if isinstance(ext, dict) else None
    if isinstance(cparams, str):
        try:
            cparams = json.loads(cparams)
        except (ValueError, TypeError):
            return {}
    if not isinstance(cparams, dict):
        return {}
    content = (cparams.get("funConfig") or {}).get("content") or {}
    return content if isinstance(content, dict) else {}


def _meta_utc(content: dict, key: str):
    """cparams 时间戳是毫秒 epoch（UTC），优先用它，避免无年份推断跨年出错。"""
    v = content.get(key)
    if not v:
        return None
    try:
        return datetime.fromtimestamp(int(v) / 1000, tz=UTC)
    except (ValueError, TypeError, OverflowError, OSError):
        return None

# 状态事件（V0.4 变更检测用；本阶段仅识别并跳过创建）
STATUS_EVENTS = {"作业打回通知": "returned", "作业结束提醒": "deadline_soon",
                 "互评开始通知": "peer_review_start", "互评结束通知": "peer_review_end",
                 # 2026-12 实测：「考试提醒通知」正文也带完整试卷模板，
                 # 不先拦掉会因 idCode 不同而重复建同一场考试。
                 "考试提醒通知": "exam_reminder"}


def fetch_notices(http: ChaoxingHTTP, pages: int = 1) -> list[dict]:
    """拉取通知（默认最新 1 页 20 条；翻页用 lastValue）。"""
    items: list[dict] = []
    last_id = ""
    for _ in range(pages):
        r = http.post(URL_NOTICELIST, data={
            "type": 0, "notice_type": 0, "lastValue": last_id, "sort": 0,
            "folderUUID": "", "kw": "", "startTime": "", "endTime": "",
            "gKw": "", "gName": "", "year": "", "tag": "", "fidsCode": "",
            "filterSenderPuids": "", "filterTags": ""})
        j = r.json()
        if not j.get("status"):
            raise RuntimeError(f"通知接口返回失败: {str(j.get('msg'))[:120]}")
        data = j.get("notices") or {}
        page_items = data.get("list") or []
        items.extend(page_items)
        last_id = data.get("lastGetId") or ""
        if data.get("lastPage") or not page_items:
            break
    return items


def notice_to_task(raw: dict) -> tuple[CanonicalTask | None, str | None]:
    """单条通知 → (CanonicalTask, status_event)。

    - 作业/考试发布型系统通知 → (CanonicalTask, None)；课程名在 raw_payload.courseName
    - 状态事件（打回/催交/互评）→ (None, event名)
    - 其他（含老师手写通知）→ (CanonicalTask[notice], None)，入库不进待办
    """
    title = (raw.get("title") or "").strip()
    # 实测：字段间以 \r/\n 分隔（网页展示无感，原文有）——归一化后再匹配模板
    content = re.sub(r"[\r\n\t]", "", raw.get("content") or "").strip()
    provider_item_id = str(raw.get("idCode") or raw.get("uuid") or "")
    send_time = bj_to_utc(raw.get("sendTime") or "")

    def base_task(item_type: str, name: str, desc: str | None) -> CanonicalTask:
        # isread：用户是否已在学习通读过——已读通知一律静默（产品规则：
        # 「已经看过的通知就不要再来了」，未读的才允许 AI 分类进任务）
        viewed = str(raw.get("isread", "0")) == "1"
        return CanonicalTask(
            provider="chaoxing", provider_course_id="", clazz_id="",
            item_type=item_type, provider_item_id=provider_item_id,
            title=name, description=desc,
            url=notice_detail_url(raw),
            publish_at=send_time,
            importance="high" if item_type == "exam" else "normal",
            raw_payload={"title": title, "content": content,
                         "sender": raw.get("createrName", ""),
                         "toclazzs": raw.get("toclazzs"),
                         "sendTime": raw.get("sendTime", ""),
                         "viewed": viewed})

    # 状态事件优先判定：打回/催交/互评类通知正文也含完整发布模板，
    # 若先走模板匹配会把同一作业重复建任务（V0.4 将按 course+title 关联原任务）
    if title in STATUS_EVENTS:
        return None, STATUS_EVENTS[title]

    m = _T_HOMEWORK.search(content)
    if m:
        t = base_task("homework", m["title"].strip(),
                      f"课程：{m['course'].strip()}")
        t.due_at = bj_to_utc(m["end"])          # 作业截止 = 结束时间
        t.publish_at = bj_to_utc(m["start"]) or send_time
        t.raw_payload["courseName"] = m["course"].strip()
        return t, None

    m = _T_EXAM.search(content)
    if m:
        t = base_task("exam", m["title"].strip(),
                      f"考试时间：{m['start']} 至 {m['end']}")
        t.exam_start_at = bj_to_utc(m["start"])
        t.exam_end_at = bj_to_utc(m["end"])
        _finalize_exam(t, content, m["course"].strip())
        return t, None

    m = _T_EXAM_V2.search(content)
    if m:
        meta = _exam_content_meta(raw)
        name2 = str(meta.get("title") or m["title"]).strip()
        item_type = "quiz" if any(w in name2 for w in QUIZ_WORDS) else "exam"
        t = base_task(item_type, name2,
                      f"考试时间：{m['start']} 至 {m['end']}"
                      + ("（新版通知模板）" if not meta else ""))
        # cparams 的毫秒时间戳最准；缺失时按通知发布时间推年份（跨年自动 +1）
        t.exam_start_at = (_meta_utc(meta, "startTime")
                           or bj_noyear_to_utc(m["start"], send_time))
        t.exam_end_at = (_meta_utc(meta, "endTime")
                         or bj_noyear_to_utc(m["end"], send_time))
        _finalize_exam(t, content, str(meta.get("courseName") or "").strip())
        key = str(meta.get("key") or "")
        if "-" in key:
            exam_id, class_id = key.split("-", 1)
            t.raw_payload["examId"] = exam_id
            t.raw_payload["classId"] = class_id
        if meta.get("courseId"):
            t.raw_payload["courseId"] = str(meta["courseId"])
        return t, None

    return base_task("notice", title or content[:40] or "(无标题)",
                     content[:500] or None), None


def _finalize_exam(t: CanonicalTask, content: str, course: str) -> None:
    """考试时间窗 → due / 自主考试判定（两个模板共用同一套 FR-3.10 规则）。"""
    self_paced = "自主" in content or (
        t.exam_start_at and t.exam_end_at
        and (t.exam_end_at - t.exam_start_at).total_seconds() > 12 * 3600)
    t.due_at = t.exam_end_at if (self_paced and t.exam_end_at) else t.exam_start_at
    t.raw_payload["courseName"] = course
    t.raw_payload["exam_mode"] = "self_paced" if self_paced else "fixed"
