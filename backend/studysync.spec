# -*- mode: python ; coding: utf-8 -*-
"""StudySync AI 打包配置（onedir，产出 dist/StudySync/StudySync.exe + _internal/）。

体积控制：excludes 砍掉 alembic（安装版靠 lifespan create_all 建表）、
watchfiles/websockets（uvicorn[standard] 的可选件，纯 HTTP 单进程用不上）。
winrt 系（windows-toasts 依赖）必须 collect_all——纯 Python 分析抓不到它的子包结构。
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

# 提示音若缺（新 clone 无 data/reminder.mp3）则跳过，首跑退回系统提示音
_datas = [("../web/out", "web/out")]
if Path("data/reminder.mp3").exists():
    _datas.append(("data/reminder.mp3", "assets"))

wr_datas, wr_binaries, wr_hidden = collect_all("winrt")
wt_datas, wt_binaries, wt_hidden = collect_all("windows_toasts")
pv_datas, pv_binaries, pv_hidden = collect_all("webview")       # 独立窗口（WebView2）
pn_datas, pn_binaries, pn_hidden = collect_all("pythonnet")     # pywebview 的 .NET 桥

a = Analysis(
    ["pyi_entry.py"],
    pathex=["."],
    binaries=wr_binaries + wt_binaries + pv_binaries + pn_binaries,
    datas=_datas + wr_datas + wt_datas + pv_datas + pn_datas,
    hiddenimports=[
        "app.main",              # uvicorn.run("app.main:app") 是字符串导入，分析器看不见
        "app.knowledge.models",  # create_all 靠 import 副作用注册表
        "win32timezone",         # pywin32 lazy import：win32cred.CredRead 运行时才加载
        "psutil",                # V1.5.1 地址发现：枚举全部网卡（双网卡场景必需）
    ] + wr_hidden + wt_hidden + pv_hidden + pn_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "alembic", "watchfiles", "websockets", "h11.wsproto",
        "pytest", "_pytest", "mypy", "ruff",
        "tkinter", "unittest", "pydoc_data", "setuptools", "pip",
        "numpy",         # pymupdf 里是可选依赖（图像处理才用）；纯文本提取不需要
        # PIL 不再排除：V1.2.6 系统托盘（pystray）要它读图标
    ],
    noarchive=False,
)

# 砍 jieba 死重：只用 jieba.lcut（经典分词+HMM），不需要 LAC 模型 / TF-IDF 词典 / 词性标注
# TOC 条目是 (dest, src, typecode)：dest 才是包内相对路径；用 src（磁盘绝对路径）
# 去 startswith("jieba/...") 永远匹配不上，裁剪会静默失效、包体白胖 ~14MB。
_JIEBA_SKIP = ("jieba/lac_small", "jieba/analyse", "jieba/posseg")
a.datas = [d for d in a.datas
           if not any(d[0].replace("\\", "/").startswith(s) for s in _JIEBA_SKIP)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="StudySync",
    icon="../packaging/icons/icon.ico",
    console=False,          # windowed：无黑框；日志走 data/app.log
    uac_admin=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,              # UPX 常触发杀软误报，不用
    name="StudySync",
)
