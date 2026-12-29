"""看清 VAD 出句对象的结构：属性名、类型、长度。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jd import audio, config, speech  # noqa: E402

cfg = config.load()
sp = speech.Speech(cfg)
pcm, sr = sp.say("今天天气怎么样。")
x = audio.resample_16k(pcm, sr)
print(f"音频 {len(x)/16000:.2f}s")

vad = sp.vad()
vad.accept_waveform(x)
vad.flush()
print("出句数:", 0 if vad.empty() else ">=1")
n = 0
while not vad.empty():
    seg = vad.front
    n += 1
    print(f"--- 第 {n} 段 ---")
    print("  type:", type(seg))
    print("  dir:", [a for a in dir(seg) if not a.startswith("__")])
    for attr in ("samples", "start", "start_seconds", "end"):
        try:
            v = getattr(seg, attr)
            info = f"len={len(v)}" if hasattr(v, "__len__") else ""
            print(f"  {attr}: type={type(v).__name__} {info} repr={repr(v)[:80]}")
        except Exception as exc:
            print(f"  {attr}: 读取失败 {type(exc).__name__}: {exc}")
    vad.pop()
    if n >= 2:
        break
