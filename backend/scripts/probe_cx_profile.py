"""探测 i.chaoxing.com/base 个人空间页里可解析的身份字段（只读、本人会话）。"""
from __future__ import annotations

import re
import sys

from app.providers.chaoxing.client import ChaoxingHTTP


def main() -> None:
    c = ChaoxingHTTP()
    print("has_session:", c.has_session())
    if not c.has_session():
        sys.exit(0)
    r = c.get("https://i.chaoxing.com/base")
    html = r.text
    print("url:", r.url, "len:", len(html))
    with open("data/_base_probe.html", "w", encoding="utf-8") as f:
        f.write(html)
    for kw in ("姓名", "realname", "userName", "schoolName", "学校", "班级",
               "clazzName", "department", "院系", "roleName", "phone", "uid"):
        for m in re.finditer(re.escape(kw), html):
            s = max(0, m.start() - 60)
            print(f"[{kw}] …{html[s:m.start() + 100]}…".replace("\n", " "))
            break  # 每个关键词只看第一处


if __name__ == "__main__":
    main()
