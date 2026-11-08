"""对照测试：课程 12（有文件） vs 课程 20（暂无文件）的 isAjax 片段 + 参数变体"""
import re
import sys
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, ".")

from app.db import make_session
from app.models import Course
from app.providers.chaoxing.client import ChaoxingHTTP

OUT = Path("data/probe_datalist")
http = ChaoxingHTTP(min_interval=1.5)
db = make_session()

DT_RE = re.compile(
    r"<dt onclick=\"toOpen\('([^']*)','([^']*)',(\d+),'([^']*)',\s*"
    r"'([^']*)','([^']*)',([^,]+),([^,]+),'([^']*)','([^']*)'")

def parse(html):
    return [{"type": m.group(2), "name": unquote(m.group(1)),
             "data_id": int(m.group(3)), "enc": m.group(10)}
            for m in DT_RE.finditer(html)]

BASE = "https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/stu-datalist"
ENC20 = "5c66c2e6920ea5b8e09d26a7ded60752"

c12 = db.get(Course, 12)
print("课程12:", c12.provider_course_id, c12.clazz_id)
cases = [
    ("c12-isAjax", BASE, {"courseid": c12.provider_course_id, "clazzid": c12.clazz_id,
                          "cpi": "562811111", "ut": "s", "isAjax": "isAjax"}),
    # 课程 20 参数变体
    ("c20-type1", BASE, {"courseid": "266986183", "clazzid": "154402917", "cpi": "562811111",
                         "ut": "s", "enc": ENC20, "type": "1", "isAjax": "isAjax"}),
    ("c20-noCpi", BASE, {"courseid": "266986183", "clazzid": "154402917",
                         "ut": "s", "enc": ENC20, "isAjax": "isAjax"}),
    ("c20-t", BASE, {"courseid": "266986183", "clazzid": "154402917", "cpi": "562811111",
                     "ut": "s", "enc": ENC20, "t": "1794119241329", "isAjax": "isAjax"}),
]
for label, url, params in cases:
    course = db.query(Course).filter(
        Course.provider_course_id == params["courseid"]).first()
    cname = course.name if course else "?"
    r = http.get(url, params=params)
    items = parse(r.text)
    empty = "暂无文件" in r.text
    print(f"[{label}] {cname}: len={len(r.text)} 条目={len(items)} 暂无文件={empty}")
    for it in items[:6]:
        print("   ", it["type"], it["data_id"], it["name"][:36])
    (OUT / f"{label}.html").write_text(r.text, encoding="utf-8")

# 课程 20：search-stu 空参数（导航接口）看根目录
r = http.get("https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/search-stu", params={
    "courseId": "266986183", "classId": "154402917", "cpi": "562811111",
    "enc": ENC20, "ut": "s", "dataName": "", "dataId": "", "parent": "",
    "flag": "s", "edit": "", "openc": "", "isAjax": "isAjax"})
items = parse(r.text)
print(f"[c20-search] len={len(r.text)} 条目={len(items)} 暂无文件={'暂无文件' in r.text}")
for it in items[:6]:
    print("   ", it["type"], it["data_id"], it["name"][:36])
(OUT / "c20-search.html").write_text(r.text, encoding="utf-8")
db.close()
