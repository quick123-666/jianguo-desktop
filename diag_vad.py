"""VAD 诊断：按 main.py 的喂法（160 块累积成 512 整窗）喂合成音频，逐步打印内部状态。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jd import audio, config, speech  # noqa: E402

cfg = config.load()
sp = speech.Speech(cfg)
vad = sp.vad()

pcm1, sr1 = sp.say("嗨，贾维斯。")
pcm2, sr2 = sp.say("打开计算器。")
gap = np.zeros(int(16000 * 0.9), np.float32)
x = np.concatenate([audio.resample_16k(pcm1, sr1), gap, audio.resample_16k(pcm2, sr2), gap])
print(f"总长 {len(x)/16000:.2f}s, 峰值 {np.abs(x).max():.3f}")

buf = np.zeros(0, np.float32)
speech_frames = 0
segs = []
for i in range(0, len(x), 160):
    buf = np.concatenate([buf, x[i:i + 160]])
    while len(buf) >= 512:
        chunk, buf = buf[:512], buf[512:]
        vad.accept_waveform(chunk)
        if vad.is_speech_detected():
            speech_frames += 1
        while not vad.empty():
            seg = vad.front
            vad.pop()
            segs.append(len(seg.samples) / 16000)
print(f"语音窗 {speech_frames} 个, 出句 {len(segs)}: {[round(s,2) for s in segs]}")

vad.accept_waveform(buf)
vad.flush()
while not vad.empty():
    seg = vad.front
    vad.pop()
    segs.append(len(seg.samples) / 16000)
print(f"flush 后出句总数 {len(segs)}: {[round(s,2) for s in segs]}")

for n, s in enumerate(segs):
    pass

# 直接对原始音频做一次对照：整段一次性喂
vad2 = speech.Speech(cfg).vad()
vad2.accept_waveform(x)
vad2.flush()
out = []
while not vad2.empty():
    seg = vad2.front
    vad2.pop()
    out.append(len(seg.samples) / 16000)
print(f"整段一次性喂 -> {len(out)} 句: {[round(s,2) for s in out]}")
