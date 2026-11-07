# -*- coding: utf-8 -*-
"""探测：哪个接口能拿到新课程的作业列表+提交状态（只读，2s 限速）。

候选（来自 V0.0 调研与 OCS 线索）：
  ① mobilelearn v2 作业列表（手机端 H5 用的 JSON 接口）
  ② mooc2-ans work/getAllWork（OCS 识别的新版页面路径）
"""
import json
import re
import sys
import time

sys.path.insert(0, ".")
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from app.db import make_session
from app.models import Course
from app.providers.chaoxing.client import ChaoxingHTTP
from sqlalchemy import select

db = make_session()
courses = db.scalars(select(Course).where(Course.provider == "chaoxing",
                                          Course.provider_course_id.notlike(r"\_%"))).all()
target = next((c for c in courses if "高等数学" in c.name), courses[0])
print(f"目标课程: {target.name} courseid={target.provider_course_id} clazzid={target.clazz_id}")

http = ChaoxingHTTP(min_interval=2.0)

# ① mobilelearn v2
for path, params in [
    ("https://mobilelearn.chaoxing.com/v2/homework/list",
     {"classId": target.clazz_id, "courseId": target.provider_course_id}),
    ("https://mobilelearn.chaoxing.com/v2/work/list",
     {"classId": target.clazz_id, "courseId": target.provider_course_id}),
    ("https://mooc1-api.chaoxing.com/work/wr/list",
     {"classId": target.clazz_id, "courseId": target.provider_course_id}),
]:
    try:
        r = http.get(path, params=params)
        ct = r.headers.get("content-type", "")
        preview = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))[:220]
        print(f"\n[GET] {path}")
        print(f"  → {r.status_code} ({ct[:30]}) {preview}")
        if "json" in ct:
            try:
                j = r.json()
                print("  JSON keys:", list(j.keys())[:8] if isinstance(j, dict) else type(j))
                print("  JSON:", json.dumps(j, ensure_ascii=False)[:400])
            except Exception:
                pass
    except Exception as e:
        print(f"\n[GET] {path}\n  → 异常 {str(e)[:100]}")

print("\n探测完成")
