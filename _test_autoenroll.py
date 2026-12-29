"""验收：声纹自动采样 → 一句话启用 → 拒陌生人 → 忘掉清空。

全程走临时目录，不碰真机 ~/.jardesk/voiceprint.json。
"""
import pathlib
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from jd import config, speech, voice  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {extra}" if extra else ""))
    if not cond:
        FAIL.append(name)


tmp = pathlib.Path(tempfile.mkdtemp(prefix="jd-voice-"))
cfg = config.load()
sp = speech.Speech(cfg)
vp = voice.Voice(cfg)
vp.path = tmp / "voiceprint.json"            # 隔离：不写真实声纹
vp.print = None
vp.cands = []

print("模型:", vp.model_path.name, "存在:", vp.model_path.exists())

a1, sr = sp.say("这是第一段用来采集声纹的话")
a2, sr = sp.say("第二段话内容不一样但声音相同")
a3, sr = sp.say("第三段再说一句别的话试试")
b1, sr = sp.say("换一句话说同一个人的声音")

n1 = vp.add_candidate(a1[: int(len(a1) * 0.8)])
n2 = vp.add_candidate(a2[: int(len(a2) * 0.8)])
ok("前两段采样不启用", vp.enabled is False and n2 == 2, f"段数={n2} 启用={vp.enabled}")

n3 = vp.add_candidate(a3[: int(len(a3) * 0.8)])
ok("第三段攒够 3 段", n3 == 3, f"段数={n3}")
ok("候选已落盘", vp.cand_path.exists(), str(vp.cand_path.name))

res = vp.activate()
ok("启用成功", bool(res.get("ok")), f"相似度均值={res.get('avg_sim')} 最低={res.get('min_sim')}")
ok("启用后进入校验态", vp.enabled is True)
ok("声纹文件已写", vp.path.exists())

good, s_good = vp.check(b1)
ok("同音色新句子通过", good, f"相似度={s_good:.3f}")
noise = (np.random.randn(16000 * 2) * 0.05).astype(np.float32)
bad, s_bad = vp.check(noise)
ok("噪声被拒", not bad, f"相似度={s_bad:.3f}")
short, s_short = vp.check(a1[:4000])
ok("过短被拒", not short, f"相似度={s_short:.3f}")

vp2 = voice.Voice(cfg)                        # 重新加载，验证持久化
vp2.path = vp.path
vp2._load()
ok("重启后声纹仍在", vp2.enabled is True)

out = vp.forget()
ok("忘掉后回到不校验", vp.enabled is False and not vp.path.exists() and not out.get("error"))

print("\n结果:", "全部通过" if not FAIL else f"{len(FAIL)} 项失败 -> {FAIL}")
raise SystemExit(0 if not FAIL else 1)
