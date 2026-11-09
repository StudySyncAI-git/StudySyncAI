"""V1.2.2 章节型课程资料采集的单元测试（全部离线 mock）。

接口链路见 app/knowledge/chapters.py 模块头注释。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from app.knowledge import chapters


def _course():
    return SimpleNamespace(provider_course_id="111", clazz_id="222", name="测试课")


def _card_html(attachments: list[dict]) -> str:
    """拼一个卡片页：mArg JSON 内嵌（property 是 JSON 字符串，嵌套引号转义真实存在）。"""
    marg = json.dumps({"attachments": attachments}, ensure_ascii=False)
    return f'<html><script> mArg = {marg}; uParse(".ans-cc", null, mArg); </script></html>'


def _doc_att(name: str, ext: str, oid: str = "a" * 32) -> dict:
    prop = json.dumps({"name": name, "type": ext, "objectid": oid,
                       "size": 100, "pagenum": 3}, ensure_ascii=False)
    return {"type": "document", "property": prop, "aid": 1}


# ---------------- 卡片页 mArg 提取 ----------------

def test_extract_marg_nested_json():
    html = _card_html([_doc_att("第1节矩阵.PPT", ".ppt"),
                       {"type": "video", "property": "{}"},
                       {"type": "document", "property": "不是json"}])
    atts = chapters._extract_marg_attachments(html)
    assert len(atts) == 3
    assert atts[0]["type"] == "document"


def test_extract_marg_garbage():
    assert chapters._extract_marg_attachments("<html>没有数据</html>") == []
    assert chapters._extract_marg_attachments('mArg = {"attachments": [坏掉的') == []


# ---------------- 知识点附件解析（类型过滤） ----------------

def test_node_documents_filters_types(monkeypatch):
    monkeypatch.setattr(chapters, "_enter_course", lambda http, course: {"cpi": "9"})
    html = _card_html([
        _doc_att("讲义.pdf", ".pdf", oid="b" * 32),
        _doc_att("课件.pptx", ".pptx", oid="c" * 32),
        _doc_att("老古董.doc", ".doc", oid="d" * 32),      # legacy → 收，下载时试转档
        _doc_att("病毒.exe", ".exe", oid="e" * 32),        # 不可解析类型 → 弃
        {"type": "video", "property": "{}"},                # 非文档 → 弃
        _doc_att("", ".pdf", oid="f" * 32),                 # 无名 → 弃
    ])
    fake_resp = SimpleNamespace(text=html)
    fake_http = SimpleNamespace(get=lambda url, **kw: fake_resp)
    docs = chapters._node_documents(fake_http, _course(), {"id": 1, "name": "1.1 xx"})
    assert [d["ext"] for d in docs] == [".pdf", ".pptx", ".doc"]
    assert docs[0]["objectid"] == "b" * 32
    assert docs[0]["node"] == "1.1 xx"


# ---------------- 整课扫描：止损与收集 ----------------

def test_walk_aborts_on_video_course(monkeypatch):
    """连续 NO_DOC_ABORT 个知识点无文档 → 提前停，不再烧请求。"""
    nodes = [{"id": i, "name": f"视频{i}", "layer": 2} for i in range(50)]
    monkeypatch.setattr(chapters, "fetch_chapter_tree", lambda http, c: nodes)
    monkeypatch.setattr(chapters, "_node_documents", lambda *a, **kw: [])
    files, probed = chapters.walk_chapter_materials(None, _course())
    assert files == []
    assert probed == chapters.NO_DOC_ABORT


def test_walk_collects_and_dedups(monkeypatch):
    nodes = [{"id": i, "name": f"节{i}", "layer": 2} for i in range(5)]
    monkeypatch.setattr(chapters, "fetch_chapter_tree", lambda http, c: nodes)
    calls = []

    def fake_docs(http, course, node):
        calls.append(node["id"])
        return [{"name": f"讲义{node['id']}.pdf", "ext": ".pdf",
                 "objectid": f"{node['id']:032x}", "size": 1, "node": node["name"]}]

    monkeypatch.setattr(chapters, "_node_documents", fake_docs)
    files, probed = chapters.walk_chapter_materials(None, _course())
    assert len(files) == 5 and probed == 5
    assert len({f["objectid"] for f in files}) == 5


# ---------------- 下载：转档 PDF 的魔数校验与后缀 ----------------

class _FakeResp:
    def __init__(self, content: bytes, status: int = 200):
        self.content, self.status_code = content, status


def test_download_pdf_fallback_suffix(monkeypatch, tmp_path):
    """老 .ppt 走转档 PDF：内容是 PDF 必须存成 .pdf 后缀，否则解析器认不出。"""
    made = {}

    class FakeClient:
        def __init__(self, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, url):
            made[url] = True
            return _FakeResp(b"%PDF-1.7 " + b"x" * 200)

    monkeypatch.setattr(chapters.httpx, "Client", FakeClient)
    mat = {"name": "第1节矩阵.PPT", "ext": ".ppt", "objectid": "ab12" + "0" * 28}
    info = {"download": "http://d/original", "filename": "第1节矩阵.PPT",
            "pdf": "http://d/converted", "is_pdf_fallback": True, "length": 1}
    path = chapters.download_chapter_file(None, mat, info, tmp_path)
    assert path is not None and path.suffix == ".pdf"
    assert made == {"http://d/converted": True}  # 只试转档版，不再下原件
    assert path.stat().st_size > 200


def test_download_rejects_placeholder_pdf(monkeypatch, tmp_path):
    """无转档时返回的是占位页（PNG）——魔数校验拒绝后回退原件。"""
    got = []

    class FakeClient:
        def __init__(self, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, url):
            got.append(url)
            return _FakeResp(b"\x89PNG\r\n\x1a\n" + b"y" * 200 if "converted" in url
                             else b"PK\x03\x04" + b"z" * 200)

    monkeypatch.setattr(chapters.httpx, "Client", FakeClient)
    mat = {"name": "老古董.ppt", "ext": ".ppt", "objectid": "cd34" + "0" * 28}
    info = {"download": "http://d/original", "filename": "老古董.ppt",
            "pdf": "http://d/converted", "is_pdf_fallback": True, "length": 1}
    path = chapters.download_chapter_file(None, mat, info, tmp_path)
    assert path is not None and path.suffix == ".ppt"  # 回退到原件
    assert len(got) == 2
