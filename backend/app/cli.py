"""StudySync AI CLI（V1.0）。

用法：
  python -m app.cli init                 # 建库（alembic 迁移）
  python -m app.cli auth-microsoft       # 设备码流授权（token 入 keyring）
  python -m app.cli login-chaoxing       # 学习通扫码登录（Cookie 入 keyring）
  python -m app.cli demo-push [--bump]   # MockProvider → To Do 全链路演示
  python -m app.cli poll [--no-push]     # 单轮采集（默认同步 To Do；--no-push 仅入库）
  python -m app.cli serve                # 完整服务（API+调度器+界面）http://127.0.0.1:8710
  python -m app.cli autostart            # 注册开机自启（--remove 注销）
  python -m app.cli parse-queue          # AI 人工确认队列
  python -m app.cli status               # 数据库与授权状态
"""
from __future__ import annotations

import sys

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db import make_session
from app.models import Base, Course, SourceTask, SyncRecord, TodoTask
from app.providers.mock import MockProvider
from app.sync.engine import SyncEngine
from app.sync.graph_client import AuthError, GraphClient


def _out(msg: str) -> None:
    print(msg, flush=True)


def cmd_init() -> int:
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    from alembic import command
    from alembic.config import Config

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    _out(f"[OK] 数据库就绪：{s.db_path}")
    return 0


def cmd_auth_microsoft() -> int:
    s = get_settings()
    g = GraphClient(s)
    try:
        flow = g.start_device_flow()
    except AuthError as e:
        _out(f"[FAIL] {e}")
        return 1
    _out("=" * 52)
    _out("请在浏览器打开: " + flow["verification_uri"])
    _out("输入代码:     " + flow["user_code"])
    _out("=" * 52)
    _out("[TIP] 登录你的 Microsoft 账号并确认授权（等待中，最长 15 分钟）")
    try:
        g.complete_device_flow(flow["device_code"], timeout=int(flow.get("expires_in", 900)),
                               interval=int(flow.get("interval", 5)))
    except AuthError as e:
        _out(f"[FAIL] {e}")
        return 1
    _out("[OK] 授权成功，令牌已存入 Windows 凭据管理器")
    list_id = g.ensure_list(s.todo_list_name)
    _out(f"[OK] To Do 列表「{s.todo_list_name}」就绪：{list_id}")
    return 0


def cmd_status() -> int:
    s = get_settings()
    g = GraphClient(s)
    db = make_session()
    _out(f"MS_CLIENT_ID: {'已配置' if s.ms_client_id else '未配置（.env）'}")
    _out(f"Microsoft 授权: {'已授权' if g.has_refresh_token() else '未授权'}")
    from app.providers.chaoxing.client import ChaoxingHTTP
    _out(f"学习通会话: {'已登录' if ChaoxingHTTP().has_session() else '未登录（login-chaoxing）'}")
    if not s.db_path.exists():
        _out("数据库: 未初始化（先运行 init）")
        return 0
    _out(f"课程 {db.scalar(select(func.count(Course.id)))} 门 | "
         f"任务 {db.scalar(select(func.count(SourceTask.id)))} 条 | "
         f"映射 {db.scalar(select(func.count(TodoTask.id)))} 条 | "
         f"同步记录 {db.scalar(select(func.count(SyncRecord.id)))} 条")
    return 0


def cmd_demo_push(bump: bool = False) -> int:
    s = get_settings()
    g = GraphClient(s)
    if not g.has_refresh_token():
        _out("[FAIL] 未授权，请先运行 auth-microsoft")
        return 1
    db = make_session()
    provider = MockProvider(bump_due=bump)
    engine = SyncEngine(db, g, s.todo_list_name)
    stats: dict[str, int] = {}
    for course in provider.fetch_courses():
        for task in provider.fetch_tasks(course):
            r = engine.push(course, task)
            stats[r.action] = stats.get(r.action, 0) + 1
            _out(f"  [{r.action:^8}] {task.item_type:8} {task.title} {r.detail}")
    _out(f"[DONE] {stats}")
    return 0 if "error" not in stats else 1


def cmd_login_chaoxing() -> int:
    from app.providers.chaoxing import ChaoxingProvider
    from app.providers.chaoxing.client import ChaoxingHTTP

    s = get_settings()
    provider = ChaoxingProvider(ChaoxingHTTP(min_interval=s.http_min_interval))

    def on_qr(qr) -> None:
        qr_path = s.data_dir / "chaoxing_qr.png"
        qr_path.write_bytes(qr.png)
        _out(f"[QR] 二维码已保存：{qr_path}（请用学习通 App 扫码并确认）")

    def on_status(msg: str) -> None:
        _out(f"  .. {msg}")

    if provider.login(on_qr=on_qr, on_status=on_status):
        _out("[OK] 学习通会话已保存（Windows 凭据管理器）")
        return 0
    _out("[FAIL] 登录未完成")
    return 1


def cmd_poll(no_push: bool = False) -> int:
    from app.sync.pipeline import poll_once

    s = get_settings()
    stats = poll_once(make_session(), s, push_to_todo=not no_push)
    for k, v in stats.items():
        _out(f"  {k:>10}: {v}")
    if stats.get("error") == "login_expired":
        _out("[TIP] 学习通会话过期：python -m app.cli login-chaoxing 重新扫码")
        return 1
    if stats.get("error"):
        return 1
    return 0


def cmd_parse_queue() -> int:
    import json as _json

    from sqlalchemy import select as _sel

    from app.models import ParseRecord, SourceTask
    db = make_session()
    rows = db.scalars(_sel(SourceTask).where(
        SourceTask.status == "manual_required")).all()
    if not rows:
        _out("[OK] 人工确认队列为空")
        return 0
    for st in rows:
        rec = db.scalar(_sel(ParseRecord).where(
            ParseRecord.source_task_id == st.id).order_by(ParseRecord.id.desc()))
        ai = _json.loads(rec.output_json) if rec and rec.output_json else {}
        _out(f"  #{st.id} [{st.item_type}] {st.title}")
        if ai:
            _out(f"       AI: {ai.get('classification')} 置信度 {ai.get('confidence')}"
                 f" | {ai.get('reason', '')[:40]}")
            if rec and rec.error:
                _out(f"       问题: {rec.error}")
    _out("[TIP] 确认: python -m app.cli parse-confirm <id> [--type homework] "
         "[--title 标题] [--due 2026-11-20 18:00]；驳回: parse-reject <id>")
    return 0


def _argval(args: list[str], key: str) -> str | None:
    if key in args:
        i = args.index(key)
        if i + 1 < len(args):
            return args[i + 1]
    return None


def cmd_parse_confirm(st_id: int, args: list[str]) -> int:
    from app.sync.engine import SyncEngine
    s = get_settings()
    if not GraphClient(s).has_refresh_token():
        _out("[FAIL] 未授权 Microsoft，请先 auth-microsoft")
        return 1
    engine = SyncEngine(make_session(), GraphClient(s), s.todo_list_name)
    due = _argval(args, "--due")
    title = _argval(args, "--title")
    item_type = _argval(args, "--type")
    importance = _argval(args, "--importance")
    r = engine.apply_manual(st_id, item_type=item_type, title=title,
                            due_at_iso=due, importance=importance)
    _out(f"[{r.action}] {r.detail}")
    return 0 if r.action != "error" else 1


def cmd_parse_reject(st_id: int) -> int:
    from app.sync.engine import SyncEngine
    engine = SyncEngine(make_session(), None, get_settings().todo_list_name)
    r = engine.reject_manual(st_id)
    _out(f"[{r.action}] {r.detail}")
    return 0


def cmd_serve() -> int:
    """前台运行完整服务：API + 调度器（.env 里 POLL_ENABLED=1 后自动轮询）。"""
    import uvicorn

    s = get_settings()
    _out(f"[SERVE] http://{s.host}:{s.port}（Ctrl+C 退出）")
    uvicorn.run("app.main:app", host=s.host, port=s.port,
                log_level=s.log_level.lower(),
                reload=bool(getattr(s, "dev_reload", False)))
    return 0


def cmd_autostart(install: bool) -> int:
    """注册/注销开机自启（当前用户 Run 注册表键：登录即启动服务并打开界面）。"""
    import winreg
    from pathlib import Path

    backend_dir = Path(__file__).resolve().parents[1]
    bat = backend_dir / "scripts" / "StudySyncAutostart.bat"
    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    name = "StudySyncAI"
    if install:
        bat.parent.mkdir(exist_ok=True)
        bat.write_text(
            "@echo off\r\n"
            f'cd /d "{backend_dir}"\r\n'
            f'start "StudySync" /min ".venv\\Scripts\\python.exe" -m app.cli serve\r\n'
            "timeout /t 6 /nobreak >nul\r\n"
            'start "" "http://127.0.0.1:8710"\r\n',
            encoding="gbk")  # cmd 代码页 936：中文路径需 ANSI 编码
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, f'"{bat}"')
        _out(f"[OK] 开机自启已注册（当前用户登录时生效）")
        _out(f"     启动脚本：{bat}")
        return 0
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
        _out("[OK] 开机自启已注销")
    except FileNotFoundError:
        _out("[SKIP] 本来就没有注册")
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    setup_logging("WARNING")
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        _out(__doc__)
        return 0
    cmd = args[0]
    if cmd == "init":
        return cmd_init()
    if cmd == "auth-microsoft":
        return cmd_auth_microsoft()
    if cmd == "status":
        return cmd_status()
    if cmd == "demo-push":
        return cmd_demo_push(bump="--bump" in args)
    if cmd == "login-chaoxing":
        return cmd_login_chaoxing()
    if cmd == "poll":
        return cmd_poll(no_push="--no-push" in args)
    if cmd == "parse-queue":
        return cmd_parse_queue()
    if cmd == "parse-confirm":
        try:
            return cmd_parse_confirm(int(args[1]), args)
        except (IndexError, ValueError):
            _out("用法: parse-confirm <id> [--type ...] [--title ...] [--due ...]")
            return 2
    if cmd == "parse-reject":
        try:
            return cmd_parse_reject(int(args[1]))
        except (IndexError, ValueError):
            _out("用法: parse-reject <id>")
            return 2
    if cmd == "serve":
        return cmd_serve()
    if cmd == "autostart":
        return cmd_autostart("--remove" not in args)
    if cmd == "uninstall-autostart":
        return cmd_autostart(False)
    _out(f"未知命令: {cmd}\n{__doc__}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
