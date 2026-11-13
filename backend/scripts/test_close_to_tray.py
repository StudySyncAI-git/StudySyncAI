"""V1.2.6 关窗驻后台 E2E 探针：FindWindow → WM_CLOSE → 看窗口/进程状态。

用法：
  python test_close_to_tray.py close   # 发 WM_CLOSE 后报告窗口是否还活着/可见
  python test_close_to_tray.py status  # 只报当前窗口状态
"""
import ctypes
import sys
import time

u32 = ctypes.windll.user32
WM_CLOSE = 0x0010


def find() -> int:
    return u32.FindWindowW(None, "StudySync AI")


def main() -> int:
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    h = find()
    if not h:
        print("WINDOW_NOT_FOUND")
        return 1
    print(f"before: visible={bool(u32.IsWindowVisible(h))}")
    if action == "close":
        u32.SendMessageW(h, WM_CLOSE, 0, 0)
        time.sleep(3)
        h2 = find()
        if not h2:
            print("AFTER_CLOSE=window_gone")
        else:
            print(f"AFTER_CLOSE=window_alive visible={bool(u32.IsWindowVisible(h2))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
