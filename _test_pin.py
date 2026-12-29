"""验收：状态条上的图钉。

点亮 -> 窗口获得 WS_EX_TOPMOST；熄灭 -> 失去；选择落盘到 ~/.jardesk/pinned。
用真实鼠标点击图钉，不靠内部调用。
"""
import ctypes
import pathlib
import sys
import time

u32 = ctypes.windll.user32
P = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
GWL_EXSTYLE, WS_EX_TOPMOST = -20, 0x8
PIN = pathlib.Path.home() / ".jardesk" / "pinned"
FAIL = []


def ok(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {extra}" if extra else ""))
    if not cond:
        FAIL.append(name)


class RECT(ctypes.Structure):
    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                ("r", ctypes.c_long), ("b", ctypes.c_long)]


def find_bar():
    hit = []

    def cb(h, _l):
        n = u32.GetWindowTextLengthW(h)
        if n and u32.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(h, b, n + 1)
            if b.value == "贾建国":
                hit.append(int(h))
        return True

    u32.EnumWindows(P(cb), 0)
    return hit[0] if hit else None


def topmost(h):
    ex = u32.GetWindowLongW(h, GWL_EXSTYLE)
    return bool(ex & WS_EX_TOPMOST)


def rect(h):
    r = RECT()
    u32.GetWindowRect(h, ctypes.byref(r))
    return r


def click(x, y):
    # 窗口没在前台时，第一次点击会被系统当成「激活窗口」吃掉，控件收不到，所以先激活
    u32.SetForegroundWindow(h)
    time.sleep(0.3)
    u32.SetCursorPos(x, y)
    time.sleep(0.25)
    u32.mouse_event(0x0002, 0, 0, 0, 0)     # 左键按下
    time.sleep(0.1)
    u32.mouse_event(0x0004, 0, 0, 0, 0)     # 抬起
    time.sleep(0.3)


h = find_bar()
if not h:
    print("状态条没在跑，先启动它再验")
    raise SystemExit(3)

r = rect(h)
# 实测：图钉中心在距右内边 45px、窗口垂直中心（含标题栏）
cy = (r.t + r.b) // 2
cand = [r.r - 45]
print(f"窗口 rect=({r.l},{r.t},{r.r},{r.b})  图钉点击点 x={cand[0]} y={cy}")

was = topmost(h)
print("启动时置顶状态:", was, "| pinned 文件:", PIN.read_text().strip() if PIN.exists() else "不存在")

def click_and_watch(want_pin: bool, why: str):
    """在候选位置依次点，直到 pinned 文件变成期望值（Tk Label 很窄，命中点不一定准）。"""
    for x in cand:
        click(x, cy)
        time.sleep(0.7)
        cur = PIN.read_text().strip() if PIN.exists() else ""
        if (want_pin and cur == "1") or (not want_pin and cur == "0"):
            print(f"   在 x={x} 点中")
            return True
    print(f"   四个候选位置都没点中（{why}）")
    return False


print("-> 点亮图钉")
hit1 = click_and_watch(True, "点亮")
on = topmost(h)
ok("点亮后成了置顶窗口", on, f"topmost={on}")
ok("点中了图钉", hit1)
ok("选择落盘为 1", PIN.exists() and PIN.read_text().strip() == "1",
   PIN.read_text().strip() if PIN.exists() else "无文件")

print("-> 熄灭图钉")
hit2 = click_and_watch(False, "熄灭")
off = topmost(h)
ok("熄灭后不再是置顶", not off, f"topmost={off}")
ok("选择落盘为 0", PIN.exists() and PIN.read_text().strip() == "0",
   PIN.read_text().strip() if PIN.exists() else "无文件")

print("\n结果:", "全部通过" if not FAIL else f"{len(FAIL)} 项失败 -> {FAIL}")
raise SystemExit(0 if not FAIL else 1)
