"""学习通资料下载 + 入库编排

接口链路（2026-11 实测）：
1. courselistdata          → 每门课的入口链接（含各自 cpi）
2. mooc1 stucoursemiddle   → 302 到 mycourse/stu?enc=…（enc 在最终 URL 里；此步建立课程会话）
3. stu-datalist?isAjax     → 资料列表片段（toOpen 条目；不带 enc 时部分课程返回守门页）
4. search-stu?dataId=文件夹 → 文件夹内容（下钻；响应会混入当前层条目，按 data_id 去重）
"""
from __future__ import annotations

import logging
import os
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

URL_COURSELIST = "https://mooc2-ans.chaoxing.com/mooc2-ans/visit/courselistdata"
URL_MIDDLE = "https://mooc1.chaoxing.com/visit/stucoursemiddle"
URL_DATALIST = "https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/stu-datalist"
URL_SEARCH = "https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/search-stu"
URL_DOWNLOAD = "https://mooc1.chaoxing.com/coursedata/downloadData"

# 默认只入库可解析的文本文档（视频/压缩包下载了也没法检索）。
# 注意：旧版 Office 二进制格式（.doc/.ppt）python-docx/python-pptx 不支持，排除并明说。
DEFAULT_TYPES = {"pdf", "docx", "pptx", "txt", "md"}
LEGACY_TYPES = (".doc", ".ppt")
# 防失控：文件夹最多下钻 3 层 / 访问 80 个文件夹 / 收集 300 个文件
MAX_DEPTH = 3
MAX_FOLDERS = 80
MAX_FILES = 300

# 全局进度（单用户场景够用）
_ingest_state: dict = {"running": False, "course_id": 0, "total": 0, "done": 0,
                       "failed": 0, "current": "", "finished_at": 0.0,
                       "last_result": None}

# 课程入口缓存：(courseid, clazzid) → {cpi, enc, ts}
_entry_cache: dict[tuple[str, str], dict] = {}
_ENTRY_TTL = 600.0


class KbAccessError(RuntimeError):
    """学习通拒绝访问资料页（守门页），且重进课程后仍未解除"""


_DT_RE = re.compile(
    r"<dt onclick=\"toOpen\('([^']*)','([^']*)',(\d+),'([^']*)',\s*"
    r"'([^']*)','([^']*)',([^,]+),([^,]+),'([^']*)','([^']*)'")


def _parse_materials(html: str) -> list[dict]:
    items = []
    for m in _DT_RE.finditer(html):
        raw_name, dtype, dataid, fenc = m.group(1), m.group(2), m.group(3), m.group(10)
        items.append({"type": dtype, "name": unquote(raw_name),
                      "data_id": int(dataid), "enc": fenc})
    return items


def _list_cpi_map(http: ChaoxingHTTP) -> dict[tuple[str, str], str]:
    """课程列表 → {(courseid, clazzid): cpi}（cpi 每门课不同，不能全局硬编码）"""
    r = http.get(URL_COURSELIST, params={
        "courseType": 1, "courseFid": "", "courseTeacherid": 0, "courseOrderBy": 0})
    out = {}
    for m in re.finditer(
            r"stucoursemiddle\?courseid=(\d+)&clazzid=(\d+)&cpi=(\d+)", r.text):
        out[(m.group(1), m.group(2))] = m.group(3)
    return out


def _enter_course(http: ChaoxingHTTP, course: Course, force: bool = False) -> dict:
    """进一次课程（stucoursemiddle → mycourse/stu?enc=…）：拿每课 cpi + enc，
    同时建立课程会话——不解锁时部分课程的资料页只回「没有访问权限」守门页。"""
    key = (course.provider_course_id, course.clazz_id)
    now = time.time()
    if not force:
        hit = _entry_cache.get(key)
        if hit and now - hit["ts"] < _ENTRY_TTL and hit.get("enc"):
            return hit
    cpi = _list_cpi_map(http).get(key, "")
    r = http.get(URL_MIDDLE, params={
        "courseid": course.provider_course_id, "clazzid": course.clazz_id,
        "cpi": cpi or "0", "ismooc2": "1", "v": "2"})
    enc = ""
    m = re.search(r"enc=([a-f0-9]{32})", str(r.url))
    if not m:
        m = re.search(r'id="enc"[^>]*value="([a-f0-9]{32})"', r.text)
    if m:
        enc = m.group(1)
    mc = re.search(r"cpi=(\d+)", str(r.url))
    if mc:
        cpi = mc.group(1)
    entry = {"cpi": cpi, "enc": enc, "ts": now}
    _entry_cache[key] = entry
    return entry


def _fetch_list(http: ChaoxingHTTP, course: Course, entry: dict,
                data_id: str = "") -> str:
    """拉资料列表片段（isAjax）。data_id 非空 = 下钻该文件夹。"""
    url = URL_SEARCH if data_id else URL_DATALIST
    params: dict = {
        "courseid" if not data_id else "courseId": course.provider_course_id,
        "clazzid" if not data_id else "classId": course.clazz_id,
        "ut": "s", "isAjax": "isAjax",
    }
    if data_id:
        params.update({"cpi": entry.get("cpi") or "", "dataId": data_id,
                       "dataName": "", "parent": "", "flag": "s",
                       "edit": "", "openc": ""})
    else:
        params.update({"cpi": entry.get("cpi") or ""})
    if entry.get("enc"):
        params["enc"] = entry["enc"]
    return http.get(url, params=params).text


def list_materials(http: ChaoxingHTTP, course: Course) -> list[dict]:
    """课程资料列表（顶层；afolder 为文件夹）。守门自动重进一次课程再试。"""
    entry = _enter_course(http, course)
    html = _fetch_list(http, course, entry)
    if "没有此页面访问权限" in html:
        entry = _enter_course(http, course, force=True)
        html = _fetch_list(http, course, entry)
        if "没有此页面访问权限" in html:
            raise KbAccessError(
                "学习通拒绝访问该课程的资料页（重进课程后仍未解除，"
                "可能需要浏览器里打开一次该课程）")
    return _parse_materials(html)


def walk_materials(http: ChaoxingHTTP, course: Course,
                   progress=None) -> tuple[list[dict], int]:
    """顶层 + 递归文件夹里的全部文件（BFS，按 data_id 全局去重）。
    progress(文件数, 正在扫的文件夹) 让 UI 实时看到扫描进展。"""
    files: dict[int, dict] = {}
    folders_seen = 0
    queue: list[tuple[str, str, int]] = []  # (data_id, name, depth)
    for m in list_materials(http, course):
        if m["type"] == "afolder":
            queue.append((str(m["data_id"]), m["name"], 1))
        else:
            files[m["data_id"]] = m
    if progress:
        progress(len(files), "顶层")
    while queue and folders_seen < MAX_FOLDERS and len(files) < MAX_FILES:
        fid, fname, depth = queue.pop(0)
        folders_seen += 1
        if depth > MAX_DEPTH:
            continue
        if progress:
            progress(len(files), fname)
        try:
            html = _fetch_list(http, course, _entry_cache.get(
                (course.provider_course_id, course.clazz_id), {"cpi": "", "enc": ""}),
                data_id=fid)
        except Exception as e:  # noqa: BLE001
            log.warning("文件夹下钻失败 %s: %s", fname, e)
            continue
        for m in _parse_materials(html):
            if m["type"] == "afolder":
                if depth < MAX_DEPTH and m["data_id"] != int(fid):
                    queue.append((str(m["data_id"]), m["name"], depth + 1))
            elif m["data_id"] not in files:
                files[m["data_id"]] = m
    return list(files.values()), folders_seen


def _download(http: ChaoxingHTTP, course: Course, material: dict,
              save_dir: Path, cpi: str) -> Path | None:
    """下载单个资料文件（302 签名 URL → CDN，需 Referer）"""
    import httpx
    safe_name = re.sub(r'[<>:"/\\|?*]', "_", material["name"])[:120]
    path = save_dir / safe_name
    # 已有文件先跳过：避免为不用的文件白打一次请求（限速 2s/次，一轮几十个文件）
    if path.exists():  # 增量跳过重下载（内容变更由 ingest_course 的 hash 比对兜底）
        return path
    # 走 http.get() 而非裸 _client：保留 _throttle 限速 + _guard 风控/登录态检查。
    # follow_redirects=False 必须显式传：客户端默认跟随重定向，而签名 URL 的
    # Location 要自己取出来给 CDN 用（带 Referer），不能让 httpx 直接跟。
    r = http.get(URL_DOWNLOAD, params={
        "dataId": material["data_id"], "classId": course.clazz_id,
        "cpi": cpi or "0", "courseId": course.provider_course_id,
        "ut": "s"}, follow_redirects=False)
    if r.status_code == 302:
        cdn = r.headers.get("Location", "")
        if not cdn:
            return None
        try:
            with httpx.Client(timeout=120, follow_redirects=True,
                              headers={"Referer": "https://pan-yz.chaoxing.com/"}) as c:
                with c.stream("GET", cdn) as resp:
                    resp.raise_for_status()
                    with open(path, "wb") as f:
                        for blk in resp.iter_bytes(65536):
                            f.write(blk)
        except Exception as e:  # noqa: BLE001
            log.warning("CDN 下载失败 %s: %s", material["name"], e)
            if path.exists():
                path.unlink()
            return None
    elif r.status_code == 200 and "text/html" not in r.headers.get(
            "content-type", "").lower():
        # 个别文件不走 302，直接把文件体返回
        try:
            with open(path, "wb") as f:
                f.write(r.content)
        except Exception as e:  # noqa: BLE001
            log.warning("直出下载失败 %s: %s", material["name"], e)
            return None
    else:
        log.warning("下载 %s 返回 %s", material["name"], r.status_code)
        return None
    return path if path.stat().st_size > 0 else None


def ingest_course(course_id: int, material_types: set[str] | None = None) -> dict:
    """同步入库（由 API 的后台线程调用）：扫描（含文件夹下钻）→ 下载 → 解析 → 写 kb 表"""
    db: Session = make_session()
    s = get_settings()
    course = db.get(Course, course_id)
    if course is None:
        return {"error": "课程不存在"}
    save_dir = s.data_dir / "kb" / f"{course.id}"
    save_dir.mkdir(parents=True, exist_ok=True)
    http = ChaoxingHTTP(min_interval=1.5)
    types = material_types or DEFAULT_TYPES
    result = {"course_id": course.id, "course_name": course.name,
              "total": 0, "done": 0, "failed": 0, "folders": 0,
              "error": "", "message": "", "finished_at": 0.0}

    _ingest_state.update(running=True, course_id=course_id, total=0,
                         done=0, failed=0, current="正在读取资料清单…")
    try:
        # ── 扫描阶段（资料库文件夹 + 章节知识点卡片）──
        def _scan_progress(n_files: int, folder: str) -> None:
            _ingest_state.update(
                current=f"扫描「{folder[:24]}」（已发现 {n_files} 个文件）",
                total=n_files)

        materials_all, folders = walk_materials(http, course, progress=_scan_progress)
        result["folders"] = folders
        # V1.2.2：章节型课程——资料挂知识点卡片里的（视频课自动止损，见 chapters.py）
        from app.knowledge.chapters import walk_chapter_materials
        try:
            chapter_docs, nodes_probed = walk_chapter_materials(
                http, course, progress=_scan_progress)
        except Exception as e:  # noqa: BLE001
            chapter_docs, nodes_probed = [], 0
            log.warning("章节扫描失败（不影响资料库部分）：%s", e)
        result["chapter_nodes"] = nodes_probed
        result["chapter_files"] = len(chapter_docs)
        materials = [m for m in materials_all
                     if m["name"].lower().endswith(tuple(f".{t}" for t in types))]
        legacy = sum(1 for m in materials_all
                     if m["name"].lower().endswith(LEGACY_TYPES))
        # 章节 .doc/.ppt 会在下载阶段尝试官方转档 PDF，失败才算跳过（计入 failed）
        from app.knowledge.chapters import download_chapter_file, resolve_download
        all_mats: list[dict] = materials + chapter_docs
        _ingest_state.update(total=len(all_mats))
        result["total"] = len(all_mats)
        log.info("知识库入库：%s（资料库 %d + 章节 %d，扫了 %d 个文件夹 %d 个知识点）",
                 course.name, len(materials), len(chapter_docs), folders,
                 result.get("chapter_nodes", 0))
        if legacy:
            result["message"] = f"另有 {legacy} 个旧版 Office 文件（.doc/.ppt）暂不支持解析，已跳过"
        if not all_mats:
            result["message"] = (
                "资料库与章节都为空——老师没有上传可解析的文档"
                if not materials_all and not chapter_docs else
                f"找到文件但都不是可解析的文档类型（支持 {'/'.join(sorted(types))}，"
                "章节里的旧版 .doc/.ppt 会尝试官方转档 PDF）")
            return result

        # ── 下载入库阶段 ──
        for mat in all_mats:
            _ingest_state["current"] = mat["name"]
            try:
                is_chapter = "objectid" in mat
                if is_chapter:
                    info = resolve_download(http, mat)
                    path = download_chapter_file(http, mat, info, save_dir) if info else None
                else:
                    path = _download(http, course, mat, save_dir,
                                     _entry_cache.get((course.provider_course_id,
                                                       course.clazz_id), {}).get("cpi", ""))
                if path is None:
                    _ingest_state["failed"] += 1
                    continue
                h = file_hash(path)
                # 跨课程内容去重（V1.6）：同一份教材常挂在多门课下（如高数上册
                # 在 course 4 与 22 各一份 ~300MB）。若库里已有相同 content_hash
                # 的文档且源文件仍在，把刚下载的副本换成指向它的硬链接——
                # 两个课程各自路径不变（数据库引用不动），磁盘只存一份。
                try:
                    # 只找其他课程的孪生文档：本课程的同名文档在下面正常走
                    # 内容变更流程，不能被去重逻辑替换掉 source of truth。
                    twin = db.scalars(select(KbDocument).where(
                        KbDocument.content_hash == h,
                        KbDocument.course_id != course.id,
                    ).limit(1)).first()
                except Exception:  # noqa: BLE001  去重失败不影响正常入库
                    twin = None
                if twin is not None and twin.file_path and \
                        Path(twin.file_path).exists() and \
                        os.path.normcase(os.path.abspath(twin.file_path)) != \
                        os.path.normcase(os.path.abspath(str(path))):
                    try:
                        os.unlink(path)
                        os.link(twin.file_path, path)
                        log.info("  ♻ 跨课程去重：%s → 复用 %s", mat["name"],
                                 twin.file_path)
                    except OSError as e:
                        log.debug("跨课程去重跳过（%s）", e)
                if is_chapter:
                    doc = db.scalars(select(KbDocument).where(
                        KbDocument.course_id == course.id,
                        KbDocument.objectid == mat["objectid"])).first()
                else:
                    doc = db.scalars(select(KbDocument).where(
                        KbDocument.course_id == course.id,
                        KbDocument.data_id == mat["data_id"])).first()
                if doc is not None and doc.content_hash == h:
                    _ingest_state["done"] += 1
                    continue  # 未变，跳过
                if doc is None:
                    doc = KbDocument(course_id=course.id,
                                     data_id=mat.get("data_id", 0),
                                     objectid=mat.get("objectid", ""),
                                     origin="chapter" if is_chapter else "folder",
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
        result["done"] = _ingest_state["done"]
        result["failed"] = _ingest_state["failed"]
        if result["failed"]:
            result["message"] = (f"{result['failed']} 个文件下载或解析失败（详见日志）。"
                                 + result.get("message", ""))
        return result
    except KbAccessError as e:
        result["error"] = str(e)
        log.warning("知识库入库受阻（%s）：%s", course.name, e)
        return result
    except Exception as e:  # noqa: BLE001
        result["error"] = f"入库异常：{e}"
        log.exception("知识库入库异常（%s）", course.name)
        return result
    finally:
        result["finished_at"] = time.time()
        _ingest_state.update(running=False, current="",
                             finished_at=result["finished_at"],
                             last_result=result)
        db.close()


def ingest_course_async(course_id: int, material_types: set[str] | None = None) -> bool:
    if _ingest_state["running"]:
        return False
    threading.Thread(target=ingest_course,
                     args=(course_id, material_types), daemon=True).start()
    return True


def ingest_status() -> dict:
    return dict(_ingest_state)
