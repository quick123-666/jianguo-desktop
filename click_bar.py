"""验证状态条上的两个按钮：真实鼠标点击「地球」看窗口是否弹出，点「暂停」看标志文件是否出现。

点击前记录鼠标位置，结束后还原。
"""
from __future__ import annotations

import ctypes
import os
import pathlib
import time
from ctypes import wintypes

u32 = ctypes.windll.user32
EARTH = "地球此刻 · 贾建国"
BAR = "贾建国"
PAUSED = pathlib.Path.home() / ".jardesk" / "paused"
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


def find(title: str):
    """按标题找顶层窗口（无边框窗口 FindWindowW 不可靠，这里遍历）。"""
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


def kill(title: str) -> None:
    h = find(title)
    if not h:
        return
    pid = ctypes.c_ulong(0)
    u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    try:
        os.kill(pid.value, 9)
        print("已关闭旧地球窗口", pid.value)
    except Exception as exc:  # noqa: BLE001
        print("关闭失败", exc)


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


kill(EARTH)
time.sleep(1.0)

bar = find(BAR)
if not bar:
    print("状态条不在，先启动 jd.main")
    raise SystemExit(1)
left, top, right, bottom = rect(bar)
y = top + (bottom - top) // 2
print(f"状态条 {left},{top} - {right},{bottom}")

old = POINT()
u32.GetCursorPos(ctypes.byref(old))


def click(x: int, y: int) -> None:
    u32.SetCursorPos(x, y)
    time.sleep(0.15)
    u32.mouse_event(0x0002, 0, 0, 0, 0)
    u32.mouse_event(0x0004, 0, 0, 0, 0)


earth_dx = None
for dx in (24, 46, 70, 96, 122):
    click(right - dx, y)
    time.sleep(2.2)
    if find(EARTH):
        earth_dx = dx
        print(f"命中「地球」：距右内边 {dx}px")
        break

paused_dx = None
for dx in (earth_dx + 44 if earth_dx else 70, 70, 96, 122, 150):
    if PAUSED.exists():
        PAUSED.unlink()
        time.sleep(0.5)
    click(right - dx, y)
    time.sleep(1.2)
    if PAUSED.exists():
        paused_dx = dx
        print(f"命中「暂停」：距右内边 {dx}px，标志文件已生成")
        break

u32.SetCursorPos(old.x, old.y)
print("地球窗口:", "已弹出" if earth_dx else "未弹出")
print("暂停:", "已生效" if paused_dx else "未生效")
