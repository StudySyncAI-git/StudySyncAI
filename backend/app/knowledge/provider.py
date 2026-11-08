"""学习通资料下载 + 入库编排"""
from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path
from urllib.parse import unquote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db import make_session
from app.knowledge.ingest import chunk_document, file_hash
from app.knowledge.models import KbChunk, KbDocument
from app.knowledge.search import tokenize
from app.models import Course
from app.providers.chaoxing.client import ChaoxingHTTP

log = logging.getLogger("kb.provider")

URL_DATALIST = "https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/stu-datalist"
URL_DOWNLOAD = "https://mooc1.chaoxing.com/coursedata/downloadData"

# 全局进度（单用户场景够用）
_ingest_state: dict = {"running": False, "course_id": 0, "total": 0, "done": 0,
                       "failed": 0, "current": "", "finished_at": 0.0}


def _parse_materials(html: str) -> list[dict]:
    items = []
    for m in re.finditer(
            r"<dt onclick=\"toOpen\('([^']*)','([^']*)',(\d+),'([^']*)',\s*"
            r"'([^']*)','([^']*)',([^,]+),([^,]+),'([^']*)','([^']*)'", html):
        raw_name, dtype, dataid, fenc = m.group(1), m.group(2), m.group(3), m.group(10)
        items.append({"type": dtype, "name": unquote(raw_name),
                      "data_id": int(dataid), "enc": fenc})
    return items


def list_materials(http: ChaoxingHTTP, course: Course) -> list[dict]:
    """课程资料列表（顶层；afolder 为文件夹，enc 用于下钻——MVP 只取顶层文件）"""
    r = http.get(URL_DATALIST, params={
        "courseid": course.provider_course_id, "clazzid": course.clazz_id,
        "cpi": _course_cpi(course) or "", "ut": "s"})
    return _parse_materials(r.text)


def _course_cpi(course: Course) -> str:
    """courses 表没有 cpi（canonical 里有但未存）——从原始响应的 cpi 藏在 name 字段
    的课程空间 URL 里？MVP：固定用 fetch 时的 cpi（大部分课程的 cpi 全局一致）。"""
    return "562811111"  # 用户空间的 cpi（个人空间维度，非课程维度）


def _download(http: ChaoxingHTTP, course: Course, material: dict,
              save_dir: Path) -> Path | None:
    """下载单个资料文件（302 签名 URL → CDN，需 Referer）"""
    import httpx
    # 学习通限速客户端不管 302——直接用裸 httpx 走完整签名流程
    r = http._client.get(URL_DOWNLOAD, params={
        "dataId": material["data_id"], "classId": course.clazz_id,
        "cpi": _course_cpi(course), "courseId": course.provider_course_id,
        "ut": "s"}, follow_redirects=False)
    if r.status_code != 302:
        log.warning("下载 %s 返回 %s", material["name"], r.status_code)
        return None
    cdn = r.headers.get("Location", "")
    if not cdn:
        return None
    safe_name = re.sub(r'[<>:"/\\|?*]', "_", material["name"])[:120]
    path = save_dir / safe_name
    if path.exists():  # 已有（增量跳过重下载，除非 hash 变化——MVP 直接跳）
        return path
    try:
        import httpx
        with httpx.Client(timeout=120, follow_redirects=True,
                          headers={"Referer": "https://pan-yz.chaoxing.com/"}) as c:
            with c.stream("GET", cdn) as r:
                r.raise_for_status()
                with open(path, "wb") as f:
                    for blk in r.iter_bytes(65536):
                        f.write(blk)
        return path if path.stat().st_size > 0 else None
    except Exception as e:  # noqa: BLE001
        log.warning("CDN 下载失败 %s: %s", material["name"], e)
        if path.exists():
            path.unlink()
        return None


def ingest_course(course_id: int, material_types: set[str] | None = None) -> dict:
    """同步入库（由 API 的后台线程调用）：下载 → 解析 → 分块 → 写 kb 表"""
    db: Session = make_session()
    s = get_settings()
    course = db.get(Course, course_id)
    if course is None:
        return {"error": "课程不存在"}
    save_dir = s.data_dir / "kb" / f"{course.id}"
    save_dir.mkdir(parents=True, exist_ok=True)
    http = ChaoxingHTTP(min_interval=1.5)

    materials = [m for m in list_materials(http, course)
                 if m["type"] != "afolder"]
    if material_types:
        materials = [m for m in materials
                     if any(m["name"].lower().endswith(f".{t}") for t in material_types)]
    _ingest_state.update(running=True, course_id=course_id, total=len(materials),
                         done=0, failed=0, current="")
    log.info("知识库入库：%s（%d 个文件）", course.name, len(materials))
    for mat in materials:
        _ingest_state["current"] = mat["name"]
        try:
            path = _download(http, course, mat, save_dir)
            if path is None:
                _ingest_state["failed"] += 1
                continue
            h = file_hash(path)
            doc = db.scalars(select(KbDocument).where(
                KbDocument.course_id == course.id,
                KbDocument.data_id == mat["data_id"])).first()
            if doc is not None and doc.content_hash == h:
                _ingest_state["done"] += 1
                continue  # 未变，跳过
            if doc is None:
                doc = KbDocument(course_id=course.id, data_id=mat["data_id"],
                                 name=mat["name"], file_path=str(path))
                db.add(doc)
                db.flush()
            else:
                doc.file_path = str(path)
            # 清旧块
            db.query(KbChunk).filter(KbChunk.doc_id == doc.id).delete()
            chunks = chunk_document(path)
            for ch in chunks:
                db.add(KbChunk(doc_id=doc.id, course_id=course.id,
                               ordinal=ch["ordinal"], page=ch["page"],
                               text=ch["text"], tokens=" ".join(tokenize(ch["text"]))))
            doc.name = mat["name"]
            doc.file_path = str(path)
            doc.file_type = path.suffix.lstrip(".").lower()
            doc.size = path.stat().st_size
            doc.chunk_count = len(chunks)
            doc.content_hash = h
            doc.status = "indexed"
            doc.error = ""
            doc.ingested_at = time.time()
            db.commit()
            _ingest_state["done"] += 1
            log.info("  ✓ %s（%d 块）", mat["name"], len(chunks))
        except Exception as e:  # noqa: BLE001
            db.rollback()
            _ingest_state["failed"] += 1
            log.warning("  ✗ %s: %s", mat["name"], e)
    _ingest_state.update(running=False, finished_at=time.time(), current="")
    return {"done": _ingest_state["done"], "failed": _ingest_state["failed"],
            "total": _ingest_state["total"]}


def ingest_course_async(course_id: int, material_types: set[str] | None = None) -> bool:
    if _ingest_state["running"]:
        return False
    threading.Thread(target=ingest_course,
                     args=(course_id, material_types), daemon=True).start()
    return True


def ingest_status() -> dict:
    return dict(_ingest_state)
