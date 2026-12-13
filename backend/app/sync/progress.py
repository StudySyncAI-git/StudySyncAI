"""采集进度快照（进程内，供前端轮询展示）。

管线运行在 APScheduler 线程或 HTTP 请求线程里；前端 POST /poll 是同步长连接，
期间另开 GET /system/poll-progress 读取这里的快照即可实时显示阶段/百分比。
"""
from __future__ import annotations

import threading
import time

_lock = threading.Lock()

# 阶段权重（合计 100）：percent 表示**总进度**而非单阶段进度。
# V1.5.9 修复：旧实现 percent = done/total，而 done/total 只有最后一个阶段
# （任务入库与同步）才传值 → 前面的抓取阶段（耗时大头，实测 ~12s）进度条一直
# 停在 0%，最后才从 0 跳到 99%。改为「已完成阶段权重 + 当前阶段内比例」。
STAGES: list[tuple[str, int]] = [
    ("连接学习通", 2),
    ("读取课程列表", 3),
    ("读取通知", 12),
    ("读取考试列表", 6),
    ("读取作业列表", 6),
    ("识别 AI 实践作业", 6),
    ("刷新作业答题卡进度", 20),
    ("AI 分析新通知", 20),
    ("任务入库与同步", 25),
]
_STAGE_INDEX = {name: i for i, (name, _) in enumerate(STAGES)}

_state: dict = {
    "running": False,
    "stage": "空闲",
    "done": 0,
    "total": 0,
    "percent": 0,
    "message": "",
    "started_at": None,
    "updated_at": None,
    "last_stats": None,
    # 最近一次失败（V1.5.8）：后台/启动轮次失败时前端无感——首页只在手动点
    # 「立即采集」时才读这里的快照。持久化 kind + 时间戳，让首页/登录页能
    # 主动展示「会话已过期」而不是看起来像「开关没生效」。
    "last_error": None,
}


def start(label: str = "准备采集") -> None:
    with _lock:
        _state.update(running=True, stage=label, done=0, total=0, percent=0,
                      message="", started_at=time.time(), updated_at=time.time(),
                      last_stats=None, last_error=None)


def update(stage: str, done: int | None = None, total: int | None = None,
           message: str | None = None) -> None:
    with _lock:
        _state["stage"] = stage
        if done is not None:
            _state["done"] = int(done)
        if total is not None:
            _state["total"] = int(total)
        if message is not None:
            _state["message"] = message
        i = _STAGE_INDEX.get(stage)
        if i is not None:
            base = sum(w for _, w in STAGES[:i])
            weight = STAGES[i][1]
            frac = 0.0
            if total and total > 0 and done is not None:
                frac = min(max(done / total, 0.0), 1.0)
            # 单调不减：阶段回跳/重试不会让进度条倒退；封顶 99，100 留给 finish()
            _state["percent"] = max(_state["percent"], min(99, int(base + weight * frac)))
        _state["updated_at"] = time.time()


def finish(stats: dict | None = None) -> None:
    with _lock:
        _state.update(running=False, stage="完成", percent=100,
                      message="", updated_at=time.time(), last_stats=stats,
                      last_error=None)


def fail(message: str, kind: str = "") -> None:
    """标记本轮失败。kind：login_expired / antispider / error（空=未分类）。

    last_error 会一直保留到下一轮 start()，供前端在轮次结束后仍能读到失败原因。
    """
    with _lock:
        _state.update(running=False, stage="失败", percent=0,
                      message=message[:200], updated_at=time.time(),
                      last_error={"kind": kind, "message": message[:200],
                                  "at": time.time()})


def snapshot() -> dict:
    with _lock:
        d = dict(_state)
    if d["running"] and d["started_at"]:
        d["elapsed_s"] = round(time.time() - d["started_at"], 1)
    else:
        d["elapsed_s"] = None
    return d


def clear_error() -> None:
    """清掉残留的失败记录（重新扫码成功后调用）。

    否则首页会一直挂着上一轮的「会话已过期」横幅，直到下一轮采集才消。
    """
    with _lock:
        _state["last_error"] = None
