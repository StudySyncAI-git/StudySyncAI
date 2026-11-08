"""通知中心采集 + 系统通知模板规则解析（V0.0 实测：作业/考试的**事实主源**）。

系统通知（发送人「学习通知」）正文为严格模板：
  课程名称：X作业名称：Y开始时间：2026-11-06 09:36结束时间：2026-11-10 23:55
  课程名称：X考试名称：Y开始时间：…结束时间：…考试形式：…
→ 确定性正则提取，零 AI 成本（PRD FR-2.1 第①级）。
老师手写通知不在本模块处理（走 V0.3 AI 解析管线，本阶段一律按 notice 入库）。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

from app.providers.chaoxing.client import ChaoxingHTTP
from app.providers.chaoxing.mapper import bj_to_utc
from app.schemas.canonical import CanonicalTask

log = logging.getLogger("cx.notices")

URL_NOTICELIST = "https://notice.chaoxing.com/pc/notice/getNoticeList"

_TIME = r"\d{4}-\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?"
# 两种「发布型」系统通知模板（字段间无分隔符，非贪婪逐字段截取）
_T_HOMEWORK = re.compile(
    r"课程名称[:：](?P<course>.{1,40}?)作业名称[:：](?P<title>.{1,80}?)"
    rf"开始时间[:：](?P<start>{_TIME})结束时间[:：](?P<end>{_TIME})")
_T_EXAM = re.compile(
    r"课程名称[:：](?P<course>.{1,40}?)考试名称[:：](?P<title>.{1,80}?)"
    rf"开始时间[:：](?P<start>{_TIME})结束时间[:：](?P<end>{_TIME})")

# 状态事件（V0.4 变更检测用；本阶段仅识别并跳过创建）
STATUS_EVENTS = {"作业打回通知": "returned", "作业结束提醒": "deadline_soon",
                 "互评开始通知": "peer_review_start", "互评结束通知": "peer_review_end"}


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
        # FR-3.10 修正：区分考试形态——
        #   固定时段考试（窗口 ≤ 12h，如期末两小时卷）→ due = 开考时间（开考即无法准备）
        #   自主考试/长窗口（章测等，或注明「自主考试」）→ due = 窗口关闭时间
        self_paced = "自主" in content or (
            t.exam_start_at and t.exam_end_at
            and (t.exam_end_at - t.exam_start_at).total_seconds() > 12 * 3600)
        t.due_at = t.exam_end_at if (self_paced and t.exam_end_at) else t.exam_start_at
        t.raw_payload["courseName"] = m["course"].strip()
        t.raw_payload["exam_mode"] = "self_paced" if self_paced else "fixed"
        return t, None

    return base_task("notice", title or content[:40] or "(无标题)",
                     content[:500] or None), None
