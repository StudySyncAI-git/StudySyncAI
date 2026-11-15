"""全量作业列表「我的作业」（V1.2.7 重写，用户提供接口）：提交状态的权威数据源。

接口：GET https://mooc1-api.chaoxing.com/mooc2/work/all-task（手机 App UA）
  - 每条 <li> 带：作业名 / 提交状态（未提交·已完成·待批阅·已互评·已过期）/
    《课程名》 / 剩余时间 / data 链接（courseId+classId+cpi+workId+enc+answerId）
  - data 链接里的 courseId/classId 让任务直接挂到真课程行（绕开同名双课程行
    的挂靠歧义）；workId 全局唯一，做稳定身份
  - 只回一页 20 条（?page= 被服务端无视，翻页走前端 JS 另一套参数）——
    按截止排序，覆盖全部未提交 + 近期历史，够用；再往前的旧作业无意义
  - 旧源 work/stu-work（H5 聚合页）解析脆、无课程 ID，已弃用

链接稳定性：enc/answerId 每次提交会变，而 url 参与 content_hash——
只保留 courseId/classId/cpi/workId 拼稳定链接，避免每轮 hash 漂移。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlsplit

from app.providers.chaoxing.client import ChaoxingHTTP
from app.schemas.canonical import CanonicalTask

log = logging.getLogger("cx.homework")

URL_ALL_TASK = "https://mooc1-api.chaoxing.com/mooc2/work/all-task"

MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 "
             "com.ssreader.ChaoXingStudy/ChaoXingStudy_3_4_8_ios_phone")

_LI_RES = re.compile(r'<li onclick="goTask\(this\);".*?</li>', re.S)
_URL_RES = re.compile(r'data="([^"]+)"')
_TITLE_RES = re.compile(r'overHidden2 fl">([^<]+)</p>')
_STATUS_RES = re.compile(r'stuStatus[^>]*>([^<]+)</span>')
_COURSE_RES = re.compile(r'courseName">《([^》]+)》')
_REMAIN_RES = re.compile(r"剩余(\d+)小时(\d+)分钟")

# 已互评 = 提交且互评完成；已过期不算提交（交给截止过滤终结）
_SUBMITTED_STATES = {"已完成", "待批阅", "已互评"}


def _clean_course(raw: str) -> str:
    """去掉《》、截断省略号；全角括号转半角以便与课程表匹配。"""
    s = raw.replace("《", "").replace("》", "")
    s = re.sub(r"[.]{2,}|…+$", "", s).strip()
    return s.translate(str.maketrans("（）", "()"))


def _stable_link(data_url: str, q: dict[str, str]) -> str:
    """data 链接去掉易变参数（enc/answerId），保留身份参数。"""
    keep = [(k, v) for k, v in q.items() if k in ("courseId", "classId", "cpi", "workId")]
    qs = "&".join(f"{k}={v}" for k, v in keep)
    base = urlsplit(data_url)
    return f"https://mooc1-api.chaoxing.com{base.path}?{qs}"


def fetch_homework_status(http: ChaoxingHTTP) -> list[CanonicalTask]:
    r = http.get(URL_ALL_TASK, headers={"User-Agent": MOBILE_UA})
    items: list[CanonicalTask] = []
    seen: set[str] = set()
    for li in _LI_RES.findall(r.text):
        m_url = _URL_RES.search(li)
        m_title = _TITLE_RES.search(li)
        m_status = _STATUS_RES.search(li)
        if not (m_url and m_title and m_status):
            continue
        q = dict(parse_qsl(urlsplit(m_url.group(1)).query))
        work_id = q.get("workId", "")
        name = m_title.group(1).strip()
        if not work_id or not name or len(name) > 80 or work_id in seen:
            continue
        seen.add(work_id)
        state = m_status.group(1).strip()
        submitted = state in _SUBMITTED_STATES
        remain = _REMAIN_RES.search(li)
        due = None
        if remain:
            h, mi = int(remain.group(1)), int(remain.group(2))
            span = timedelta(hours=min(h, 24 * 180), minutes=mi)  # 上限 180 天
            due = datetime.now(timezone.utc) + span
        m_course = _COURSE_RES.search(li)
        items.append(CanonicalTask(
            provider="chaoxing",
            provider_course_id=q.get("courseId", ""),
            clazz_id=q.get("classId", ""),
            item_type="homework", provider_item_id=f"work:{work_id}",
            title=name[:60],
            description=f"作业列表 · {state}",
            url=_stable_link(m_url.group(1), q),
            due_at=due, importance="normal",
            raw_payload={"submitted": submitted, "submit_state": state,
                         "courseName": _clean_course(m_course.group(1)) if m_course else "",
                         "workId": work_id}))
    log.info("全量作业列表：%d 条（已交 %d）", len(items),
             sum(1 for i in items if i.raw_payload["submitted"]))
    return items
