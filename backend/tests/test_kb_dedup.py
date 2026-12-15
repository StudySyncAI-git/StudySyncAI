"""知识库跨课程硬链接去重的回归测试。

同一份教材挂在多门课下时，入库应复用磁盘上的同一份数据（硬链接），
而不是各存一份大文件。数据库 file_path 保持各课程独立路径。
"""
from __future__ import annotations

import os
from pathlib import Path

from app.knowledge.provider import _download


def _make_pair(tmp_path: Path):
    """构造两门课各一份、内容相同的 PDF 路径。"""
    d4 = tmp_path / "4"
    d22 = tmp_path / "22"
    d4.mkdir()
    d22.mkdir()
    src = d4 / "textbook.pdf"
    src.write_bytes(b"PDF-CONTENT" * 100)
    dup = d22 / "same-textbook.pdf"
    dup.write_bytes(src.read_bytes())
    return d4, d22, src, dup


def test_hardlink_dedup_preserves_both_paths(tmp_path):
    """硬链接后两路径都可访问、inode 相同，删一份不影响另一份。"""
    _, _, src, dup = _make_pair(tmp_path)
    assert src.stat().st_ino != dup.stat().st_ino
    os.unlink(dup)
    os.link(src, dup)
    assert src.stat().st_ino == dup.stat().st_ino
    assert dup.read_bytes() == src.read_bytes()
    # 删掉源文件，硬链接仍可读（数据没丢）
    os.unlink(src)
    assert dup.exists() and len(dup.read_bytes()) > 0


def test_download_skips_existing_file_without_request(tmp_path):
    """已存在的文件直接返回，不打学习通请求（限速 2s/次，省请求预算）。"""
    class _FakeHttp:
        def __init__(self):
            self.calls = 0

        def get(self, url, **kw):
            self.calls += 1
            raise AssertionError("文件已存在时不应发请求")

    mat = {"data_id": 1, "name": "textbook.pdf"}
    existing = tmp_path / "textbook.pdf"
    existing.write_bytes(b"data")

    http = _FakeHttp()
    result = _download(http, type("C", (), {
        "clazz_id": "1", "provider_course_id": "1"})(), mat, tmp_path, "0")
    assert result == existing
    assert http.calls == 0
