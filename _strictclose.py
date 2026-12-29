import ctypes, time
u32 = ctypes.windll.user32
P = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
def snap():
    got = []
    def cb(h, _l):
        n = u32.GetWindowTextLengthW(h)
        if n and u32.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(n + 1); u32.GetWindowTextW(h, b, n + 1)
            if b.value.startswith("贾建国") or b.value.startswith("地球此刻"):
                got.append((int(h), b.value))
        return True
    u32.EnumWindows(P(cb), 0)
    return got
bar = [h for h, n in snap() if n == "贾建国"]
print("只给状态条发 ❌ :", bar)
for h in bar:
    u32.PostMessageW(h, 0x0010, 0, 0)
time.sleep(6)
rest = [n for _, n in snap()]
print("6 秒后残留:", rest if rest else "无 —— 地球窗口被一并关闭")
