"""验收「没说话时它在自言自语」的三层闸。

用户报的现象：人没说话，状态条却显示「在说 — 我只听到「嗯」，太短了我猜不准」。
日志证据：一天里「嗯」触发 10 次、每次播报一整句；对应麦克风 peak 只有 0.004~0.024，
而真人说话是 0.067~0.107。所以是低能量噪声被 VAD 判成人声、又被识别成一个语气词。

三层各测一遍：能量闸、语气词闸、单字闸。
"""
import sys
import time
from collections import deque

import numpy as np

from jd.main import Desk, is_filler, too_short, _core

fails = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        fails.append(name)


# ---- 1. 语气词闸 -------------------------------------------------------
print("[1] 语气词整句不回话")
for t in ("嗯", "嗯。", "嗯嗯", "啊", "呃……", "哦哦", "唉", "唔", "啊？"):
    check(f"「{t}」判为语气词", is_filler(t) is True, "")
for t in ("打开微信", "认我", "帮我看看日程", "关掉", "QQ"):
    check(f"「{t}」不算语气词", is_filler(t) is False, "")
check("纯标点也算语气词", is_filler("。。。") is True, "")

# ---- 2. 单字闸 ---------------------------------------------------------
print("\n[2] 一个字的碎片不当指令")
check("「嗯」1 字", len(_core("嗯")) == 1, "")
check("「停」也是 1 字（会被静默丢掉，不猜）", len(_core("停。")) == 1, "")
check("去标点：QQ 还是 2 字", len(_core("Q Q。")) == 2, "")
check("2 字仍走「太短不猜」追问", too_short("任务") is True, "")
check("3 字也追问", too_short("开微信") is True, "")
check("4 字不再追问", too_short("打开微信") is False, "")
check("1 字不再触发追问（已被单字闸挡住）", too_short("停") is False, "")

# ---- 3. 能量闸 ---------------------------------------------------------
print("\n[3] 低能量段不进识别")
d = object.__new__(Desk)
d.hist = deque(maxlen=700)
d.n = 0
d.log = lambda s: None
d.noise_rms = 0.012
seen = []
d._segment = lambda x: seen.append(len(x))

rng = np.random.default_rng(11)


def feed_frames(amp):
    d.hist.clear()
    d.n = 0
    for _ in range(10):                       # 10 帧 = 0.32s，刚好过 MIN_SEG
        d.hist.append((rng.standard_normal(512) * amp).astype(np.float32))
        d.n += 1
    d._emit(0, 10)


seen.clear()
feed_frames(0.002)                            # rms ≈ 0.002，环境底噪
check("极低能量段被丢掉", seen == [], f"送进识别 {len(seen)} 次")
seen.clear()
feed_frames(0.010)                            # rms ≈ 0.010，仍低于 0.012
check("临界低的也被丢掉", seen == [], f"rms≈0.010")
seen.clear()
feed_frames(0.05)                             # rms ≈ 0.05，真人量级
check("正常说话仍然送进识别", len(seen) == 1, f"送进识别 {len(seen)} 次")
seen.clear()
feed_frames(0.0125)                           # 刚过线
check("刚过线的算说话", len(seen) == 1, "")

# ---- 4. 阈值可配置 -----------------------------------------------------
print("\n[4] 阈值能从 config 调（怕哪天说话轻被误挡）")
from jd import config  # noqa: E402

cfg = config.load()
d2 = object.__new__(Desk)
d2.noise_rms = float(cfg.get("noise_rms", 0.012))
check("默认阈值 0.012", abs(d2.noise_rms - 0.012) < 1e-9, f"{d2.noise_rms}")
print("   （真要调：在 ~/.jardesk/config.json 写 \"noise_rms\": 0.008，重启即生效）")

print("\n" + ("全部通过" if not fails else f"没过的 {len(fails)} 项：{fails}"))
raise SystemExit(0 if not fails else 1)
