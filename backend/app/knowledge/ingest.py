"""文档 → 分块提取（PDF/DOCX/PPTX/TXT/MD）"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

log = logging.getLogger("kb.ingest")

CHUNK_SIZE = 800     # 字符/块
CHUNK_OVERLAP = 120  # 重叠保证语义连续


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return h.hexdigest()


def extract_pages(path: Path) -> list[tuple[int, str]]:
    """返回 [(页/slide 序号, 文本), ...]"""
    suffix = path.suffix.lower()
    pages: list[tuple[int, str]] = []
    if suffix == ".pdf":
        import pymupdf
        doc = pymupdf.open(str(path))
        for i, page in enumerate(doc):
            pages.append((i + 1, page.get_text()))
        doc.close()
    elif suffix == ".docx":
        import docx
        d = docx.Document(str(path))
        text = "\n".join(p.text for p in d.paragraphs if p.text.strip())
        for table in d.tables:
            for row in table.rows:
                text += "\n" + " | ".join(c.text.strip() for c in row.cells if c.text.strip())
        pages.append((1, text))
    elif suffix in (".pptx", ".ppt"):
        from pptx import Presentation
        prs = Presentation(str(path))
        for i, slide in enumerate(prs.slides):
            texts = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    for para in shape.text_frame.paragraphs:
                        t = "".join(run.text for run in para.runs).strip()
                        if t:
                            texts.append(t)
            pages.append((i + 1, "\n".join(texts)))
    elif suffix in (".txt", ".md"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        pages.append((1, text))
    return pages


def chunk_document(path: Path) -> list[dict]:
    """文档 → [{ordinal, page, text}]"""
    pages = extract_pages(path)
    chunks: list[dict] = []
    buf, buf_page = "", 1
    ordinal = 0
    for page_no, text in pages:
        text = text.strip()
        if not text:
            continue
        # 按段落切，超长段落按 CHUNK_SIZE 硬切
        for para in text.split("\n"):
            para = para.strip()
            if not para:
                continue
            while len(para) > CHUNK_SIZE:
                if len(buf) + len(para[:CHUNK_SIZE]) >= CHUNK_SIZE:
                    chunks.append({"ordinal": ordinal, "page": buf_page, "text": buf})
                    ordinal += 1
                    # 保留尾部重叠
                    buf = buf[-CHUNK_OVERLAP:] if len(buf) > CHUNK_OVERLAP else ""
                buf += para[:CHUNK_SIZE]
                para = para[CHUNK_SIZE:]
            buf += ("\n" if buf else "") + para
            if len(buf) >= CHUNK_SIZE:
                chunks.append({"ordinal": ordinal, "page": buf_page, "text": buf})
                ordinal += 1
                buf = buf[-CHUNK_OVERLAP:] if len(buf) > CHUNK_OVERLAP else ""
                buf_page = page_no
        if not buf:
            buf_page = page_no
    if buf.strip():
        chunks.append({"ordinal": ordinal, "page": buf_page, "text": buf})
    return chunks
