# -*- coding: utf-8 -*-
"""StudySync AI · V0.0 Spike · 采集课程/作业/考试/通知样本

用法：先运行 qr_login.py 得到 state/cookies.json，再运行本脚本。
输出：state/samples/*.json（真实数据，仅本机保留，不入库不上传）

采集姿态（对应风险登记册 R2/R4 缓解措施）：
  - 每次请求间隔 ≥ 2 秒，只读 GET/POST 查询
  - 课程数 ≤ 3、每课程作业详情 ≤ 3，控制总请求量
  - 检测到反爬验证页特征立即终止（红线：不绕过）
"""
import html as html_mod
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import unquote

import requests

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

STATE = Path(__file__).resolve().parent / "state"
SMP = STATE / "samples"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

URL_BASE = "https://i.chaoxing.com/base"
URL_COURSELIST = "https://mooc2-ans.chaoxing.com/mooc2-ans/visit/courselistdata"
URL_STUMIDDLE = "https://mooc1.chaoxing.com/visit/stucoursemiddle"
URL_WORKLIST = "https://mooc1.chaoxing.com/mooc2/work/list"
URL_EXAMLIST = "https://mooc1-api.chaoxing.com/exam-ans/exam/test/examcode/examlist"
URL_NOTICELIST = "https://notice.chaoxing.com/pc/notice/getNoticeList"

MAX_COURSES = 3
MAX_DETAILS = 3
LOGIN_MARKERS = ("passport2.chaoxing.com/login", "用户登录")


class Polite:
    """统一出口：限速 + 反爬检测 + 请求计数。"""

    def __init__(self, s: requests.Session):
        self.s = s
        self.n = 0

    def _check(self, r):
        if "antispiderShowVerify" in r.url or "antispiderShowVerify" in r.text[:3000]:
            raise RuntimeError("触发反爬验证页，按红线立即停止采集（人工处理后再试）")
        return r

    def get(self, url, **kw):
        time.sleep(2)
        self.n += 1
        kw.setdefault("timeout", 20)
        return self._check(self.s.get(url, **kw))

    def post(self, url, **kw):
        time.sleep(2)
        self.n += 1
        kw.setdefault("timeout", 20)
        return self._check(self.s.post(url, **kw))


def hidden(html: str, name: str) -> str:
    m = re.search(rf'<name=[^>]*name="{name}"[^>]*value="([^"]*)"|'
                  rf'<input[^>]*name="{name}"[^>]*value="([^"]*)"', html)
    if not m:
        return ""
    return m.group(1) or m.group(2) or ""


def strip_tags(html: str) -> str:
    t = html_mod.unescape(re.sub(r"<[^>]+>", " ", html))
    return re.sub(r"\s+", " ", t).strip()


def parse_courses(html: str) -> list:
    """课程列表页 → [{name, teacher, courseid, clazzid, cpi}]。"""
    courses, seen = [], set()
    for m in re.finditer(r"stucoursemiddle\?courseid=(\d+)&clazzid=(\d+)&cpi=(\d+)", html):
        cid, clazz, cpi = m.groups()
        if (cid, clazz, cpi) in seen:
            continue
        seen.add((cid, clazz, cpi))
        seg = html[m.end():m.end() + 2500]
        nm = re.search(r'course-name[^>]*title="([^"]+)"', seg)
        tp = re.search(r'<p class="line2 color3"[^>]*title="([^"]+)"', seg)
        courses.append({
            "name": html_mod.unescape(nm.group(1)) if nm else "?",
            "teacher": html_mod.unescape(tp.group(1).strip()) if tp else "",
            "courseid": cid, "clazzid": clazz, "cpi": cpi,
        })
    return courses


def parse_hw_detail(html: str) -> dict:
    """作业详情页 → 标题/题量/满分/作答起止时间。解析不到保持 None。"""
    text = strip_tags(html)
    out = {"title": None, "question_count": None, "full_score": None,
           "start_time": None, "deadline": None, "score": None}
    m = re.search(r"题量[:：]", text)
    if m:
        head = text[:m.start()]
        k = head.rfind("作业详情")
        if k >= 0:
            title = head[k + 4:].strip()
            if title:
                out["title"] = title
    m = re.search(r"题量[:：]\s*(\d+)", text)
    if m:
        out["question_count"] = int(m.group(1))
    m = re.search(r"满分[:：]\s*(\d+)", text)
    if m:
        out["full_score"] = int(m.group(1))
    m = re.search(r"作答时间[:：]\s*(\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2})\s*至\s*"
                  r"(\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2})", text)
    if m:
        out["start_time"], out["deadline"] = m.group(1), m.group(2)
    m = re.search(r"(\d+(?:\.\d+)?)\s*分", text[text.find("作答时间"):] if "作答时间" in text else "")
    if m:
        out["score"] = float(m.group(1))
    return out


def dump(name: str, obj) -> None:
    (SMP / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2),
                            encoding="utf-8")


def main() -> int:
    cookies = json.loads((STATE / "cookies.json").read_text(encoding="utf-8"))
    s = requests.Session()
    s.headers.update({"User-Agent": UA})
    s.cookies.update(cookies)
    p = Polite(s)
    SMP.mkdir(parents=True, exist_ok=True)

    # ① 会话探活 + fid
    base = p.get(URL_BASE)
    if any(mk in base.url or mk in base.text for mk in LOGIN_MARKERS):
        print("[FAIL] 会话已失效，请重新运行 qr_login.py", flush=True)
        return 1
    m = (re.search(r'"fid"\s*:\s*"?(\d+)"?', base.text)
         or re.search(r"var fid = '(\d+)'", base.text))
    fid = m.group(1) if m else "?"
    print(f"[OK] 会话有效，fid={fid}", flush=True)

    # ② 课程列表
    r = p.get(URL_COURSELIST, params={"courseType": 1, "courseFid": fid,
                                      "courseTeacherid": 0, "courseOrderBy": 0})
    courses = parse_courses(r.text)
    dump("courses.json", courses)
    print(f"[OK] 课程 {len(courses)} 门（样本只深查前 {MAX_COURSES} 门）", flush=True)
    if not courses:
        print("[WARN] 未解析到课程——需要检查 courselistdata 页面结构", flush=True)

    # ③ 作业（每课程：课程页签名 → 列表 → 前 N 条详情）
    hw_out = []
    for c in courses[:MAX_COURSES]:
        try:
            page = p.get(URL_STUMIDDLE, params={
                "courseid": c["courseid"], "clazzid": c["clazzid"],
                "cpi": c["cpi"], "ismooc2": 1, "v": 2}).text
            work_enc = hidden(page, "workEnc")
            openc = hidden(page, "openc")
            page_enc = hidden(page, "enc")
            if not work_enc:
                hw_out.append({"course": c["name"], "error": "课程页无 workEnc（可能未开放作业）"})
                print(f"[WARN] {c['name']}: 无 workEnc", flush=True)
                continue
            r = p.get(URL_WORKLIST, params={
                "courseId": c["courseid"], "classId": c["clazzid"], "cpi": c["cpi"],
                "ut": "s", "openc": openc, "enc": work_enc,
                "t": int(time.time() * 1000), "stuenc": page_enc, "isdisplaytable": 2})
            if "没有此页面访问权限" in r.text:
                hw_out.append({"course": c["name"], "error": "签名校验失败"})
                continue
            items = [{"title": t.strip(), "status": st.strip(), "url": unquote(u)}
                     for u, t, st in re.findall(
                         r'<li onclick="goTask\(this\);" data="([^"]+)"[\s\S]*?'
                         r'<p class="overHidden2 fl">([^<]+)</p>[\s\S]*?'
                         r'<p class="status fl">([^<]*)</p>', r.text)]
            details = []
            for it in items[:MAX_DETAILS]:
                if not it["url"].startswith("http"):
                    continue
                d = parse_hw_detail(p.get(it["url"]).text)
                d["list_title"], d["status"] = it["title"], it["status"]
                details.append(d)
            hw_out.append({"course": c["name"], "count": len(items),
                           "items": items, "details": details})
            print(f"[OK] 作业 {c['name']}: 列表 {len(items)} 项，详情 {len(details)} 条", flush=True)
        except Exception as e:
            hw_out.append({"course": c["name"], "error": str(e)})
            print(f"[ERR] {c['name']}: {e}", flush=True)
    dump("homework.json", hw_out)

    # ④ 考试列表（全校考试安排表）
    try:
        r = p.get(URL_EXAMLIST)
        rows = []
        for row in re.findall(r'<tr[^>]*class="dataTr"[^>]*>([\s\S]*?)</tr>', r.text):
            tds = [html_mod.unescape(re.sub(r"<[^>]+>", "", td)).strip()
                   for td in re.findall(r"<td[^>]*>([\s\S]*?)</td>", row)]
            if len(tds) >= 9:
                rows.append(tds)
        dump("exams.json", rows)
        print(f"[OK] 考试 {len(rows)} 条", flush=True)
    except Exception as e:
        print(f"[ERR] exams: {e}", flush=True)

    # ⑤ 通知（最多 2 页）
    notices, last_id = [], ""
    try:
        for _ in range(2):
            r = p.post(URL_NOTICELIST, data={
                "type": 0, "notice_type": 0, "lastValue": last_id, "sort": 0,
                "folderUUID": "", "kw": "", "startTime": "", "endTime": "",
                "gKw": "", "gName": "", "year": "", "tag": "", "fidsCode": "",
                "filterSenderPuids": "", "filterTags": ""})
            j = r.json()
            if not j.get("status"):
                print(f"[ERR] notices: {str(j.get('msg'))[:120]}", flush=True)
                break
            data = j.get("notices") or {}
            notices.extend(data.get("list") or [])
            last_id = data.get("lastGetId") or ""
            if data.get("lastPage") or not data.get("list"):
                break
        dump("notices.json", notices)
        print(f"[OK] 通知 {len(notices)} 条", flush=True)
    except Exception as e:
        print(f"[ERR] notices: {e}", flush=True)

    dump("_meta.json", {"fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "total_requests": p.n})
    print(f"[DONE] 共发起 {p.n} 次请求（含限速间隔），样本目录：{SMP}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
