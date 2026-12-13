"""考试列表采集（接口清单 §3.3：字段质量最高，含年份时间窗/时长/状态）。"""
from __future__ import annotations

import hashlib
import html as html_mod
import logging
import re
from urllib.parse import parse_qs, urlsplit

from app.providers.chaoxing.client import ChaoxingHTTP
from app.providers.chaoxing.mapper import bj_to_utc
from app.schemas.canonical import CanonicalTask

URL_EXAMLIST = "https://mooc1-api.chaoxing.com/exam-ans/exam/test/examcode/examlist"
# 用户提供的裸链：直接打开就是「未交」筛选视图（2026-11-28 实测返回 1 条未交）
URL_EXAMLIST_PENDING = (
    "https://mooc1.chaoxing.com/exam-ans/exam/test/examcode/examlist"
    "?edition=0&nohead=0&fid=")
# 考试行 onclick 里的相对路径按本域解析（2026-12-13 实测）
EXAM_ORIGIN = "https://mooc1.chaoxing.com"

log = logging.getLogger("cx.exams")

# 名称含这些词归为「测验」而非「考试」（PRD FR-1.7）
_QUIZ_WORDS = ("章测", "小测", "测验", "随堂练")

# 提交状态必须按语义识别，绝不能按固定列号读：
#   2026-11 实测页面从 9 列变成 10 列（插入「剩余时间」列），提交状态由第 6 列
#   挪到第 7 列。旧代码读第 6 列拿到「进行中/剩余xx小时」→ 已交考试全被当未交
#   重新推进待办。且「进行中」只表示仍在考试时间内，与是否交卷无关。
_SUBMITTED_WORDS = ("已完成", "已交", "已提交", "已批阅", "已评")
_PENDING_WORDS = ("未交", "未提交", "未完成", "待提交")
_EXAM_STATUS_WORDS = ("未开始", "进行中", "已结束", "已关闭")


def find_submit_state(row: list[str]) -> tuple[str, bool]:
    """从整行里找提交状态单元格 → (原文, 是否已交)。"""
    for cell in reversed(row):
        s = cell.strip()
        if any(w in s for w in _PENDING_WORDS):
            return s, False
        if any(w in s for w in _SUBMITTED_WORDS):
            return s, True
    return "", False


def find_exam_status(row: list[str]) -> str:
    """考试窗口状态（进行中/未开始/已结束），与提交状态是两回事。"""
    for cell in row:
        s = cell.strip()
        if any(w in s for w in _EXAM_STATUS_WORDS):
            return s
    return ""


_ROW_RE = re.compile(r'<tr[^>]*class="dataTr"[^>]*>([\s\S]*?)</tr>', re.I)


def parse_exam_rows(html: str, with_raw: bool = False):
    """考试表行 → 文本单元格列表。

    with_raw=True 时返回 (单元格, 原始行 HTML) 元组——直达链接藏在最后一列的
    onclick 里，纯文本单元格拿不到。默认行为不变，保持旧调用方/测试兼容。
    """
    rows = []
    for raw in _ROW_RE.findall(html):
        tds = [html_mod.unescape(re.sub(r"<[^>]+>", "", td)).strip()
               for td in re.findall(r"<td[^>]*>([\s\S]*?)</td>", raw)]
        if len(tds) >= 9:
            rows.append((tds, raw) if with_raw else tds)
    return rows


def extract_exam_url(row_html: str) -> str | None:
    """从考试行最后一列的 onclick 里取直达链接。

    2026-12-13 实测结构：
      <a onclick="go('/exam-ans/mycourse/transfer?moocId=...&refer=%2Fexam-ans%2F
                   exam%2Ftest%2Fexamcode%2Fexamnotes%3FcourseId%3D...%26examId%3D...','0')">
    解码 refer 就是用户手里那条 examnotes 链接；拿整条 transfer URL 也行（会跳转）。
    优先 refer（直达），没有就用 go() 里的目标地址。
    """
    m = re.search(r"onclick\s*=\s*['\"]([^'\"]*go\([^)]*\))['\"]", row_html, re.I)
    if not m:
        return None
    inner = html_mod.unescape(m.group(1))
    target = re.search(r"go\(\s*['\"]([^'\"]+)['\"]", inner)
    if not target:
        return None
    url = target.group(1)
    if url.startswith("/"):
        url = EXAM_ORIGIN + url
    parts = urlsplit(url)
    refer = parse_qs(parts.query).get("refer", [None])[0]
    if refer:
        return EXAM_ORIGIN + refer if refer.startswith("/") else refer
    return url if url else None


def row_to_task(row: list[str], url: str | None = None) -> CanonicalTask | None:
    """考试表行 → CanonicalTask。

    列序会随页面改版变化（实测 9 列 / 10 列两版），名称与时间窗固定在 1、2 列；
    提交状态与窗口状态一律按语义找，不按列号猜。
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
    status = find_exam_status(row)
    submit_state, submitted = find_submit_state(row)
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
        url=url,
        importance="normal" if item_type == "quiz" else "high",
        raw_payload={"row": row, "submitted": submitted,
                     "submit_state": submit_state,
                     "exam_mode": "self_paced" if self_paced else "fixed"})


def fetch_exams(http: ChaoxingHTTP) -> list[CanonicalTask]:
    """直接 GET 用户给的裸链（天然筛「未交」）作为待办权威来源。

    旧代码 POST status=-1 拉「全部」，2026-11-28 实测该视图把已交考试也列出来
    （提交状态在新增的第 7 列），按固定列号读成「进行中」→ 11 门已交考试
    全被重新推进待办。裸链实测只返回真正未交的考试。

    交卷且批阅完的考试会从所有视图出列；「窗口内却不在未交列表」= 已交，
    由 pipeline 的消失检测/未交白名单完成待办。
    """
    def _tasks(html: str) -> list[CanonicalTask]:
        out = []
        for row, raw in parse_exam_rows(html, with_raw=True):
            t = row_to_task(row, extract_exam_url(raw))
            if t is not None:
                out.append(t)
        return out

    tasks = _tasks(http.get(URL_EXAMLIST_PENDING).text)
    if not tasks:
        # 未交视图为空可能是「真的都交了」，也可能是页面改版导致解析落空；
        # 再用全部视图复核一次，避免把已交检测建立在空页面上。
        all_html = http.post(URL_EXAMLIST, data={
            "status": "-1", "clientexam": "-1", "sw": "",
            "start": "0", "nohead": "0", "fid": ""}).text
        all_tasks = _tasks(all_html)
        tasks = [t for t in all_tasks if not t.raw_payload.get("submitted")]
        log.warning("未交视图为空，全部视图复核：%d 条未交 / 共 %d 行",
                    len(tasks), len(all_tasks))
    log.info("考试列表（未交）：%d 条（带链接 %d）", len(tasks),
             sum(1 for t in tasks if t.url))
    return tasks
