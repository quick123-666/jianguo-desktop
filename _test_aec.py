"""回声消除的验收：三个场景，看数字，不看感觉。

1. 纯回声：麦克风里只有自己的播报（衰减 + 延迟），过 AEC 后残留能量应明显下降，算 ERLE；
2. 播报 + 用户插话：用户那段语音的能量要保住——AEC 不许把人声一起吃掉；
3. 没回声：只有用户说话，输出能量不该被削（说明它没在乱动手）。

信号用确定性的合成语音（谐波 + 音节包络），不依赖 TTS 模型，跑几次结果一致。
"""
import numpy as np

from jd.aec import HOP, SR, Echo

rng = np.random.default_rng(20261229)


def voice(seconds: float, f0: float = 130.0, seed: int = 0) -> np.ndarray:
    """合成一段像语音的东西：基频 + 谐波 + 4 Hz 的音节包络。"""
    n = int(SR * seconds)
    t = np.arange(n) / SR
    r = np.random.default_rng(seed)
    sig = np.zeros(n, np.float32)
    for k, amp in enumerate([1.0, 0.6, 0.35, 0.2], 1):
        sig += amp * np.sin(2 * np.pi * f0 * k * t + r.uniform(0, 6))
    env = 0.55 + 0.45 * np.sin(2 * np.pi * 4.0 * t)
    sig *= env
    sig += r.normal(0, 0.01, n).astype(np.float32)
    return (0.3 * sig / np.max(np.abs(sig))).astype(np.float32)


def delayed(x: np.ndarray, ms: float, gain: float) -> np.ndarray:
    d = int(SR * ms / 1000)
    y = np.zeros_like(x)
    if d < len(x):
        y[d:] = gain * x[:len(x) - d]
    return y


def energy(x: np.ndarray) -> float:
    return float(np.mean(np.asarray(x, np.float32) ** 2)) + 1e-12


def erle(a: np.ndarray, b: np.ndarray) -> float:
    return round(10 * np.log10(energy(a) / energy(b)), 2)


fails = []


def ok(name: str, cond: bool, detail: str = "") -> None:
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  ({detail})" if detail else ""))
    if not cond:
        fails.append(name)


near = voice(4.0, f0=210, seed=1)          # 用户的声音（近端）
ref = voice(4.0, f0=130, seed=2)           # 贾建国播报（参考 / 远端）

# ---------------------------------------------------------------- 1 纯回声
print("-> 1 纯回声（只播报，没人说话）")
far_echo = delayed(ref, 60, 0.5) + rng.normal(0, 0.002, len(ref)).astype(np.float32)
mic = far_echo.copy()
out = Echo().run_pair(ref, mic)
gain_db = erle(mic, out)
ok("残留能量显著下降（ERLE ≥ 6 dB）", gain_db >= 6.0, f"ERLE={gain_db} dB")
ok("输出不是全零（没把麦关死）", float(np.max(np.abs(out))) > 1e-3, f"peak={float(np.max(np.abs(out))):.4f}")

# ---------------------------------------------------------------- 2 播报 + 插话
print("-> 2 播报期间用户插话")
print_gap = len(ref) // 2
mix = far_echo.copy()
mix[print_gap:print_gap + len(near) // 2] += near[:len(near) // 2]   # 后半段用户开口
out2 = Echo().run_pair(ref, mix)
seg = slice(print_gap, print_gap + len(near) // 2)
keep = round(energy(mix[seg]) and energy(out2[seg]) / (energy(mix[seg]) + 1e-12), 2)
ok("用户那段能量保住一半以上", keep >= 0.5, f"保留 {keep:.0%}（这段里回声也在，AEC 只该削回声）")

# ---------------------------------------------------------------- 3 没回声时别乱动
print("-> 3 只有用户说话")
out3 = Echo().run_pair(np.zeros_like(near), near)
keep3 = energy(out3) / (energy(near) + 1e-12)
ok("人声能量保留 ≥ 90%", keep3 >= 0.90, f"保留 {keep3:.0%}")
ok("长度没被啃掉一截", len(out3) >= len(near) - 2 * HOP, f"{len(near)} → {len(out3)}")

# ---------------------------------------------------------------- 4 实时链路
print("-> 4 实时链路（线程喂参考 + capture）")
import time

clip = ref[: SR // 2]                    # 0.5 秒，够看节奏对不对
e = Echo()
e.start_playback(clip)
got = e.capture(far_echo[: SR // 2])
time.sleep(len(clip) / SR + 0.2)         # 参考流按实时节奏喂，等它喂完
e.stop_playback()
st = e.stats()
ok("参考帧按实时喂完", st["ref_frames"] >= 45, f"ref_frames={st['ref_frames']}（应 ≈{len(clip)//HOP}）")
ok("capture 输出长度合理", len(got) >= len(clip) - 2 * HOP, f"{len(got)}")
ok("线程已停下", not st["playing"], str(st))

print(f"\n结果: {'全部通过' if not fails else f'{len(fails)} 项失败 -> {fails}'}")
raise SystemExit(0 if not fails else 1)
