"""声纹彻底验收：注册、剔离群、拒识、跨重启、清空、采样条件，全用真模型跑。

判定不靠耳朵也不靠自觉：用 TTS 把「本人（62 男声）」和「外人（50 女声）」合成出来，
拿真声纹模型算相似度，看系统到底认不认。
"""
import json
import pathlib
import tempfile
import time

import numpy as np

from jd import audio, config, speech, voice

fails = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        fails.append(name)


cfg = config.load()
sp = speech.Speech(cfg)
tts = sp.tts()

ME = ["我叫建国，这个声音就是我的。",
      "每天早上我都要先喝一杯热水才开工。",
      "帮我把桌面上那个窗口关掉试试。",
      "今天下午还要去看一下那个项目的进度。",
      "你要是听不清就直接问我，别自己猜。"]
OTHER = ["我是一个完全不一样的人，声音也不一样。",
         "这句子是拿来测试会不会被挡住的。",
         "如果系统认了我，那说明声纹没起作用。"]


def pcm(text, sid=62):
    """TTS 原始输出是 24k，声纹模型只吃 16k——这里统一转好再往下传。"""
    a = tts.generate(text, sid=sid, speed=1.0)
    return audio.resample_16k(np.asarray(a.samples, np.float32), a.sample_rate)


def noise(seconds=2.0):
    return (np.random.default_rng(7).standard_normal(int(16000 * seconds)) * 0.05).astype(np.float32)


me = [pcm(t) for t in ME]
other = [pcm(t, sid=50) for t in OTHER]
print(f"素材：本人 {len(me)} 段（62 男声）、外人 {len(other)} 段（50 女声）、噪声 2s\n")

tmp = pathlib.Path(tempfile.mkdtemp(prefix="vptest-"))
vp = voice.Voice(cfg)
vp.path = tmp / "voiceprint.json"
vp.print = None
vp.cands = []

# ---- 1. 正常注册 -------------------------------------------------------
print("[1] 正常注册（4 段同一个人的声音）")
res = vp.save([vp.embed(s) for s in me[:4]])
check("注册成功", res.get("ok") is True, json.dumps(res, ensure_ascii=False))
check("没误剔自己", res.get("dropped") == 0, f"dropped={res.get('dropped')}")
check("段数是 4", res.get("segments") == 4, f"segments={res.get('segments')}")
check("落盘文件存在", vp.path.exists(), str(vp.path))
d = json.loads(vp.path.read_text(encoding="utf-8"))
check("文件里有向量 192 维", len(d.get("embedding") or []) == 192, f"{len(d.get('embedding') or [])} 维")
check("阈值落在 0.45~0.72", 0.45 <= d["threshold"] <= 0.72, f"threshold={d['threshold']}（min_sim={d['min_sim']}）")

# ---- 2. 认出本人、挡住外人 ---------------------------------------------
print("\n[2] 认人：本人的新句子要过，外人和噪声要挡")
sims_me = [vp.check(s)[1] for s in me]
sims_other = [vp.check(s)[1] for s in other]
sim_noise = vp.check(noise())[1]
check("本人 5 句全部通过", all(vp.check(s)[0] for s in me),
      f"最低 {min(sims_me):.3f} / 平均 {sum(sims_me) / len(sims_me):.3f}")
check("外人 3 句全部被挡", not any(vp.check(s)[0] for s in other),
      f"最高 {max(sims_other):.3f}")
check("噪声被挡", not vp.check(noise())[0], f"{sim_noise:.3f}")
check("本人分数确实高于外人", min(sims_me) > max(sims_other),
      f"{min(sims_me):.3f} vs {max(sims_other):.3f}")

# ---- 3. 攒样本里混了别人：要剔掉 ---------------------------------------
print("\n[3] 混进外人的声音：必须剔掉，且剔完还能认出本人")
res2 = vp.save([vp.embed(s) for s in (me[:3] + other[:1])])
check("注册仍然成功", res2.get("ok") is True, "")
check("剔掉了 1 段外人", res2.get("dropped") == 1, f"dropped={res2.get('dropped')}（采 4 段留 {res2.get('segments')}）")
check("剔完后外人仍然被挡", not vp.check(other[0])[0], f"{vp.check(other[0])[1]:.3f}")
check("剔完本人仍然通过", vp.check(me[4])[0], f"{vp.check(me[4])[1]:.3f}")

# ---- 4. 样本不够就拒绝注册 ---------------------------------------------
print("\n[4] 只有 2 段：宁可注册失败，也不出一个会挡人的声纹")
vl = voice.Voice(cfg)
vl.path = tmp / "almost.json"
vl.print = None
res3 = vl.save([vl.embed(s) for s in me[:2]])
check("注册被拒", res3.get("ok") is False, res3.get("error", ""))
check("没留下半成品文件", not vl.path.exists(), "")
check("拒绝后仍然谁都放行", vl.check(me[0])[0], "没注册 = 不校验")

# ---- 5. 跨重启：重新加载后阈值和判定都对得上 ---------------------------
print("\n[5] 重启后重新加载")
vr = voice.Voice(cfg)
vr.path = vp.path
vr.print = None
vr._load()
saved_thr = json.loads(vp.path.read_text(encoding="utf-8"))["threshold"]
check("重启后处于启用状态", vr.enabled is True, "")
check("阈值来自文件而非配置", abs(vr.threshold - saved_thr) < 1e-6, f"{vr.threshold} vs 文件 {saved_thr}")
check("重启后仍认得本人", vr.check(me[0])[0], f"{vr.check(me[0])[1]:.3f}")
check("重启后仍挡外人", not vr.check(other[0])[0], f"{vr.check(other[0])[1]:.3f}")

# ---- 6. 自动采样候选：攒、存、重启还在 ---------------------------------
print("\n[6] 自动采样候选")
vc = voice.Voice(cfg)
vc.path = tmp / "cand.json"
vc.print = None
vc.cands = []
for s in me[:3]:
    n = vc.add_candidate(s)
check("攒够 3 段", n == 3, f"n={n}")
n_after = vc.add_candidate(other[0])
check("不像主簇的外人不会被采", n_after == n, f"3 → {n_after}（塞了一段 50 女声进主簇）")
check("候选文件落盘", vc.cand_path.exists(), str(vc.cand_path))
vc2 = voice.Voice(cfg)
vc2.path = vc.path
vc2.print = None
vc2._load_cands()
check("重启后候选还在", len(vc2.cands) == 3, f"{len(vc2.cands)} 段")
res4 = vc.activate()
check("说「认我」后用候选启用成功", res4.get("ok") is True, json.dumps(res4, ensure_ascii=False))
check("启用后认得本人", vc.check(me[4])[0], f"{vc.check(me[4])[1]:.3f}")
check("启用后挡外人", not vc.check(other[0])[0], f"{vc.check(other[0])[1]:.3f}")

# ---- 7. 采样条件：播报中 / 播报尾巴 / 自检 / 已注册，都不许攒 ---------
print("\n[7] 采样条件（不许把自己的播报当成主人）")
from jd.main import Desk  # noqa: E402  只取方法，不实例化（实例化要加载整套模型）

probe = object.__new__(Desk)


class _Stub:
    """_collecting() 只看 enabled 一个字段，不必真加载模型。"""

    def __init__(self, enabled: bool):
        self.enabled = enabled


probe.users, probe.auto_enroll, probe.self_enroll = _Stub(False), True, True
probe.state, probe.echo_until = "待命", 0.0
check("待命且没注册 → 该攒", probe._collecting() is True, "")
probe.state = "在说"
check("正在播报 → 不攒", probe._collecting() is False, "")
probe.state, probe.echo_until = "待命", time.time() + 0.5
check("播报后 0.6s 尾巴里 → 不攒", probe._collecting() is False, "")
probe.echo_until, probe.self_enroll = 0.0, False
check("自检注入（self_enroll=False）→ 不攒", probe._collecting() is False, "")
probe.self_enroll, probe.auto_enroll = True, False
check("关掉自动采样 → 不攒", probe._collecting() is False, "")
probe.auto_enroll = True
probe.users = _Stub(True)
check("已经注册过 → 不再攒", probe._collecting() is False, "")

# ---- 8. 待验证 → 验证通过 ---------------------------------------------
print("\n[8] 注册后的自验证（防注册到噪声/别人的声音）")
vv = voice.Voice(cfg)
vv.path = tmp / "verify.json"
vv.print = None
vv.cands = []
vv.save([vv.embed(s) for s in me[:4]])
check("刚注册时是待验证状态", vv.pending is True, "")
check("待验证时文件里 verified=false",
      json.loads(vv.path.read_text(encoding="utf-8"))["verified"] is False, "")
check("待验证时已经会拦外人", not vv.check(other[0])[0], f"{vv.check(other[0])[1]:.3f}")
r = vv.mark_verified()
check("验证通过写入成功", r.get("ok") is True, str(r))
check("验证后不再是待验证", vv.pending is False, "")
check("文件里 verified=true", json.loads(vv.path.read_text(encoding="utf-8"))["verified"] is True, "")
vz = voice.Voice(cfg)
vz.path = vv.path
vz.print = None
vz._load()
check("重启后仍是已验证状态", vz.pending is False, "")

# ---- 9. 清空 -----------------------------------------------------------
print("\n[9] 说「忘掉我的声音」")
res5 = vr.forget()
check("返回成功", res5.get("ok") is True, res5.get("msg", ""))
check("不再启用", vr.enabled is False, "")
check("文件已删", not vp.path.exists(), str(vp.path))
check("清空后谁都放行", vr.check(other[0])[0], "回到「谁说话都听」")

print("\n" + ("全部通过" if not fails else f"没过的 {len(fails)} 项：{fails}"))
if tmp.exists():
    for p in tmp.iterdir():
        try:
            p.unlink()
        except Exception:
            pass
    try:
        tmp.rmdir()
    except Exception:
        pass
raise SystemExit(0 if not fails else 1)
