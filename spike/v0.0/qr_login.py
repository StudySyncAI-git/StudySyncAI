# -*- coding: utf-8 -*-
"""StudySync AI · V0.0 Spike · 学习通扫码登录 PoC

流程（接口均来自学习通官方登录页自身的 JS 逻辑，只读）：
  1. GET  /login                       → 页面隐藏域下发 enc / uuid
  2. GET  /createqr?uuid=<uuid>&fid=-1 → 二维码 PNG
  3. POST /getauthstatus/v2            → 每 3s 轮询扫码状态（与官方页一致）
  4. GET  https://i.chaoxing.com/base  → 验证会话有效
成功后把会话 Cookie 存到 state/cookies.json（仅本机，.gitignore 已排除）。

退出码：0 成功 / 2 超时未确认 / 3 手机端取消 / 4 会话验证失败
"""
import io
import json
import re
import sys
import time
from pathlib import Path

import requests

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

BASE = "https://passport2.chaoxing.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
STATE = Path(__file__).resolve().parent / "state"
TOTAL_WAIT = 360  # 总等待 6 分钟，期间二维码过期自动刷新
QR_TTL = 170      # 官方页约 150s 判过期，留余量


def hidden(html: str, name: str) -> str:
    """提取隐藏域 value。注意属性顺序不定（实测 value 可能在 id 之前）。"""
    m = re.search(rf'<input[^>]*\bid="{name}"[^>]*>', html)
    if not m:
        return ""
    v = re.search(r'value="([^"]*)"', m.group(0))
    return v.group(1) if v else ""


def qr_to_ascii(png: bytes) -> str:
    """把二维码 PNG 渲染成终端可扫的 ASCII（尽力而为，失败返回空串）。"""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(png)).convert("L")
        w, h = im.size
        px = im.load()
        dark = [(x, y) for y in range(h) for x in range(w) if px[x, y] < 128]
        if not dark:
            return ""
        x0 = min(x for x, _ in dark); x1 = max(x for x, _ in dark)
        y0 = min(y for _, y in dark); y1 = max(y for _, y in dark)
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        for n in range(21, 61, 4):  # QR 版本 1~14 的模块数
            if bw % n or bh % n:
                continue
            sx, sy = bw // n, bh // n
            if sx < 1 or sy < 1:
                continue
            lines = []
            for r in range(n):
                row = "".join(
                    "██" if px[x0 + int((c + 0.5) * sx),
                                y0 + int((r + 0.5) * sy)] < 128 else "  "
                    for c in range(n))
                lines.append(row)
            return "\n".join(lines)
        return ""
    except Exception:
        return ""


def main() -> int:
    STATE.mkdir(exist_ok=True)
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Referer": f"{BASE}/login"})

    def fresh_qr():
        r = s.get(f"{BASE}/login", timeout=15)
        r.raise_for_status()
        enc, uid = hidden(r.text, "enc"), hidden(r.text, "uuid")
        if not uid:  # 兜底：uuid 也出现在二维码图片地址里
            img_m = re.search(r'/createqr\?uuid=([a-f0-9]+)&', r.text)
            uid = img_m.group(1) if img_m else ""
        if not uid:
            raise RuntimeError("登录页未下发 uuid")
        img = s.get(f"{BASE}/createqr", params={"uuid": uid, "fid": -1}, timeout=15)
        (STATE / "qr.png").write_bytes(img.content)
        (STATE / "qr_ascii.txt").write_text(qr_to_ascii(img.content), encoding="utf-8")
        print(f"[QR] 已保存二维码 {STATE / 'qr.png'}（{len(img.content)} bytes）", flush=True)
        return enc, uid

    print("[Spike] 学习通扫码登录 PoC 启动", flush=True)
    enc, uid = fresh_qr()
    print("[TIP] 请用学习通 App 扫码并在手机上确认登录", flush=True)

    hard_deadline = time.time() + TOTAL_WAIT
    qr_deadline = time.time() + QR_TTL
    confirmed = False
    while time.time() < hard_deadline:
        time.sleep(3)
        try:
            r = s.post(f"{BASE}/getauthstatus/v2",
                       data={"enc": enc, "uuid": uid,
                             "doubleFactorLogin": "0", "forbidotherlogin": "0"},
                       timeout=15)
            d = r.json()
        except Exception as e:
            print(f"[POLL] 异常（{e}），继续轮询", flush=True)
            continue

        if d.get("status"):
            confirmed = True
            print("[OK] 手机端已确认，登录成功", flush=True)
            break
        t = d.get("type")
        if t == 4:
            print(f"[WAIT] 已扫码，等待手机确认（{d.get('nickname', '')}）", flush=True)
        elif t == 2 or time.time() > qr_deadline:
            print("[EXPIRED] 二维码已过期，自动刷新", flush=True)
            enc, uid = fresh_qr()
            qr_deadline = time.time() + QR_TTL
        elif t == 6:
            print("[CANCEL] 手机端取消了登录", flush=True)
            return 3
        elif t == 7:
            print(f"[ERR] {d.get('mes', '')}，刷新二维码", flush=True)
            enc, uid = fresh_qr()
            qr_deadline = time.time() + QR_TTL
        else:
            print("[POLL] 等待扫码…", flush=True)

    if not confirmed:
        print("[TIMEOUT] 6 分钟内未确认，退出", flush=True)
        return 2

    # 会话有效性验证：base 页可访问且未跳回登录页
    base = s.get("https://i.chaoxing.com/base", timeout=20)
    logged_in = not any(mk in base.url or mk in base.text
                        for mk in ("passport2.chaoxing.com/login", "用户登录"))
    cookies = {c.name: c.value for c in s.cookies}
    (STATE / "cookies.json").write_text(
        json.dumps(cookies, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[VERIFY] 会话有效={logged_in}，共 {len(cookies)} 个 Cookie → state/cookies.json",
          flush=True)
    if logged_in:
        m = re.search(r"userName[\"']?\s*[:=]\s*[\"']([^\"']+)", base.text)
        if m:
            print(f"[USER] {m.group(1)}", flush=True)
    return 0 if logged_in else 4


if __name__ == "__main__":
    sys.exit(main())
