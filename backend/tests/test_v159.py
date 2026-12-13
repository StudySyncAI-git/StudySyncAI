"""V1.5.9 回归测试：进度条按**总进度**移动。

旧实现 percent = done/total，而 done/total 只有最后一个阶段才传值，
抓取阶段（耗时大头）进度条一直卡 0%，最后才跳到 99%。
"""
from __future__ import annotations

from app.sync import progress as prog
from app.sync.progress import STAGES


def test_stage_weights_sum_to_100():
    assert sum(w for _, w in STAGES) == 100


def test_early_stage_is_not_zero():
    """旧 bug 的核心：抓取阶段 percent 恒为 0。"""
    prog.start("连接学习通")
    prog.update("读取通知")
    assert prog.snapshot()["percent"] > 0


def test_percent_advances_across_stages():
    prog.start("连接学习通")
    seen = []
    for name, _ in STAGES:
        prog.update(name)
        seen.append(prog.snapshot()["percent"])
    # 阶段推进 → 总进度单调递增
    assert seen == sorted(seen)
    assert seen[0] < seen[-1]
    assert seen[-1] <= 99  # 100 留给 finish()


def test_stage_fraction_interpolates():
    """阶段内 done/total 插值：任务入库与同步从 base 走到 base+权重。"""
    prog.start("连接学习通")
    prog.update("任务入库与同步", done=0, total=10)
    base = prog.snapshot()["percent"]
    prog.update("任务入库与同步", done=5, total=10)
    mid = prog.snapshot()["percent"]
    prog.update("任务入库与同步", done=10, total=10)
    end = prog.snapshot()["percent"]
    assert base < mid < end
    assert end <= 99


def test_percent_never_goes_backwards():
    prog.start("连接学习通")
    prog.update("AI 分析新通知")
    high = prog.snapshot()["percent"]
    prog.update("读取通知")  # 阶段回跳
    assert prog.snapshot()["percent"] >= high


def test_unknown_stage_keeps_percent():
    prog.start("连接学习通")
    prog.update("读取课程列表")
    before = prog.snapshot()["percent"]
    prog.update("读取通知 / 消息 / 作业列表")  # 管线里的总括阶段，未注册权重
    assert prog.snapshot()["percent"] == before


def test_start_resets_percent():
    prog.start("连接学习通")
    prog.update("任务入库与同步", done=10, total=10)
    assert prog.snapshot()["percent"] > 0
    prog.start("新一轮")
    assert prog.snapshot()["percent"] == 0


def test_fetch_substages_are_registered():
    """provider.fetch_tasks 里新加的细分阶段必须有权重，否则抓取期进度条不动。"""
    names = {n for n, _ in STAGES}
    for n in ("读取通知", "读取考试列表", "读取作业列表", "识别 AI 实践作业"):
        assert n in names
