"""系统托盘（V1.2.6）：关窗 = 驻留后台，托盘图标常亮。

行为（用户 2026-11-13 要求）：
- 关闭窗口默认不退出程序——窗口隐藏，API/轮询/提醒继续跑；
  托盘图标（通知区域）双击或菜单「打开」唤回窗口。
- 托盘菜单唯一可靠退出路径：「退出」（卸载器仍可强杀进程）。
- 首次隐藏弹一次气泡提示，告诉用户程序去哪了。

pywebview 的 closing 事件返回 False 可取消关闭（WebView2 后端支持），
配合 window.hide() 就是标准的「最小化到托盘」模式。
"""
from __future__ import annotations

import logging

log = logging.getLogger("app.tray")

# 主窗口引用（cmd_gui 创建时塞进来；开发版/无 GUI 恒为 None）
window_ref: dict = {"w": None, "quitting": False, "hidden_notified": False}


def request_show() -> bool:
    """唤起主窗口（供二次双击 exe / 路由调用）。窗口不存在时 False。"""
    w = window_ref["w"]
    if w is None:
        return False
    try:
        w.restore()  # 最小化状态下 show() 不一定恢复；先回正常态
        w.show()
        window_ref["hidden_notified"] = False  # 下次隐藏还能再提示一次
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("唤起窗口失败：%s", e)
        return False


def start_tray(on_quit) -> object | None:
    """启动托盘图标（独立线程）。on_quit = 菜单「退出」回调（真正退出程序）。

    图标用打包内的 web/out/favicon.ico；找不到就用纯色方块兜底。
    pystray/PIL 都在这里动态 import——dev 环境没装也不影响其他功能。
    """
    try:
        import pystray
        from PIL import Image
    except ImportError:
        log.info("pystray/PIL 不可用，跳过托盘（关窗即退出）")
        return None

    from app.core.config import bundle_dir
    icon_path = bundle_dir() / "web" / "out" / "favicon.ico"
    try:
        image = Image.open(icon_path)
    except (OSError, ValueError):
        image = Image.new("RGB", (64, 64), "#dec68a")

    def open_window(icon, item):  # noqa: ANN001
        request_show()

    def quit_app(icon, item):  # noqa: ANN001
        window_ref["quitting"] = True  # closing 处理器放行真关闭
        icon.visible = False
        icon.stop()
        try:
            on_quit()
        except Exception:  # noqa: BLE001
            log.exception("托盘退出回调失败")

    icon = pystray.Icon(
        "StudySyncAI", image, "StudySync AI · 后台运行中",
        pystray.Menu(
            pystray.MenuItem("打开 StudySync", open_window, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", quit_app),
        ),
    )
    icon.run_detached()
    return icon


def notify_hidden(icon) -> None:
    """首次隐藏窗口时气泡提示一次（用户需要知道程序没退）。"""
    if icon is None or window_ref["hidden_notified"]:
        return
    window_ref["hidden_notified"] = True
    try:
        icon.notify("程序仍在后台运行（同步与提醒不中断）——双击托盘图标回来",
                    "StudySync AI")
    except Exception:  # noqa: BLE001
        pass
