"""章节型课程资料采集（V1.2.2）：知识点卡片里的 document 附件。

接口链路（2026-11-09 真会话实测探明）：
1. mooc1-api /gas/knowledge（必须手机 App UA，桌面 UA 403）→ 章节树
   [{id, name, layer}]：layer=1 是章标题（卡片为空），layer≥2 是知识点；
   本平台 fields 只认 id/name/layer（chapterName 等字段名静默丢弃）
2. mooc1 /knowledge/cards?knowledgeid=..&num=0 → HTML 内嵌 `mArg = {...}` JSON，
   attachments[] 里 type=="document" 的 property 串含
   name（真文件名）/type（扩展名）/objectid/size/pagenum
3. mooc1 /ananas/status/{objectid} → {download: 带签名限时直链, filename, length,
   pdf: 官方转档 PDF（老 .doc/.ppt 试着用它入库；无转档则跳过）}
4. 签名直链直接下载（无 Referer 要求）

风控：沿用 ChaoxingHTTP 限速；连续 NO_DOC_ABORT 个知识点无文档附件即认为
该课章节以视频为主，提前止损（章节全视频的课程很常见）。
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from pathlib import Path

import httpx

from app.models import Course
from app.providers.chaoxing.client import ChaoxingHTTP
from app.providers.chaoxing.homework import MOBILE_UA

from .provider import _enter_course

log = logging.getLogger("kb.chapters")

URL_TREE = "https://mooc1-api.chaoxing.com/gas/knowledge"
URL_CARDS = "https://mooc1.chaoxing.com/knowledge/cards"
URL_STATUS = "https://mooc1.chaoxing.com/ananas/status/"

# 卡片里可入库的文档扩展名（与资料库 DEFAULT_TYPES 对齐）；LEGACY 走转档 PDF 尝试
DOC_EXTS = {".pdf", ".docx", ".pptx", ".txt", ".md"}
LEGACY_EXTS = {".doc", ".ppt"}
# 防失控：单课最多探多少知识点 / 收多少文件 / 连续多少节点无文档就止损
MAX_NODES = 200
MAX_FILES = 300
NO_DOC_ABORT = 15


def fetch_chapter_tree(http: ChaoxingHTTP, course: Course) -> list[dict]:
    """章节树（layer≥2 的知识点）。空树 = 该课无章节结构（资料挂资料库）。"""
    import time
    entry = _enter_course(http, course)
    r = http.get(URL_TREE, params={
        "courseid": course.provider_course_id, "clazzid": course.clazz_id,
        "cpi": entry.get("cpi") or "", "ut": "s",
        "fields": "id,name,layer", "time": str(int(time.time() * 1000))},
        headers={"User-Agent": MOBILE_UA})
    if r.status_code != 200:
        raise RuntimeError(f"章节树接口返回 {r.status_code}")
    data = json.loads(r.text).get("data", [])
    return [x for x in data if str(x.get("layer")) != "1" and x.get("id")]


def _extract_marg_attachments(html: str) -> list[dict]:
    """卡片页 `mArg = {...}` 的 attachments（字符串感知的括号配平提取）。"""
    m = re.search(r"mArg = (\{)", html)
    if not m:
        return []
    start = m.start(1)
    depth, in_str, esc = 0, False, False
    for i in range(start, len(html)):
        ch = html[i]
        if esc:
            esc = False
            continue
        if ch == "\\":
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(html[start:i + 1]).get("attachments", [])
                except (ValueError, TypeError):
                    return []
    return []


def _node_documents(http: ChaoxingHTTP, course: Course, node: dict) -> list[dict]:
    """单个知识点的 document 附件（property 字符串解析成 dict）。"""
    entry = _enter_course(http, course)
    r = http.get(URL_CARDS, params={
        "knowledgeid": node["id"], "courseid": course.provider_course_id,
        "clazzid": course.clazz_id, "cpi": entry.get("cpi") or "",
        "num": "0", "isTar": "false", "hasPreview": "false"})
    out = []
    for att in _extract_marg_attachments(r.text):
        if att.get("type") != "document":
            continue
        prop = att.get("property")
        try:
            prop = json.loads(prop) if isinstance(prop, str) else (prop or {})
        except (ValueError, TypeError):
            continue
        name = str(prop.get("name", "")).strip()
        ext = str(prop.get("type", "")).lower()
        if not name or len(name) > 200 or ext not in (DOC_EXTS | LEGACY_EXTS):
            continue
        out.append({
            "name": name, "ext": ext,
            "objectid": str(prop.get("objectid", "")),
            "size": int(prop.get("size") or 0),
            "node": str(node.get("name", "")).strip()[:60],
        })
    return out


def walk_chapter_materials(http: ChaoxingHTTP, course: Course,
                           progress: Callable[[int, str], None] | None = None
                           ) -> tuple[list[dict], int]:
    """扫整课知识点，收集文档附件。返回 (附件列表, 实际探测的节点数)。

    连续 NO_DOC_ABORT 个节点无文档 → 判定视频课提前止损。
    """
    files: list[dict] = []
    nodes = fetch_chapter_tree(http, course)[:MAX_NODES]
    empty_streak = 0
    probed = 0
    for node in nodes:
        if len(files) >= MAX_FILES:
            break
        probed += 1
        if progress:
            progress(len(files), str(node.get("name", ""))[:24])
        try:
            docs = _node_documents(http, course, node)
        except Exception as e:  # noqa: BLE001
            log.warning("知识点卡片失败 %s: %s", node.get("name"), e)
            docs = []
        if docs:
            empty_streak = 0
            files.extend(docs)
        else:
            empty_streak += 1
            if empty_streak >= NO_DOC_ABORT and not files:
                log.info("章节以非文档为主（连续 %d 节点无附件），提前止损: %s",
                         empty_streak, course.name)
                break
    return files, probed


def resolve_download(http: ChaoxingHTTP, material: dict) -> dict | None:
    """objectid → ananas/status 签名信息。老格式（.doc/.ppt）优先官方转档 PDF。"""
    oid = material.get("objectid", "")
    if not oid:
        return None
    try:
        r = http.get(URL_STATUS + oid)
        d = r.json() if r.status_code == 200 else {}
    except Exception as e:  # noqa: BLE001
        log.warning("ananas/status 失败 %s: %s", oid[:8], e)
        return None
    if not d.get("download"):
        return None
    info = {"download": d["download"], "filename": d.get("filename") or material["name"],
            "length": int(d.get("length") or 0), "pdf": d.get("pdf", ""),
            "is_pdf_fallback": False}
    if material.get("ext") in LEGACY_EXTS and info["pdf"]:
        info["is_pdf_fallback"] = True  # 原件解析不了，试试官方转档 PDF
    return info


def _dest_path(info: dict, material: dict, save_dir: Path, is_pdf: bool) -> Path:
    fname = info["filename"]
    if is_pdf:  # 官方转档 PDF：内容是 PDF，后缀必须跟着改，否则解析器认不出
        fname = fname.rsplit(".", 1)[0] + ".pdf"
    safe = re.sub(r'[<>:"/\\|?*]', "_", fname)[:110]
    stem, dot, suffix = safe.rpartition(".")
    return save_dir / (f"{stem}_{material['objectid'][:8]}.{suffix}" if dot else
                       f"{safe}_{material['objectid'][:8]}")


def download_chapter_file(http: ChaoxingHTTP, material: dict, info: dict,
                          save_dir: Path) -> Path | None:
    """按签名信息下载；转档 PDF 需校验 %PDF 魔数（有的老文件没转档，返回的是占位页）。

    确定性文件名（原名+objectid 前 8 位）→ 已存在即跳过下载（与资料库增量策略一致）。
    """
    for url, is_pdf in ([("pdf", True), ("download", False)] if info.get("is_pdf_fallback")
                        else [("download", False)]):
        path = _dest_path(info, material, save_dir, is_pdf)
        if path.exists():  # 增量：已下载过直接复用（远端变更由 content_hash 层面兜底）
            return path
        try:
            with httpx.Client(timeout=120, follow_redirects=True) as c:
                resp = c.get(info[url])
                if resp.status_code != 200 or len(resp.content) < 64:
                    continue
                if is_pdf and not resp.content.startswith(b"%PDF"):
                    continue  # 转档不存在（占位页），下次试原件或放弃
                path.write_bytes(resp.content)
                return path
        except Exception as e:  # noqa: BLE001
            log.warning("章节文件下载失败 %s: %s", info.get("filename"), e)
    return None
