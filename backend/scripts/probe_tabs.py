"""抓课程 20 的空间页，找各 tab（资料/资源/共享）实际指向的 URL"""
import re
import sys
from pathlib import Path

sys.path.insert(0, ".")

from app.providers.chaoxing.client import ChaoxingHTTP

OUT = Path("data/probe_datalist")
http = ChaoxingHTTP(min_interval=1.5)
COURSE, CLAZZ, ENC = "266986183", "154402917", "5c66c2e6920ea5b8e09d26a7ded60752"

r = http.get("https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu", params={
    "courseid": COURSE, "clazzid": CLAZZ, "cpi": "562811111", "enc": ENC,
    "t": "1794119241329", "pageHeader": "0", "v": "2", "hideHead": "0"})
(OUT / "course20_stu.html").write_text(r.text, encoding="utf-8")
print("空间页 len=", len(r.text))

# tab 定义：找 含「资料」「资源」「共享」的字样及其附近的 URL
txt = r.text
for kw in ("资料", "资源", "共享"):
    for m in re.finditer(kw, txt):
        seg = txt[max(0, m.start() - 300):m.start() + 300]
        urls = re.findall(r'["\']([^"\']*(?:coursedata|mooc2|data)[^"\']*)["\']', seg)
        if urls:
            print(f"[{kw}] →", urls[:4])
            break

# 所有 iframe src
for m in re.finditer(r'<iframe[^>]*src="([^"]*)"', txt):
    print("iframe:", m.group(1)[:150])
# nav 配置里的模块 URL（常见于 courseCard / activeCard 变量）
for m in re.finditer(r'(?:url|href)\s*[:=]\s*["\']([^"\']{10,160})["\']', txt):
    u = m.group(1)
    if any(k in u for k in ("data", "chapter", "knowledge", "notebook", "workd")):
        print("模块:", u[:150])
