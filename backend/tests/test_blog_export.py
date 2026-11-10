"""博客快照导出：脱敏边界 + 落盘。"""
import json

from app.models import Course, SourceTask, UserSetting
from app.sync.blog_export import (
    SETTING_KEY,
    build_snapshot,
    export_snapshot,
    get_blog_path,
    set_blog_path,
    snapshot_info,
)


def _mk_task(db, cid: int, *, st_type="homework", status="completed",
             title="线性代数第三章作业", pid="t1"):
    st = SourceTask(provider="chaoxing", course_id=cid, item_type=st_type,
                    provider_item_id=pid, title=title, content_hash="h" + pid,
                    status=status, raw_json="{}")
    db.add(st)
    return st


def test_snapshot_no_privacy_leak(db):
    """快照只含聚合数字：课程名/任务标题绝不出现。"""
    c = Course(name="计算机导论A", provider="chaoxing",
                        provider_course_id="c1", clazz_id="cz1")
    db.add(c)
    db.flush()
    _mk_task(db, c.id)
    db.commit()
    raw = json.dumps(build_snapshot(db), ensure_ascii=False)
    assert "计算机导论A" not in raw
    assert "线性代数" not in raw
    assert build_snapshot(db)["tasks"]["by_type"] == {"homework": 1}


def test_snapshot_skips_notice(db):
    """notice（公告）不进任务统计。"""
    c = Course(name="c", provider="chaoxing",
                        provider_course_id="c2", clazz_id="cz2")
    db.add(c)
    db.flush()
    _mk_task(db, c.id, st_type="notice", pid="n1")
    db.commit()
    assert build_snapshot(db)["tasks"]["done_total"] == 0


def test_export_roundtrip(db, tmp_path):
    """路径配置 + 导出落盘 + 快照 JSON 可解析。"""
    set_blog_path(db, str(tmp_path))
    assert get_blog_path(db) == str(tmp_path)
    r = export_snapshot(db)
    assert r["ok"] and r["cells"] == 182
    data = json.loads((tmp_path / "source" / "studysync" / "snapshot.json")
                      .read_text(encoding="utf-8"))
    assert data["focus"]["days"] == 182


def test_export_without_path(db):
    """未配置路径：明确报错不炸。"""
    db.merge(UserSetting(key=SETTING_KEY, value=""))
    db.commit()
    r = export_snapshot(db)
    assert not r["ok"] and "未配置" in r["error"]


def test_snapshot_info_roundtrip(db, tmp_path):
    """设置页状态：导出后能读到上次时间/格数；页面就绪标记跟 index.html 走。"""
    set_blog_path(db, str(tmp_path))
    export_snapshot(db)
    info = snapshot_info(get_blog_path(db))
    assert info["cells"] == 182
    assert info["last_export"]  # generated_at 非空
    assert info["has_page"] is False  # 页面文件由博客侧提供，导出不管它
    (tmp_path / "source" / "studysync" / "index.html").write_text("x", encoding="utf-8")
    assert snapshot_info(str(tmp_path))["has_page"] is True


def test_snapshot_info_tolerates_bad_state(db, tmp_path):
    """空路径 / 目录不存在 / 快照坏 JSON：全空返回不炸。"""
    empty = {"last_export": "", "cells": 0, "has_page": False}
    assert snapshot_info("") == empty
    assert snapshot_info(str(tmp_path / "不存在")) == empty
    d = tmp_path / "source" / "studysync"
    d.mkdir(parents=True)
    (d / "snapshot.json").write_text("{坏的", encoding="utf-8")
    assert snapshot_info(str(tmp_path)) == empty
