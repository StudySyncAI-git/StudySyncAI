"""手机端「我的作业」聚合接口：作业提交状态的权威数据源（V0.2 遗留问题终结）。

接口：GET https://mooc1-api.chaoxing.com/work/stu-work（微信公众号服务 Tab 的 H5 页）
  - 必须用手机 App UA（桌面 UA 可能被拒）
  - 无需课程参数，返回全部在册作业
  - 每条：作业名 + 状态（已完成/未提交/待批阅）+ 《课程名》+ 剩余时间
来源致谢：xsk666/xxt_work_notice 的接口情报。
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone

from app.providers.chaoxing.client import ChaoxingHTTP
from app.schemas.canonical import CanonicalTask

log = logging.getLogger("cx.homework")

URL_STU_WORK = "https://mooc1-api.chaoxing.com/work/stu-work"

MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 "
             "com.ssreader.ChaoXingStudy/ChaoXingStudy_3_4_8_ios_phone")

_STATUS_RES = re.compile(r"(已完成|未提交|待批阅|已过期)")
_COURSE_RES = re.compile(r"《([^》]+)》")
_REMAIN_RES = re.compile(r"剩余(\d+)小时(\d+)分钟")


def _clean_course(raw: str) -> str:
    """去掉《》、截断省略号；全角括号转半角以便与课程表匹配。"""
    s = raw.replace("《", "").replace("》", "")
    s = re.sub(r"[.]{2,}|…+$", "", s).strip()
    return s.translate(str.maketrans("（）", "()"))


def fetch_homework_status(http: ChaoxingHTTP) -> list[CanonicalTask]:
    r = http.get(URL_STU_WORK, headers={"User-Agent": MOBILE_UA})
    items: list[CanonicalTask] = []
    for li in re.findall(r"<li[^>]*>([\s\S]*?)</li>", r.text):
        if "fr" not in li:
            continue
        remain = _REMAIN_RES.search(li)
        m_status = _STATUS_RES.search(li)
        m_course = _COURSE_RES.search(li)
        if not m_status:
            continue
        text = re.sub(r"<[^>]+>", " ", li)
        text = re.sub(r"\s+", " ", text).strip()
        # 作业名 = 状态词之前的第一个文本段
        name = text.split(m_status.group(1))[0].strip().strip("·| ")
        if not name or len(name) > 80:
            continue
        status = m_status.group(1)
        submitted = status in ("已完成", "待批阅")  # 待批阅=已交待改
        due = None
        if remain:
            h, mi = int(remain.group(1)), int(remain.group(2))
            span = timedelta(hours=min(h, 24 * 180), minutes=mi)  # 上限180天
            due = datetime.now(timezone.utc) + span
        course = _clean_course(m_course.group(1)) if m_course else ""
        pid = "mwork:" + hashlib.sha1(f"{course}|{name}".encode()).hexdigest()[:16]
        items.append(CanonicalTask(
            provider="chaoxing", provider_course_id="", clazz_id="",
            item_type="homework", provider_item_id=pid,
            title=name[:60],
            description=f"手机作业列表 · {status}",
            due_at=due,
            importance="normal",
            raw_payload={"submitted": submitted, "submit_state": status,
                         "courseName": course, "remaining": remain.group(0) if remain else ""}))
    log.info("手机作业列表：%d 条（已交 %d）", len(items),
             sum(1 for i in items if i.raw_payload["submitted"]))
    return items
