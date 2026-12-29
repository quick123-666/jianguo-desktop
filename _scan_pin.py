"""扫描图钉在状态条上的真实可点击位置（一次性诊断）。"""
import ctypes
import pathlib
import time

u32 = ctypes.windll.user32
P = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
PIN = pathlib.Path.home() / ".jardesk" / "pinned"


class RECT(ctypes.Structure):
    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                ("r", ctypes.c_long), ("b", ctypes.c_long)]


h = 0


def cb(w, _l):
    global h
    n = u32.GetWindowTextLengthW(w)
    if n and u32.IsWindowVisible(w):
        b = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(w, b, n + 1)
        if b.value == "贾建国":
            h = int(w)
    return True


u32.EnumWindows(P(cb), 0)
if not h:
    print("状态条没起")
    raise SystemExit(3)

r = RECT()
u32.GetWindowRect(h, ctypes.byref(r))
print(f"rect={r.l},{r.t},{r.r},{r.b}  hwnd={h}")

u32.SetForegroundWindow(h)
time.sleep(0.4)

try:
    PIN.unlink()
except Exception:
    pass

for y in (r.t + 50, r.t + 66, r.t + 40):
    for dx in range(10, 150, 5):
        if PIN.exists():
            PIN.unlink()
            time.sleep(0.2)
        u32.SetCursorPos(r.r - dx, y)
        time.sleep(0.12)
        u32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.06)
        u32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.35)
        if PIN.exists():
            print(f"命中：距右内边 {dx}px，y={y}（相对窗口 y={y - r.t}），落盘值={PIN.read_text().strip()}")
            raise SystemExit(0)
print("整条扫完都没命中")
raise SystemExit(1)
