"""音色验收：当前配置的 sid 到底出男声还是女声，用基频说话，不靠耳朵。

判定口径：中文男声基频大致 85–160 Hz，女声 180–260 Hz。
所以「<160 Hz 算男声、>170 Hz 算女声」这条线就够用，测的是同一个模型、同一句话。
"""
import numpy as np

from jd.config import load
from jd.speech import Speech


def f0(pcm, sr):
    win = int(sr * 0.04)
    vals = []
    for i in range(0, len(pcm) - win, win):
        f = pcm[i:i + win]
        if np.sqrt(np.mean(f ** 2)) < 0.02:
            continue
        f = f - f.mean()
        ac = np.correlate(f, f, mode="full")[win - 1:]
        lo, hi = int(sr / 400), int(sr / 60)
        seg = ac[lo:hi]
        if seg.size == 0:
            continue
        lag = int(np.argmax(seg)) + lo
        if ac[lag] > 0.3 * ac[0]:
            vals.append(sr / lag)
    return float(np.median(vals)) if vals else 0.0


cfg = load()
sp = Speech(cfg)
SID = sp.sid
TEXT = "你好，我是贾建国，我在听。"

print(f"配置里的 tts_sid = {SID}（config.json 里 {'写了' if 'tts_sid' in cfg else '没写，走默认值'}）")
print(f"Speech 实例实际用的 sid = {sp.sid}\n")

rows = []
for sid in (SID, 50, 58, 62, 63, 65, 68):
    pcm, sr = sp.say_with(TEXT, sid) if hasattr(sp, "say_with") else (None, None)
    if pcm is None:
        a = sp.tts().generate(TEXT, sid=sid, speed=sp.speed)
        pcm, sr = np.asarray(a.samples, np.float32), a.sample_rate
    hz = f0(pcm, sr)
    kind = "男声" if 0 < hz < 170 else ("女声" if hz >= 170 else "测不出")
    rows.append((sid, round(hz, 1), kind, round(len(pcm) / sr, 2), sid == SID))

print(f"{'sid':>4} {'基频Hz':>8} {'判定':>6} {'时长s':>7}  当前配置")
for sid, hz, kind, dur, cur in rows:
    print(f"{sid:>4} {hz:>8} {kind:>6} {dur:>7}  {'← 正在用' if cur else ''}")

cur_row = [r for r in rows if r[4]][0]
ok = 0 < cur_row[1] < 170
print(f"\n当前配置 sid={SID} 基频 {cur_row[1]} Hz → {cur_row[2]}")
print("结论:", "男声，配置没错" if ok else "不是男声，需要改 tts_sid")
raise SystemExit(0 if ok else 1)
