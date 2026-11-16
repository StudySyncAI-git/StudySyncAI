"""课程进度看板数据（V1.4，只读）。

拿得到（全部只读 GET）：
- 章节结构：gas/knowledge 树（layer=1 章 / layer≥2 知识点）
- 任务点统计：知识点卡片附件里带 jobid/_jobid 的就是任务点
  （视频 insertvideo / 文档 insertdoc / 其他），按需扫描后缓存
  ——约 1 请求/知识点（ChaoxingHTTP 内建限速），一门课约 1 分钟
- 作业提交率 / 未交考试：V1.2.7 的 all-task 与 examlist 现成数据

拿不到（诚实声明）：视频观看百分比/任务点完成状态——平台只把它开放给
播放器的上报握手（reportUrl/initdata 带签名），模拟那条链路正是刷课
工具的核心技术，StudySync 红线不碰。本看板的「进度」= 结构 + 提交状态。
"""
from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime

from app.knowledge.chapters import _enter_course, _extract_marg_attachments
from app.models import Course, UserSetting
from app.providers.chaoxing.client import ChaoxingHTTP

log = logging.getLogger("cx.progress")

URL_TREE = "https://mooc1-api.chaoxing.com/gas/knowledge"
URL_CARDS = "https://mooc1.chaoxing.com/knowledge/cards"
from app.providers.chaoxing.homework import MOBILE_UA  # noqa: E402  树接口必须手机 UA

MAX_NODES = 120  # 防失控：单课最多扫的知识点数（对齐 1.2.2 章节采集）


def fetch_tree_all(http: ChaoxingHTTP, course) -> tuple[int, list[dict]]:
    """(章数 layer=1, 知识点列表 layer≥2)——chapters.fetch_chapter_tree 只回知识点，这里要全树。"""
    entry = _enter_course(http, course)
    r = http.get(URL_TREE, params={
        "courseid": course.provider_course_id, "clazzid": course.clazz_id,
        "cpi": entry.get("cpi") or "", "ut": "s",
        "fields": "id,name,layer", "time": str(int(time.time() * 1000))},
        headers={"User-Agent": MOBILE_UA})
    if r.status_code != 200:
        raise RuntimeError(f"章节树接口返回 {r.status_code}")
    data = json.loads(r.text).get("data", [])
    nodes = [x for x in data if x.get("id")]
    chapters = sum(1 for x in nodes if str(x.get("layer")) == "1")
    kbs = [x for x in nodes if str(x.get("layer")) != "1"]
    return chapters, kbs


def node_taskpoints(http: ChaoxingHTTP, course, node: dict) -> dict[str, int]:
    """单个知识点的任务点统计（带 jobid 的附件才计）。"""
    entry = _enter_course(http, course)
    r = http.get(URL_CARDS, params={
        "knowledgeid": node["id"], "courseid": course.provider_course_id,
        "clazzid": course.clazz_id, "cpi": entry.get("cpi") or "",
        "num": "0", "isTar": "false", "hasPreview": "false"})
    stats = {"video": 0, "document": 0, "other": 0}
    for att in _extract_marg_attachments(r.text):
        prop = att.get("property")
        if isinstance(prop, str):
            try:
                prop = json.loads(prop)
            except (ValueError, TypeError):
                continue
        if not isinstance(prop, dict) or not ("jobid" in prop or "_jobid" in prop):
            continue  # 非任务点（普通附件不计）
        t = att.get("type")
        stats["video" if t == "video" else "document" if t == "document" else "other"] += 1
    return stats


def scan_course(http: ChaoxingHTTP, course) -> dict:
    """整课扫描：章节/知识点/任务点统计（约 1 分钟，调用方负责提示耗时）。"""
    chapters, kbs = fetch_tree_all(http, course)
    total = {"video": 0, "document": 0, "other": 0}
    for node in kbs[:MAX_NODES]:
        try:
            s = node_taskpoints(http, course, node)
            for k in total:
                total[k] += s[k]
        except Exception as e:  # noqa: BLE001
            log.warning("知识点统计失败 %s: %s", node.get("name"), e)
    total["total"] = sum(total.values())
    return {
        "chapters": chapters,
        "knowledge": len(kbs),
        "taskpoints": total,
        "scanned_kbs": min(len(kbs), MAX_NODES),
        "scanned_at": datetime.now(UTC).astimezone().isoformat(timespec="seconds"),
    }


def save_scan(db, course_id: int, result: dict) -> None:
    db.merge(UserSetting(key=f"progress:{course_id}",
                         value=json.dumps(result, ensure_ascii=False)))
    db.commit()


def load_scan(db, course_id: int) -> dict | None:
    row = db.get(UserSetting, f"progress:{course_id}")
    if not row or not row.value:
        return None
    try:
        return json.loads(row.value)
    except (ValueError, TypeError):
        return None
