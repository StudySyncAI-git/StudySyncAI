# -*- coding: utf-8 -*-
"""V0.0 Spike 调试：作业列表为 0 的原因排查 + 通知正文质量检查（只读）"""
import json
import re
import sys
import time
from pathlib import Path

import requests

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

STATE = Path(__file__).resolve().parent / "state"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

cookies = json.loads((STATE / "cookies.json").read_text(encoding="utf-8"))
s = requests.Session()
s.headers.update({"User-Agent": UA})
s.cookies.update(cookies)


def hidden(html, name):
    m = re.search(rf'<input[^>]*\bid="{name}"[^>]*>', html)
    if not m:
        return ""
    v = re.search(r'value="([^"]*)"', m.group(0))
    return v.group(1) if v else ""


# ① 高数课程：作业列表原始响应
courses = json.loads((STATE / "samples").joinpath("courses.json").read_text(encoding="utf-8"))
c = next(x for x in courses if "高等数学" in x["name"])
print(f"=== 调试课程: {c['name']} (courseid={c['courseid']}, clazzid={c['clazzid']}) ===")
time.sleep(2)
page = s.get("https://mooc1.chaoxing.com/visit/stucoursemiddle",
             params={"courseid": c["courseid"], "clazzid": c["clazzid"],
                     "cpi": c["cpi"], "ismooc2": 1, "v": 2}, timeout=20).text
work_enc, openc, page_enc = hidden(page, "workEnc"), hidden(page, "openc"), hidden(page, "enc")
print(f"签名: workEnc={'有' if work_enc else '无'} openc={'有' if openc else '无'}")
# 课程页里作业 tab 的入口线索
for tab in re.findall(r'(作业|考试|章节|任务)[^<>]{0,20}', page)[:8]:
    print("  课程页出现关键词:", tab[:30])

time.sleep(2)
r = s.get("https://mooc1.chaoxing.com/mooc2/work/list",
          params={"courseId": c["courseid"], "classId": c["clazzid"], "cpi": c["cpi"],
                  "ut": "s", "openc": openc, "enc": work_enc,
                  "t": int(time.time() * 1000), "stuenc": page_enc, "isdisplaytable": 2},
          timeout=20)
(STATE / "debug_worklist.html").write_text(r.text, encoding="utf-8")
body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))
print(f"work/list 响应 {len(r.text)} 字符")
for kw in ("goTask", "暂无", "没有", "作业", "截止", "排名", "li "):
    print(f"  含 '{kw}':", r.text.count(kw), "次")
print("  纯文本摘录:", body[:300])

# ② 通知正文质量：作业/考试类通知是否包含截止时间
print("\n=== 通知正文质量抽查 ===")
notices = json.loads((STATE / "samples").joinpath("notices.json").read_text(encoding="utf-8"))
for n in notices[:8]:
    content = (n.get("content") or "").strip()
    print(f"--- {n.get('title', '')[:45]}")
    print(f"    课程字段: {str(n.get('toclazzs'))[:60]} | 发送人: {n.get('createrName')}")
    print(f"    正文: {content[:150]}")

# ③ 课程重复问题
print("\n=== 课程重复检查 ===")
ids = {}
for x in courses:
    ids.setdefault(x["courseid"], []).append((x["clazzid"], x["cpi"], x["name"]))
for cid, lst in ids.items():
    if len(lst) > 1:
        print(f"  courseid={cid} 出现 {len(lst)} 次: {lst}")
