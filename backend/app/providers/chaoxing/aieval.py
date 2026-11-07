"""AI 实践（ai-evaluate）任务源。

发现路径（2026-11-07 实测）：AI 实践是独立于作业/考试/通知的第四套任务系统，
列表接口对纯 HTTP 不吐数据（浏览器上下文才渲染）；但详情接口完全可用：

  GET /mooc2-ans/ai-evaluate/v2/answer/load-data?courseid&clazzid&cpi&publishRelationUuid&recordUuid=
  → {"data": {"title", "startTime", "endTime", "answerCount", "scoreCount",
              "requirement", "taskEndedFlag", ...}}

提交判定：answerCount > 0（已作答）→ submitted。
入口发现采用「链接登记」：用户粘贴任务页 URL 一次，之后每轮自动刷新。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

from app.providers.chaoxing.client import ChaoxingHTTP
from app.providers.chaoxing.mapper import bj_to_utc
from app.schemas.canonical import CanonicalTask

log = logging.getLogger("cx.aieval")

URL_LOAD = "https://mooc2-ans.chaoxing.com/mooc2-ans/ai-evaluate/v2/answer/load-data"


def parse_aieval_url(url: str) -> dict | None:
    """从任意学习通 URL 提取 AI 实践参数（courseid/clazzid/cpi/publishRelationUuid）。"""
    m = re.search(r"courseid=(\d+).*?clazzid=(\d+)", url)
    if not m:
        return None
    cpi = re.search(r"cpi=(\d+)", url)
    uuid = re.search(r"publishRelationUuid=([0-9a-f-]{36})", url)
    if not uuid:
        return None
    return {
        "courseid": m.group(1), "clazzid": m.group(2),
        "cpi": cpi.group(1) if cpi else "", "publishRelationUuid": uuid.group(1),
    }


def load_aieval(http: ChaoxingHTTP, params: dict) -> dict | None:
    """拉取单个 AI 实践任务详情；失败返回 None。"""
    try:
        r = http.get(URL_LOAD, params={
            "courseid": params["courseid"], "clazzid": params["clazzid"],
            "cpi": params.get("cpi", ""),
            "publishRelationUuid": params["publishRelationUuid"], "recordUuid": ""})
        j = r.json()
        return j.get("data") if j.get("status") else None
    except Exception as e:  # noqa: BLE001
        log.warning("load-data 失败: %s", e)
        return None


def aieval_to_task(course_name: str, params: dict, data: dict) -> CanonicalTask:
    submitted = (data.get("answerCount") or 0) > 0 or (data.get("scoreCount") or 0) > 0
    desc = str(data.get("requirement") or "").strip()
    if data.get("scoreStandard"):
        desc = f"{desc} | 达标：{data['scoreStandard']}".strip(" |")
    return CanonicalTask(
        provider="chaoxing",
        provider_course_id=params["courseid"],
        clazz_id=params["clazzid"],
        item_type="homework",
        provider_item_id=f"aieval:{params['publishRelationUuid']}",
        title=str(data.get("title") or "AI实践任务")[:60],
        description=desc[:500] or None,
        due_at=bj_to_utc(str(data.get("endTime") or "")),
        publish_at=bj_to_utc(str(data.get("startTime") or "")),
        url=("https://mooc2-ans.chaoxing.com/mooc2-ans/ai-evaluate/v2/answer"
             f"?courseid={params['courseid']}&clazzid={params['clazzid']}"
             f"&cpi={params.get('cpi', '')}&publishRelationUuid={params['publishRelationUuid']}"),
        importance="normal",
        raw_payload={"source": "aieval", "submitted": submitted,
                     "answerCount": data.get("answerCount"),
                     "endTime_raw": data.get("endTime"),
                     "params": params, "courseName": course_name,
                     "data_title": data.get("title")},
    )
