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

安装版（PyInstaller frozen）专属：
  StudySync.exe                         # 双击 = 启动服务并打开界面（已启动则只开界面）
  StudySync.exe --reminder <id> <stage> # 系统计划任务到点回调（提示音+Toast）
  StudySync.exe --migrate-from <dir>    # 把开发版 data 目录迁到 %APPDATA%\StudySync
"""
from __future__ import annotations

import sys

from sqlalchemy import func, select

from app.core.config import FROZEN, get_settings
from app.core.logging import setup_logging
from app.db import make_session
from app.models import Base, Course, SourceTask, SyncRecord, TodoTask
from app.providers.mock import MockProvider
from app.sync.engine import SyncEngine
from app.sync.graph_client import AuthError, GraphClient


def _out(msg: str) -> None:
    # 安装版无控制台（windowed）：stdout 可能是 None，print 静默即可
    try:
        print(msg, flush=True)
    except Exception:  # noqa: BLE001
        pass


def _ensure_streams() -> None:
    """windowed 启动（双击 exe）时 sys.stdout/stderr 为 None：
    uvicorn 默认日志 handler 挂在 stderr 上会炸 → 统一并入 data/app.log。"""
    if sys.stdout is not None and sys.stderr is not None:
        return
    from app.core.config import FROZEN, BACKEND_DIR
    if FROZEN:
        BACKEND_DIR.joinpath("data").mkdir(parents=True, exist_ok=True)
        f = open(BACKEND_DIR / "data" / "app.log", "a",
                 buffering=1, encoding="utf-8", errors="replace")
        if sys.stdout is None:
            sys.stdout = f  # type: ignore[assignment]
        if sys.stderr is None:
            sys.stderr = f  # type: ignore[assignment]
    else:  # 理论不会走到：开发期总 has 控制台
        import os
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w")  # type: ignore[assignment]
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w")  # type: ignore[assignment]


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


def _port_alive(host: str, port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def cmd_reminder(task_id: int, stage: str) -> int:
    """系统计划任务到点回调：提示音 + Toast（安装版由 StudySync.exe 触发）。"""
    from app.sync.reminders import fire_notification

    fire_notification(task_id, stage)
    return 0


def cmd_migrate_from(src: str, force: bool = False) -> int:
    """把开发版 data 目录（含 studysync.db、提示音、知识库）迁到安装版数据目录。"""
    import shutil
    from pathlib import Path

    s = get_settings()
    src_dir = Path(src).expanduser().resolve()
    if not src_dir.is_dir():
        _out(f"[FAIL] 源目录不存在：{src_dir}")
        return 1
    db_dst = s.data_dir / "studysync.db"
    if db_dst.exists() and not force:
        _out(f"[FAIL] 目标已有数据库：{db_dst}（加 --force 覆盖）")
        return 1
    s.data_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    for p in src_dir.rglob("*"):
        if p.is_file() and p.suffix not in (".lock", ".log", ".log.1", ".log.2"):
            rel = p.relative_to(src_dir)
            dst = s.data_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            n += 1
    _out(f"[OK] 已迁移 {n} 个文件 → {s.data_dir}")
    _out("[TIP] 学习通 Cookie / Microsoft 令牌在凭据管理器（机器级），无需迁移")
    return 0


def cmd_gui() -> int:
    """安装版双击入口：独立桌面窗口（pywebview/WebView2）。

    V1.2.6 起关窗默认驻后台（托盘），托盘菜单「退出」才是真正退出。
    """
    import threading
    import time

    s = get_settings()
    # 手机互联（V1.2.4）：开启后绑 0.0.0.0（按生效配置，设置页可改，重启生效）
    from app.core.lan import bind_host
    from app.db import make_session
    s.host = bind_host(make_session())
    url = f"http://127.0.0.1:{s.port}"

    def _wait_ready(timeout: float = 60.0) -> bool:
        for _ in range(int(timeout / 0.5)):
            time.sleep(0.5)
            if _port_alive("127.0.0.1", s.port):  # 0.0.0.0 监听也覆盖回环，Windows 连不了 0.0.0.0
                return True
        return False

    if _port_alive("127.0.0.1", s.port):
        # 已有实例：优先唤起它的窗口（V1.2.6），失败再开独立浏览窗口
        try:
            import urllib.request
            urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{s.port}/api/system/show-window", method="POST"),
                timeout=3)
            return 0
        except Exception:  # noqa: BLE001
            _open_desktop_window(url)
            return 0

    try:
        import webview  # noqa: F401  探测
        has_webview = True
    except ImportError:
        has_webview = False

    if has_webview:
        import uvicorn

        from app.core import tray

        # GUI 模式内联起服务（不走 cmd_serve）——IPv6 转发也得在这里挂上，
        # 否则打包版双击启动只有 IPv4 监听，校园网手机连不上。
        if s.host == "0.0.0.0":
            from app.core.ipv6_relay import start_ipv6_relay
            start_ipv6_relay(s.port)

        config = uvicorn.Config("app.main:app", host=s.host, port=s.port,
                                log_level=s.log_level.lower())
        server = uvicorn.Server(config)
        threading.Thread(target=server.run, daemon=True).start()
        if not _wait_ready():
            _out(f"[WARN] 服务未就绪，可手动访问 {url}")

        def _on_closing() -> bool:
            """关窗 → 隐藏驻后台（托盘「退出」时放行真关闭）。

            签名必须零参：pywebview 按参数签名分发——零参直接调用；
            带参会走 func(*args) 分支抛 TypeError 被吞，Cancel 永远不设
            （V1.2.6 首版实测关窗仍退出，就是这个坑）。
            """
            if tray.window_ref["quitting"]:
                return True
            try:
                window.hide()
            except Exception:  # noqa: BLE001
                return True  # 隐藏都失败就放行退出，别把用户锁死
            tray.notify_hidden(icon)
            return False  # False = 取消关闭

        def _on_quit() -> None:
            server.should_exit = True
            try:
                window.destroy()  # 让 webview.start() 返回、主线程退出
            except Exception:  # noqa: BLE001
                pass

        window = webview.create_window("StudySync AI", url, width=1280, height=860,
                                       min_size=(980, 640))
        window.events.closing += _on_closing
        tray.window_ref["w"] = window
        icon = tray.start_tray(_on_quit)   # 无 pystray 时 None：退回关窗即退出
        if icon is None:
            window.events.closing -= _on_closing  # 没有托盘就不能拦截关闭，否则没法退出

        webview.start()                     # 阻塞到窗口真正关闭（GUI 须主线程）
        tray.window_ref["quitting"] = True
        if icon is not None:
            try:
                icon.stop()
            except Exception:  # noqa: BLE001
                pass
        server.should_exit = True
        time.sleep(1)
        return 0

    # 无 pywebview（理论上安装版不会走到）：外窗 + 主线程跑服务
    def _open_later() -> None:
        if _wait_ready():
            _open_desktop_window(url)

    threading.Thread(target=_open_later, daemon=True).start()
    return cmd_serve()


def _open_desktop_window(url: str) -> None:
    """优先 pywebview 原生窗口（安装版）；否则 Edge --app 独立窗口；最后系统浏览器。"""
    try:
        import webview
        webview.create_window("StudySync AI", url, width=1280, height=860,
                              min_size=(980, 640))
        webview.start()  # 阻塞直至窗口关闭
        return
    except ImportError:
        pass
    import os
    import subprocess
    import webbrowser

    for p in (os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
              os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe")):
        if os.path.exists(p):
            subprocess.Popen([p, f"--app={url}", "--window-size=1280,860"])
            return
    webbrowser.open(url)


def cmd_serve() -> int:
    """前台运行完整服务：API + 调度器（.env 里 POLL_ENABLED=1 后自动轮询）。"""
    import uvicorn

    s = get_settings()
    from app.core.lan import bind_host
    from app.db import make_session
    s.host = bind_host(make_session())
    # 校园网 IPv4 常做客户端隔离；全局 IPv6 不受影响，补一个 IPv6→IPv4 转发线程
    if s.host == "0.0.0.0":
        from app.core.ipv6_relay import start_ipv6_relay
        start_ipv6_relay(s.port)
    _out(f"[SERVE] http://{s.host}:{s.port}（Ctrl+C 退出）")
    uvicorn.run("app.main:app", host=s.host, port=s.port,
                log_level=s.log_level.lower(),
                reload=bool(getattr(s, "dev_reload", False)))
    return 0


def cmd_autostart(install: bool) -> int:
    """注册/注销开机自启（当前用户 Run 注册表键：登录即启动服务并打开界面）。"""
    import winreg
    from pathlib import Path

    from app.core.config import exe_path

    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    name = "StudySyncAI"
    if install:
        if FROZEN:
            target = f'"{exe_path()}"'  # 安装版：直接指 exe（无参 = 启动+开界面）
        else:
            backend_dir = Path(__file__).resolve().parents[1]
            bat = backend_dir / "scripts" / "StudySyncAutostart.bat"
            bat.parent.mkdir(exist_ok=True)
            bat.write_text(
                "@echo off\r\n"
                f'cd /d "{backend_dir}"\r\n'
                f'start "StudySync" /min ".venv\\Scripts\\python.exe" -m app.cli serve\r\n'
                "timeout /t 6 /nobreak >nul\r\n"
                'start "" "http://127.0.0.1:8710"\r\n',
                encoding="gbk")  # cmd 代码页 936：中文路径需 ANSI 编码
            target = f'"{bat}"'
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, target)
        _out("[OK] 开机自启已注册（当前用户登录时生效）")
        if not FROZEN:
            _out("     启动脚本：" + str(Path(__file__).resolve().parents[1]
                                       / "scripts" / "StudySyncAutostart.bat"))
        return 0
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
        _out("[OK] 开机自启已注销")
    except FileNotFoundError:
        _out("[SKIP] 本来就没有注册")
    return 0


def cmd_cleanup_tasks() -> int:
    """卸载钩子：注销所有 StudySyncRM_* 系统计划任务 + Run 自启键。"""
    import subprocess

    from app.sync.reminders import NO_WINDOW

    cmd_autostart(False)
    try:
        r = subprocess.run(
            ["schtasks", "/Query", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, creationflags=NO_WINDOW)
        names = [ln.split('","')[0].strip('"\\')
                 for ln in r.stdout.splitlines() if "StudySyncRM_" in ln]
        for n in names:
            subprocess.run(["schtasks", "/Delete", "/F", "/TN", n],
                           capture_output=True, creationflags=NO_WINDOW)
        _out(f"[OK] 已清理 {len(names)} 个提醒计划任务")
    except Exception as e:  # noqa: BLE001
        _out(f"[WARN] 清理计划任务失败：{e}")
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    _ensure_streams()
    setup_logging("WARNING")
    args = sys.argv[1:]
    if not args:
        if FROZEN:
            return cmd_gui()  # 安装版双击：启动服务并打开界面
        _out(__doc__)
        return 0
    if args[0] in ("-h", "--help"):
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
    if cmd == "gui":
        return cmd_gui()
    if cmd == "autostart":
        return cmd_autostart("--remove" not in args)
    if cmd == "uninstall-autostart":
        return cmd_autostart(False)
    if cmd == "--reminder":  # 安装版：系统计划任务到点回调
        try:
            return cmd_reminder(int(args[1]), args[2])
        except (IndexError, ValueError):
            _out("用法: StudySync.exe --reminder <task_id> <stage>")
            return 2
    if cmd == "--migrate-from":  # 安装版：迁入开发版数据
        try:
            return cmd_migrate_from(args[1], force="--force" in args)
        except IndexError:
            _out("用法: StudySync.exe --migrate-from <开发版 backend/data 目录>")
            return 2
    if cmd == "--cleanup-tasks":  # 卸载钩子（NSIS 调用）
        return cmd_cleanup_tasks()
    _out(f"未知命令: {cmd}\n{__doc__}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
