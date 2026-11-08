# -*- coding: utf-8 -*-
"""PyInstaller 入口：等价于 python -m app.cli。

安装版无参启动 = serve + 打开浏览器（见 app/cli.py cmd_gui）。
"""
import sys

from app.cli import main

if __name__ == "__main__":
    sys.exit(main())
