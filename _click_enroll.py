"""实测：点面板上的「录我的声音（15 秒）」，验录制真的开起来、到点真的收尾。

判据用日志（主循环 _voice_action 第一行就写 [voice] 面板点了 …），不靠猜像素。
鼠标只占用不到 1 秒，点完立刻还原。
"""
from __future__ import annotations

import ctypes
import pathlib
import subprocess
import sys
import time
from ctypes import wintypes

u32 = ctypes.windll.user32
PANEL = "声纹 / 用户认证"
LOG = pathlib.Path.home() / "AppData" / "Local" / "JarvisDesk" / "logs" / f"desk-{time.strftime('%Y%m%d')}.log"
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


def find(title: str) -> int:
    found: list[int] = []

    def cb(h, _l):
        if not u32.IsWindowVisible(h):
            return True
        n = u32.GetWindowTextLengthW(h)
        if n and n <= len(title) + 20:
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(h, buf, n + 1)
            if buf.value == title:
                found.append(int(h))
        return True

    u32.EnumWindows(WNDENUMPROC(cb), 0)
    return found[0] if found else 0


def rect(hwnd: int):
    r = wintypes.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def tail(n: int = 6) -> str:
    try:
        lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return ""
    return "\n".join(lines[-n:])


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


h = find(PANEL)
if not h:
    print("面板不在，先点状态条上的「认人」")
    raise SystemExit(1)
left, top, right, bottom = rect(h)
print(f"面板 {left},{top} - {right},{bottom}  尺寸 {right-left}x{bottom-top}")

old = POINT()
u32.GetCursorPos(ctypes.byref(old))

# 「录我的声音（15 秒）」在图内约 (115, 209)；整窗含标题栏，截图与窗口 1:1
u32.SetCursorPos(left + 115, top + 209)
time.sleep(0.15)
u32.mouse_event(0x0002, 0, 0, 0, 0)
u32.mouse_event(0x0004, 0, 0, 0, 0)
time.sleep(0.6)
u32.SetCursorPos(old.x, old.y)

time.sleep(1.0)
log = tail(8)
print("---- 日志尾 ----")
print(log)
if "面板点了 enroll" not in log:
    print("没有触发 enroll，坐标可能偏了")
    raise SystemExit(1)

time.sleep(4.0)
subprocess.run([sys.executable, "grab_win.py", PANEL, "screenshot-声纹录制中.png"], check=False)

print("等录制结束（15 秒）…")
time.sleep(12)
print("---- 收尾日志 ----")
print(tail(10))
raise SystemExit(0)
