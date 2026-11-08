"""探测下载接口：找一个线性代数失败文件，看非 302 时返回什么"""
import re
import sys

sys.path.insert(0, ".")

from app.db import make_session
from app.models import Course
from app.knowledge.provider import _enter_course, walk_materials
from app.providers.chaoxing.client import ChaoxingHTTP

http = ChaoxingHTTP(min_interval=1.2)
db = make_session()
course = db.get(Course, 17)
entry = _enter_course(http, course)
print("entry cpi=", entry.get("cpi"), "enc=", (entry.get("enc") or "")[:8])

files, folders = walk_materials(http, course)
docs = [m for m in files if m["name"].lower().endswith((".doc", ".docx", ".pdf"))]
print("文件总数", len(files), "文件夹", folders, "文档", len(docs))

# 逐个试下载请求（不真下流），记录状态码分布
import collections
codes = collections.Counter()
sample_200 = None
for m in docs[:8]:
    r = http._client.get("https://mooc1.chaoxing.com/coursedata/downloadData", params={
        "dataId": m["data_id"], "classId": course.clazz_id,
        "cpi": entry.get("cpi") or "0", "courseId": course.provider_course_id,
        "ut": "s"}, follow_redirects=False)
    codes[r.status_code] += 1
    print(" ", r.status_code, m["name"][:36],
          "ct=", r.headers.get("content-type", "?")[:40],
          "loc=", (r.headers.get("location") or "")[:60])
    if r.status_code == 200 and sample_200 is None:
        sample_200 = (m, r)
print("状态码分布:", dict(codes))

if sample_200:
    m, r = sample_200
    body = r.content[:400]
    print("200 响应体前 400 字节:", body[:400])
db.close()
