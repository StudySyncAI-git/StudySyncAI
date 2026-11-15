"""考试列表采集（接口清单 §3.3：字段质量最高，含年份时间窗/时长/状态）。"""
from __future__ import annotations

import hashlib
import html as html_mod
import logging
import re

from app.providers.chaoxing.client import ChaoxingHTTP
from app.providers.chaoxing.mapper import bj_to_utc
from app.schemas.canonical import CanonicalTask

URL_EXAMLIST = "https://mooc1-api.chaoxing.com/exam-ans/exam/test/examcode/examlist"

log = logging.getLogger("cx.exams")

# 名称含这些词归为「测验」而非「考试」（PRD FR-1.7）
_QUIZ_WORDS = ("章测", "小测", "测验", "随堂练")


def parse_exam_rows(html: str) -> list[list[str]]:
    rows = []
    for row in re.findall(r'<tr[^>]*class="dataTr"[^>]*>([\s\S]*?)</tr>', html):
        tds = [html_mod.unescape(re.sub(r"<[^>]+>", "", td)).strip()
               for td in re.findall(r"<td[^>]*>([\s\S]*?)</td>", row)]
        if len(tds) >= 9:
            rows.append(tds)
    return rows


def row_to_task(row: list[str]) -> CanonicalTask | None:
    """考试表行 → CanonicalTask。

    实测列序：[序号, 名称, '2026-11-06 18:00 至 2026-11-08 23:59', 时长分, 状态,
              提交状态, 分数?, 来源, 操作]
    该接口无稳定业务 ID → 以「名称+时间窗」哈希作 provider_item_id。
    """
    if len(row) < 9:
        return None
    name = row[1].strip()
    m = re.search(r"(\d{4}-\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?)\s*至\s*"
                  r"(\d{4}-\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?)", row[2])
    if not name or not m:
        return None
    start, end = bj_to_utc(m.group(1)), bj_to_utc(m.group(2))
    item_type = "quiz" if any(w in name for w in _QUIZ_WORDS) else "exam"
    status = row[4].strip()
    submit_state = row[5].strip()
    # 提交状态（第 6 列，实测值：未交 / 已交）：已提交的不再进待办
    submitted = ("已交" in submit_state) or ("已完成" in submit_state)
    provider_item_id = "examlist:" + hashlib.sha1(
        f"{name}|{m.group(1)}|{m.group(2)}".encode()).hexdigest()[:16]
    # 窗口 >12h 视为自主考试（章测类）：due = 窗口关闭；固定时段考试 due = 开考
    self_paced = (end - start).total_seconds() > 12 * 3600
    return CanonicalTask(
        provider="chaoxing", provider_course_id="", clazz_id="",
        item_type=item_type, provider_item_id=provider_item_id,
        title=name,
        description=f"{row[3]}分钟 | 状态：{status} | 提交：{submit_state}",
        due_at=end if self_paced else start,
        exam_start_at=start, exam_end_at=end,
        importance="normal" if item_type == "quiz" else "high",
        raw_payload={"row": row, "submitted": submitted,
                     "submit_state": submit_state,
                     "exam_mode": "self_paced" if self_paced else "fixed"})


def fetch_exams(http: ChaoxingHTTP) -> list[CanonicalTask]:
    """考试列表（V1.2.7：改 POST 表单，status=-1 拉全部状态）。

    踩坑（2026-11-15 实测）：GET 裸访问只回「未交」筛选下的空表——
    页面是 POST #formdata 表单驱动（status/-1=全部 1=未交 3=已完成 4=待批阅）。
    交卷且批阅完的考试会从所有视图出列（连「全部」都不含），
    「窗口内却不在列表」= 已交的推断见 pipeline 的未交白名单检测。
    """
    r = http.post(URL_EXAMLIST, data={
        "status": "-1", "clientexam": "-1", "sw": "",
        "start": "0", "nohead": "0", "fid": ""})
    tasks = [t for t in (row_to_task(row) for row in parse_exam_rows(r.text)) if t]
    log.info("考试列表：%d 条", len(tasks))
    return tasks
