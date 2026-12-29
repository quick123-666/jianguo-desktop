"""声纹模块自测（不碰真机 voiceprint.json，走临时路径）。

验证：注册 + 校验链路、同音色通过、异音色被拒。
2026-12-29 改：注册至少要 3 段（`voice.Voice.save` 会剔离群），这里跟着补一段素材。
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jd import audio, config, speech, voice  # noqa: E402

cfg = config.load()
vp = voice.Voice(cfg)
vp.path = Path(tempfile.gettempdir()) / "jd_vp_test.json"
vp.path.unlink(missing_ok=True)
vp.print = None
print("初始是否启用:", vp.enabled, "阈值:", vp.threshold)

sp = speech.Speech(cfg)
texts = ["这是我的声音，记一下。", "明天下午三点有个会。",
         "帮我看看今天的日程安排。", "你先别急，我再说一句。"]
vecs = [vp.embed(audio.resample_16k(*sp.say(t))) for t in texts]

res = vp.save(vecs)
print("注册结果:", res)
print("注册后是否启用:", vp.enabled, "临时文件:", vp.path.exists())

ok3, sc3 = vp.check(audio.resample_16k(*sp.say("同音色的第五句话，看它认不认。")))
print(f"同音色新句:  通过={ok3} 分数={sc3:.3f}")

a_other = sp.tts().generate("这是一个完全不同的人的声音。", sid=50, speed=1.0)
okx, scx = vp.check(np.asarray(a_other.samples, np.float32))
print(f"异音色(50):  通过={okx} 分数={scx:.3f}（应远低于上面）")

rng = np.random.default_rng(3)
noise = rng.normal(0, 0.15, 32000).astype(np.float32)
okn, scn = vp.check(noise)
print(f"噪声:        通过={okn} 分数={scn:.3f}")

short = np.zeros(4000, np.float32)
oks, scs = vp.check(short)
print(f"过短音频:    通过={oks} 分数={scs:.3f}")
vp.path.unlink(missing_ok=True)
print("清理临时声纹文件:", not vp.path.exists())
