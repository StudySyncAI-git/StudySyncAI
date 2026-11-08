"""试 isAjax 片段请求是否返回真实列表"""
import re
import sys
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, ".")

from app.providers.chaoxing.client import ChaoxingHTTP

OUT = Path("data/probe_datalist")
http = ChaoxingHTTP(min_interval=1.5)
COURSE, CLAZZ, ENC = "266986183", "154402917", "5c66c2e6920ea5b8e09d26a7ded60752"

DT_RE = re.compile(
    r"<dt onclick=\"toOpen\('([^']*)','([^']*)',(\d+),'([^']*)',\s*"
    r"'([^']*)','([^']*)',([^,]+),([^,]+),'([^']*)','([^']*)'")

def parse(html):
    return [{"type": m.group(2), "name": unquote(m.group(1)),
             "data_id": int(m.group(3)), "enc": m.group(10)}
            for m in DT_RE.finditer(html)]

r = http.get("https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/stu-datalist",
             params={"courseid": COURSE, "clazzid": CLAZZ, "cpi": "562811111",
                     "ut": "s", "enc": ENC, "isAjax": "isAjax"})
(OUT / "course20_ajax.html").write_text(r.text, encoding="utf-8")
items = parse(r.text)
print("isAjax 片段: len=", len(r.text), "条目=", len(items))
for it in items[:12]:
    print("  ", it["type"], it["data_id"], it["name"][:40])
