"""学习通扫码登录（接口规格见 docs/05-学习通接口清单.md §2.1）。

不接触用户密码、不接触验证码；二维码约 170s 过期自动刷新；绝不自动重登。
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

from app.providers.chaoxing.client import PASSPORT, ChaoxingHTTP

log = logging.getLogger("cx.auth")


@dataclass
class QRCode:
    png: bytes
    uuid: str


def _hidden(html: str, name: str) -> str:
    m = re.search(rf'<input[^>]*\bid="{name}"[^>]*>', html)
    if not m:
        return ""
    v = re.search(r'value="([^"]*)"', m.group(0))
    return v.group(1) if v else ""


def create_qr(http: ChaoxingHTTP) -> QRCode:
    """取新二维码（uuid/enc 由登录页下发；属性顺序不定，需顺序无关解析）。"""
    r = http.get(f"{PASSPORT}/login")
    r.raise_for_status()
    uid = _hidden(r.text, "uuid")
    if not uid:  # 兜底：uuid 同时出现在二维码图片地址里
        m = re.search(r'/createqr\?uuid=([a-f0-9]+)&', r.text)
        uid = m.group(1) if m else ""
    if not uid:
        raise RuntimeError("登录页未下发 uuid")
    img = http.get(f"{PASSPORT}/createqr", params={"uuid": uid, "fid": -1})
    img.raise_for_status()
    return QRCode(png=img.content, uuid=uid)


def poll_once(http: ChaoxingHTTP, enc: str, uuid: str) -> dict:
    """轮询一次扫码状态（不睡眠，由调用方控制节奏）。"""
    r = http.post(f"{PASSPORT}/getauthstatus/v2", data={
        "enc": enc, "uuid": uuid,
        "doubleFactorLogin": "0", "forbidotherlogin": "0"})
    return r.json()


def login_flow(http: ChaoxingHTTP, on_qr=None, on_status=None,
               total_timeout: float = 360.0) -> bool:
    """完整扫码登录流程。on_qr(QRCode) 用于展示二维码；on_status(str) 用于状态播报。

    返回 True=登录成功并已保存会话。
    """
    hard_deadline = time.time() + total_timeout
    while time.time() < hard_deadline:
        r = http.get(f"{PASSPORT}/login")
        enc, uid = _hidden(r.text, "enc"), _hidden(r.text, "uuid")
        if not uid:
            m = re.search(r'/createqr\?uuid=([a-f0-9]+)&', r.text)
            uid = m.group(1) if m else ""
        if not uid or not enc:
            raise RuntimeError("登录页未下发 uuid/enc")
        qr = QRCode(png=http.get(
            f"{PASSPORT}/createqr", params={"uuid": uid, "fid": -1}).content, uuid=uid)
        if on_qr:
            on_qr(qr)
        qr_deadline = time.time() + 170
        while time.time() < min(qr_deadline, hard_deadline):
            time.sleep(3)
            d = poll_once(http, enc, uid)
            if d.get("status"):
                n = http.save_cookies()
                log.info("扫码登录成功（%d cookies）", n)
                if on_status:
                    on_status(f"登录成功，已保存 {n} 个会话 Cookie")
                return True
            t = d.get("type")
            if t == 4 and on_status:
                on_status(f"已扫码，等待手机确认（{d.get('nickname', '')}）")
            elif t == 2:
                if on_status:
                    on_status("二维码已过期，自动刷新")
                break
            elif t == 6:
                if on_status:
                    on_status("手机端取消了登录")
                return False
            elif t == 7 and on_status:
                on_status(f"服务端提示：{d.get('mes', '')}，刷新二维码")
                break
    if on_status:
        on_status("超时未确认")
    return False
