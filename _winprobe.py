import ctypes, time, sys
u32 = ctypes.windll.user32
P = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
def alive():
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
def close_all():
    for h, _ in alive():
        u32.PostMessageW(h, 0x0010, 0, 0)
if sys.argv[1] == "list":
    print("现存:", [n for _, n in alive()])
elif sys.argv[1] == "kill":
    close_all(); time.sleep(3); print("清理后:", [n for _, n in alive()] or "无")
