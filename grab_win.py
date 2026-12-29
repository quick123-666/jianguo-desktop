"""按窗口标题截图，用于核对窗口真实渲染结果。

    python grab_win.py "地球此刻 · Jarvis Desk" out.png
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

from PIL import ImageGrab

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

title = sys.argv[1]
out = sys.argv[2]
u32 = ctypes.windll.user32
hwnd = u32.FindWindowW(None, title)
if not hwnd:
    print("no window:", title)
    raise SystemExit(1)
u32.ShowWindow(hwnd, 9)
u32.SetForegroundWindow(hwnd)
time.sleep(0.6)
rect = wintypes.RECT()
u32.GetWindowRect(hwnd, ctypes.byref(rect))
box = (rect.left, rect.top, rect.right, rect.bottom)
im = ImageGrab.grab(bbox=box)
im.save(out)
print("saved", out, im.size, "hwnd", hwnd)
