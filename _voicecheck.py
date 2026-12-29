"""验收四个男声样本：算基频（判男女）+ 用 SenseVoice 回读（判中文念得对不对）。"""
import pathlib
import wave

import numpy as np

from jd.config import load
from jd.speech import Speech

OUT = pathlib.Path(__file__).resolve().parent / "voices"
sp = Speech(load())
rec = sp.asr()


def read(path):
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        n = w.getnframes()
        raw = w.readframes(n)
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0, sr


def f0(pcm, sr):
    """自相关估基频：取有声帧的中位数，避免静音段拉低。"""
    win = int(sr * 0.04)
    vals = []
    for i in range(0, len(pcm) - win, win):
        f = pcm[i:i + win]
        if np.sqrt(np.mean(f ** 2)) < 0.02:
            continue
        f = f - f.mean()
        ac = np.correlate(f, f, mode="full")[win - 1:]
        lo, hi = int(sr / 400), int(sr / 60)          # 60–400Hz 范围
        seg = ac[lo:hi]
        if seg.size == 0:
            continue
        lag = int(np.argmax(seg)) + lo
        if ac[lag] > 0.3 * ac[0]:
            vals.append(sr / lag)
    return float(np.median(vals)) if vals else 0.0


for p in sorted(OUT.glob("男声*.wav")):
    pcm, sr = read(p)
    hz = f0(pcm, sr)
    st = rec.create_stream()
    st.accept_waveform(sr, pcm)
    rec.decode_stream(st)
    print(f"{p.stem}: 时长 {len(pcm) / sr:.1f}s  基频 {hz:.0f}Hz  "
          f"{'男声' if hz and hz < 180 else '偏高/女声'}  回读「{st.result.text.strip()}」")
