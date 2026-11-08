"""验证：带 enc+t 拉 stu-datalist 出真列表；再用 search-stu 下钻 afolder"""
import re
import sys
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, ".")

from app.providers.chaoxing.client import ChaoxingHTTP

OUT = Path("data/probe_datalist")
http = ChaoxingHTTP(min_interval=1.5)

COURSE, CLAZZ, ENC = "266986183", "154402917", "5c66c2e6920ea5b8e09d26a7ded60752"
T = "1794119241329"

DT_RE = re.compile(
    r"<dt onclick=\"toOpen\('([^']*)','([^']*)',(\d+),'([^']*)',\s*"
    r"'([^']*)','([^']*)',([^,]+),([^,]+),'([^']*)','([^']*)'")

def parse(html: str):
    out = []
    for m in DT_RE.finditer(html):
        out.append({"type": m.group(2), "name": unquote(m.group(1)),
                    "data_id": int(m.group(3)), "enc": m.group(10)})
    return out

# 1) 带 enc + t 拉列表
r = http.get("https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/stu-datalist",
             params={"courseid": COURSE, "clazzid": CLAZZ, "type": "1",
                     "enc": ENC, "ut": "s", "t": T})
(OUT / "course20_enc.html").write_text(r.text, encoding="utf-8")
items = parse(r.text)
print("带enc拉取: len=", len(r.text), "gate=", "没有此页面访问权限" in r.text,
      "条目=", len(items))
for it in items[:10]:
    print("  ", it["type"], it["data_id"], it["name"][:36], "enc=", it["enc"][:8])

# 2) 用第一个 afolder 下钻（search-stu）
folders = [i for i in items if i["type"] == "afolder"]
if folders:
    f = folders[0]
    r2 = http.get("https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/search-stu",
                  params={"courseId": COURSE, "classId": CLAZZ, "cpi": "562811111",
                          "enc": ENC, "ut": "s", "t": T,
                          "dataId": f["data_id"], "dataName": f["name"],
                          "parent": "0", "flag": "s", "edit": "", "openc": ""})
    sub = parse(r2.text)
    (OUT / "course20_folder.html").write_text(r2.text, encoding="utf-8")
    print(f"下钻[{f['name'][:20]}]: len=", len(r2.text), "条目=", len(sub))
    for it in sub[:10]:
        print("  ", it["type"], it["data_id"], it["name"][:36])
