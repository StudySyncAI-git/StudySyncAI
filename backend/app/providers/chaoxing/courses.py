"""课程列表采集（接口：mooc2-ans courselistdata，见接口清单 §3.1）。"""
from __future__ import annotations

import html as html_mod
import re

from app.providers.chaoxing.client import BASE, ChaoxingHTTP
from app.schemas.canonical import CanonicalCourse

URL_COURSELIST = "https://mooc2-ans.chaoxing.com/mooc2-ans/visit/courselistdata"


def parse_courses(html: str) -> list[CanonicalCourse]:
    """课程列表页 → CanonicalCourse 列表（按 courseid+clazzid 去重）。"""
    courses: list[CanonicalCourse] = []
    seen: set[tuple[str, str, str]] = set()
    for m in re.finditer(r"stucoursemiddle\?courseid=(\d+)&clazzid=(\d+)&cpi=(\d+)", html):
        cid, clazz, cpi = m.groups()
        if (cid, clazz, cpi) in seen:
            continue
        seen.add((cid, clazz, cpi))
        seg = html[m.end():m.end() + 2500]
        nm = re.search(r'course-name[^>]*title="([^"]+)"', seg)
        tp = re.search(r'<p class="line2 color3"[^>]*title="([^"]+)"', seg)
        courses.append(CanonicalCourse(
            provider="chaoxing",
            provider_course_id=cid, clazz_id=clazz,
            name=html_mod.unescape(nm.group(1)) if nm else "?",
            teacher=html_mod.unescape(tp.group(1).strip()) if tp else "",
        ))
    return courses


def fid_from_html(html: str) -> str:
    m = (re.search(r'"fid"\s*:\s*"?(\d+)"?', html)
         or re.search(r"var fid = '(\d+)'", html))
    return m.group(1) if m else ""


def fetch_fid(http: ChaoxingHTTP) -> str:
    return fid_from_html(http.get(BASE).text)


def fetch_courses(http: ChaoxingHTTP, fid: str) -> list[CanonicalCourse]:
    r = http.get(URL_COURSELIST, params={
        "courseType": 1, "courseFid": fid,
        "courseTeacherid": 0, "courseOrderBy": 0})
    return parse_courses(r.text)
