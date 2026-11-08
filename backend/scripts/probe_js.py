"""抓资料页 JS，找文件列表的 AJAX 数据接口"""
import re
import sys
from pathlib import Path

sys.path.insert(0, ".")

from app.providers.chaoxing.client import ChaoxingHTTP

OUT = Path("data/probe_datalist")
http = ChaoxingHTTP(min_interval=1.0)

for js in (
    "https://mooc2-ans.chaoxing.com/mooc2-ans/js/coursedata/q_fanyaData_stu.js",
    "https://mooc2-ans.chaoxing.com/mooc2-ans/js/coursedata/q_fanyaData_init_stu.js",
    "https://mooc2-ans.chaoxing.com/mooc2-ans/js/coursedata/jcInit.js",
):
    name = js.rsplit("/", 1)[-1]
    r = http.get(js)
    (OUT / name).write_text(r.text, encoding="utf-8")
    print(name, len(r.text))

# 在 JS 里找 URL / ajax 调用
txt = (OUT / "q_fanyaData_stu.js").read_text(encoding="utf-8")
for pat in re.finditer(r"""["'](\/[A-Za-z0-9_\-\/\.]*data[A-Za-z0-9_\-\/\.]*)["']""", txt):
    print("URL:", pat.group(1))
for pat in re.finditer(r"ajax\s*\(\s*\{[^}]{0,300}", txt):
    print("AJAX:", re.sub(r"\s+", " ", pat.group(0))[:200])
