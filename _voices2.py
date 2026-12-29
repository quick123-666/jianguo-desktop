"""给真正的男声槽位生成整句样本，并用 SenseVoice 回读校验中文念得对不对。"""
import pathlib
import wave

import numpy as np

from jd.config import load
from jd.speech import Speech

TEXT = "先生，地球那块我已经撤了，现在屏幕底下就这一条状态栏，我在听你说话。"
OUT = pathlib.Path(__file__).resolve().parent / "voices"
OUT.mkdir(exist_ok=True)

sp = Speech(load())
tts = sp.tts()
rec = sp.asr()

for sid in (58, 62, 63, 65):
    a = tts.generate(TEXT, sid=sid, speed=1.0)
    pcm = np.asarray(a.samples, dtype=np.float32)
    p = OUT / f"男声{sid}.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(a.sample_rate)
        w.writeframes((np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
    st = rec.create_stream()
    st.accept_waveform(a.sample_rate, pcm)
    rec.decode_stream(st)
    got = st.result.text.strip()
    same = sum(1 for ch in "先生地球那块我已经撤了现在屏幕底下就这一条状态栏我在听你说话" if ch in got)
    print(f"sid={sid}: {pcm.size / a.sample_rate:.1f}s -> {p.name}\n   回读「{got}」\n   命中字 {same}/33")
