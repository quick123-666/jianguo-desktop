"""生成中文男声样本，挑一个音色当贾建国的嗓子。

Kokoro v1.1 的中文槽位：46-49 女声（晓北/晓妮/晓晓/晓伊），50-53 男声（云健/云希/云夏/云扬）。
"""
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

for sid, name in [(50, "云健"), (51, "云希"), (52, "云夏"), (53, "云扬")]:
    try:
        a = tts.generate(TEXT, sid=sid, speed=1.0)
        pcm = np.asarray(a.samples, dtype=np.float32)
        if pcm.size == 0:
            print(f"sid={sid} {name}: 空音频")
            continue
        p = OUT / f"男声{sid}-{name}.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(a.sample_rate)
            w.writeframes((np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
        print(f"sid={sid} {name}: {pcm.size / a.sample_rate:.1f}s -> {p.name}")
    except Exception as e:
        print(f"sid={sid} {name}: 失败 {e}")
