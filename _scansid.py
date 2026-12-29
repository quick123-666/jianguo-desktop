"""扫遍 Kokoro 的所有说话人槽位，按基频找出真正的男声。"""
import numpy as np

from jd.config import load
from jd.speech import Speech

sp = Speech(load())
tts = sp.tts()
SR = None


def f0(pcm, sr):
    win = int(sr * 0.05)
    vals = []
    for i in range(0, len(pcm) - win, win):
        f = pcm[i:i + win]
        if np.sqrt(np.mean(f ** 2)) < 0.02:
            continue
        f = f - f.mean()
        ac = np.correlate(f, f, mode="full")[win - 1:]
        lo, hi = int(sr / 400), int(sr / 55)
        seg = ac[lo:hi]
        if seg.size == 0:
            continue
        lag = int(np.argmax(seg)) + lo
        if ac[lag] > 0.25 * ac[0]:                 # 只认够干净的自相关峰
            vals.append(sr / lag)
    return float(np.median(vals)) if vals else 0.0


TEXT = "你好，我是贾建国。"
rows = []
for sid in range(0, 70):
    try:
        a = tts.generate(TEXT, sid=sid, speed=1.0)
        pcm = np.asarray(a.samples, dtype=np.float32)
    except Exception as e:
        rows.append((sid, None, str(e)[:40]))
        continue
    if pcm.size == 0:
        rows.append((sid, None, "空"))
        continue
    hz = f0(pcm, a.sample_rate)
    rows.append((sid, hz, f"{pcm.size / a.sample_rate:.1f}s"))

for sid, hz, note in rows:
    if hz is None:
        print(f"sid={sid:2d}  不可用（{note}）")
    else:
        tag = "男声" if 80 <= hz <= 175 else ("女声" if hz > 175 else "低/异常")
        print(f"sid={sid:2d}  基频 {hz:5.0f}Hz  {tag}  {note}")

male = [s for s, hz, _ in rows if hz and 80 <= hz <= 175]
print("\n可用男声槽位:", male)
