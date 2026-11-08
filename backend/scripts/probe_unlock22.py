"""课程 22 解锁验证：middle → datalist(isAjax, 带enc+正确cpi)"""
import re
import sys
from urllib.parse import unquote

sys.path.insert(0, ".")

from app.providers.chaoxing.client import ChaoxingHTTP

http = ChaoxingHTTP(min_interval=1.2)
CID, CLAZZ = "265251085", "150965685"
DT_RE = re.compile(
    r"<dt onclick=\"toOpen\('([^']*)','([^']*)',(\d+),'([^']*)',\s*"
    r"'([^']*)','([^']*)',([^,]+),([^,]+),'([^']*)','([^']*)'")

r1 = http.get("https://mooc1.chaoxing.com/visit/stucoursemiddle", params={
    "courseid": CID, "clazzid": CLAZZ, "cpi": "561149172",
    "ismooc2": "1", "v": "2"})
final_url = str(r1.url)
m = re.search(r"enc=([a-f0-9]{32})", final_url)
enc = m.group(1) if m else ""
cpi_m = re.search(r"cpi=(\d+)", final_url)
cpi = cpi_m.group(1) if cpi_m else "562811111"
print("解锁完成 enc=", enc[:10], "cpi=", cpi)

r3 = http.get("https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/stu-datalist",
              params={"courseid": CID, "clazzid": CLAZZ, "cpi": cpi,
                      "ut": "s", "enc": enc, "isAjax": "isAjax"})
items = [{"type": mm.group(2), "name": unquote(mm.group(1)), "id": mm.group(3)}
         for mm in DT_RE.finditer(r3.text)]
print("datalist:", r3.status_code, "len=", len(r3.text),
      "gate=", "没有此页面访问权限" in r3.text,
      "条目=", len(items), "暂无=", "暂无文件" in r3.text)
for it in items[:10]:
    print("  ", it["type"], it["id"], it["name"][:44])
