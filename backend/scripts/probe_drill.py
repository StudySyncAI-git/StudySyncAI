"""下钻课程 12 的文件夹（search-stu?dataId=folder），并查课程列表接口是否提供 enc"""
import re
import sys
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, ".")

from app.providers.chaoxing.client import ChaoxingHTTP

OUT = Path("data/probe_datalist")
http = ChaoxingHTTP(min_interval=1.2)

DT_RE = re.compile(
    r"<dt onclick=\"toOpen\('([^']*)','([^']*)',(\d+),'([^']*)',\s*"
    r"'([^']*)','([^']*)',([^,]+),([^,]+),'([^']*)','([^']*)'")

def parse(html):
    return [{"type": m.group(2), "name": unquote(m.group(1)),
             "data_id": int(m.group(3)), "enc": m.group(10)}
            for m in DT_RE.finditer(html)]

# 1) 下钻「高等数学第8版教材及答案」(1378177517)
r = http.get("https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/search-stu", params={
    "courseId": "267361593", "classId": "155399049", "cpi": "562811111",
    "ut": "s", "dataId": "1378177517", "dataName": "", "parent": "",
    "flag": "s", "edit": "", "openc": "", "isAjax": "isAjax"})
items = parse(r.text)
print("下钻教材文件夹: len=", len(r.text), "条目=", len(items))
for it in items[:8]:
    print("   ", it["type"], it["data_id"], it["name"][:44])
(OUT / "c12_folder_drill.html").write_text(r.text, encoding="utf-8")

# 2) 课程列表接口里的 enc：空间页 2.mooc 页 / mooc1 space
r2 = http.get("https://mooc2-ans.chaoxing.com/mooc2-ans/visit/courselistdata",
              params={"courseType": "1", "courseFolderId": "0",
                      "superStarClass": "1", "searchName": ""})
encs = re.findall(r'enc=([a-f0-9]{32})', r2.text)
cids = re.findall(r'courseid=(\d+)', r2.text)
print("courselistdata: len=", len(r2.text), "课程数=", len(set(cids)), "enc数=", len(encs))
pairs = re.findall(r'courseid=(\d+)[^"]*?enc=([a-f0-9]{32})', r2.text)
for cid, enc in pairs[:5]:
    print("   course", cid, "enc", enc[:10] + "…")
# 目标：课程 22（265251085）有没有 enc
for cid, enc in pairs:
    if cid == "265251085":
        print("   ★ 课程22 enc:", enc)
