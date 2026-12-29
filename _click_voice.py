"""实测：用真实鼠标点状态条上的「认人」，看声纹面板能不能弹出来。

扫距右内边的偏移找可点位置，命中后截一张面板图，最后把鼠标还原。
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from ctypes import wintypes

u32 = ctypes.windll.user32
BAR = "贾建国"
PANEL = "声纹 / 用户认证"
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


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


bar = find(BAR)
if not bar:
    print("状态条不在，先启动 jd.main")
    raise SystemExit(1)
left, top, right, bottom = rect(bar)
y = top + (bottom - top) // 2
print(f"状态条 {left},{top} - {right},{bottom}  纵向取 {y}")

old = POINT()
u32.GetCursorPos(ctypes.byref(old))


def click(x: int, y: int) -> None:
    u32.SetCursorPos(x, y)
    time.sleep(0.15)
    u32.mouse_event(0x0002, 0, 0, 0, 0)
    u32.mouse_event(0x0004, 0, 0, 0, 0)


hit = None
for dx in range(58, 300, 12):
    if find(PANEL):
        hit = dx - 12
        break
    click(right - dx, y)
    time.sleep(1.1)

if find(PANEL):
    print(f"命中「认人」：距右内边约 {hit or '已定位'}px")
    time.sleep(0.6)
    out = sys.argv[1] if len(sys.argv) > 1 else "screenshot-声纹面板.png"
    subprocess.run([sys.executable, "grab_win.py", PANEL, out], check=False)
else:
    print("没点到「认人」，面板未出现")

u32.SetCursorPos(old.x, old.y)
raise SystemExit(0 if find(PANEL) else 1)
