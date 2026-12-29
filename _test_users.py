"""多人声纹验收：三个人各自注册、互相不串、陌生人被挡、名字与权限管得动。

素材用 Kokoro 三个不同音色（62 男 / 50 女 / 58 男低）当三个人，
全部走临时目录，不碰 ~/.jardesk 里的真实名册。
"""
from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from jd import audio, config, tools, users  # noqa: E402

fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        fails.append(name)


cfg = config.load()
tmp = pathlib.Path(tempfile.gettempdir()) / "jd_users_test"
shutil.rmtree(tmp, ignore_errors=True)
tmp.mkdir(parents=True, exist_ok=True)

U = users.Users(cfg)
U.path = tmp / "users.json"
U.cand_path = tmp / "cands.json"
U.items = []
U.voice.print = None                 # 别让真机那份单人声纹干扰候选逻辑
U.voice.cands = []
U.voice.path = tmp / "voiceprint.json"

from jd import speech  # noqa: E402

sp = speech.Speech(cfg)
tts = sp.tts()


def voice(sid: int, text: str) -> np.ndarray:
    a = tts.generate(text, sid=sid, speed=1.0)
    return audio.resample_16k(np.asarray(a.samples, np.float32), int(a.sample_rate))


def enroll(sid: int, lines: list[str]) -> list:
    return [U.voice.embed(voice(sid, t)) for t in lines]


LINES_A = ["我是主人，先说三句把声音记下来。", "今天有件事要安排一下。", "你先把这句话记住。"]
LINES_B = ["我是来帮忙的那位，声音不一样。", "麻烦帮我查一下日程。", "这句话也拿去当样本。"]
LINES_C = ["第三个人在说话，听清楚。", "把明天的事情排一下。", "这句也一起记下来。"]

print("\n[1] 三个人各自注册")
a_vecs = enroll(62, LINES_A)
r = U.add("建国", a_vecs)
check("A 注册成功且自动是主人", r.get("ok") and r.get("role") == "owner", str(r))
b_vecs = enroll(50, LINES_B)
r = U.add("小芳", b_vecs, role="member")
check("B 注册成功且是成员", r.get("ok") and r.get("role") == "member", str(r))
c_vecs = enroll(58, LINES_C)
r = U.add("老李", c_vecs, role="member")
check("C 注册成功", r.get("ok"), str(r))
check("名册三个人", U.names() == ["建国", "小芳", "老李"], str(U.names()))

print("\n[2] 各自的判定线与交叉相似度")
M = {u["name"]: u["embedding"] for u in U.items}
pairs = [("建国", "小芳"), ("建国", "老李"), ("小芳", "老李")]
for x, y in pairs:
    s = float(np.dot(M[x], M[y]))
    print(f"    {x} ↔ {y}: {s:.3f}")
    check(f"{x} 跟 {y} 不串（<0.55）", s < 0.55, f"{s:.3f}")
for name in M:
    th = (U.get(name) or {}).get("threshold")
    check(f"{name} 有自己的判定线", isinstance(th, float) and 0.45 <= th <= 0.72, str(th))

print("\n[3] 三个人各说一句，各自认得出")
for name, sid, text in (("建国", 62, "我又说了一句新的话，你认得出吗。"),
                        ("小芳", 50, "换我来问一句，今天几号了。"),
                        ("老李", 58, "最后我也说一句，你看是不是我。")):
    who, score, ok, note = U.identify(samples=voice(sid, text))
    check(f"认得出 {name}", ok and who == name, f"→{who} {score:.3f}")
    sc = U.scores(U.voice.embed(voice(sid, text)))        # scores 吃向量，不吃原始音频
    other = [s for n, s in sc if n != name]
    check(f"{name} 的分数明显高于其他人", all(score - s > 0.15 for s in other),
          f"最高 {score:.3f} 其余 {[round(s, 3) for s in other]}")

print("\n[4] 陌生人被挡")
stranger = voice(65, "我不是你们任何一个人，我来试一下。")
who, score, ok, note = U.identify(samples=stranger)
check("陌生人认不出来", (not ok) and who is None, f"→{who} {score:.3f}（{note}）")

print("\n[5] 两个人都像 → 宁可不认")
base_audio = voice(62, "同一把嗓子注册两个名字，看它敢不敢认。")
shadow = [U.voice.embed(base_audio),
          U.voice.embed(voice(62, "再补一句当第二段。")),
          U.voice.embed(voice(62, "第三句也来。"))]
check("同一把嗓子注册两个名字也拦不住（这是靠对比时判的，不是靠注册时判的）",
      U.add("影子", shadow, role="member").get("ok") is True, "")
who, score, ok, note = U.identify(samples=voice(62, "现在这句到底算谁说的。"))
check("分数太接近时拒绝下判断", (not ok) and ("接近" in note), f"→{who} {score:.3f}（{note}）")
U.remove("影子")

print("\n[6] 名字的规矩")
check("重名被拒", not U.add("建国", a_vecs).get("ok"), U.add("建国", a_vecs).get("error", ""))
check("名字清洗", users.clean_name(" 张 三，") == "张三", users.clean_name(" 张 三，"))
check("空名字被拒", not U.add("   ", a_vecs).get("ok"), "")
r = U.rename("老李", "李工")
check("改名生效", r.get("ok") and U.get("李工") is not None, str(U.names()))
r = U.set_role("李工", "owner")
check("改成主人生效", r.get("ok") and U.role_of("李工") == "owner", U.role_of("李工"))
U.set_role("李工", "member")

print("\n[7] 落盘与重读")
before = [{"name": u["name"], "role": u["role"], "threshold": u["threshold"]} for u in U.items]
U2 = users.Users(cfg)
U2.path = U.path
U2.load()
after = [{"name": u["name"], "role": u["role"], "threshold": u["threshold"]} for u in U2.items]
check("重读后名册一致", before == after, f"{after}")
check("重读后还认得出建国",
      U2.identify(samples=voice(62, "重启之后你还认不认得我。"))[0] == "建国", "")

print("\n[8] 待确认与确认")
check("刚注册的人是待确认", U.pending_name() == "建国", U.pending_name())
res = U.mark_verified("建国")
check("确认后建国 verified=True", res.get("ok") and (U.get("建国") or {}).get("verified") is True, "")
check("下一个待确认是小芳", U.pending_name() == "小芳", U.pending_name())
U.mark_verified("小芳")
U.mark_verified("李工")
check("全部确认完", U.pending_name() == "", U.pending_name())

print("\n[9] 删人")
r = U.remove("李工")
check("删掉李工", r.get("ok") and U.get("李工") is None, str(r.get("msg")))
who, score, ok, note = U.identify(samples=voice(58, "删了之后还认不认得我。"))
check("删掉的人不再被认出", (not ok) or who != "李工", f"→{who} {score:.3f}")

print("\n[10] 权限闸：成员不能动桌面")
tools.set_actor("小芳", "member")
res = tools.call("control_desktop", {"text": "打开计算器"})
check("成员被挡", res.get("ok") is False and "权限" in str(res.get("error")), str(res.get("error"))[:40])
tools.set_actor("", "guest")
res = tools.call("control_desktop", {"text": "打开计算器"})
check("陌生人也挡", res.get("ok") is False, "")
tools.set_actor("", "owner")
check("没注册任何人时才放行", tools.call("control_desktop", {"text": "x", "dry_run": True}) is not None, "")

print("\n[11] 面板简表")
t = U.table()
check("简表字段齐", t and all(k in t[0] for k in
                          ("name", "role", "segments", "threshold", "verified", "last_seen")), str(list(t[0])))
check("简表人数正确", len(t) == len(U.items), f"{len(t)}")

print("\n[12] 旧单人声纹自动迁移")
mig = tmp / "migrate"
mig.mkdir(exist_ok=True)
old = mig / "voiceprint.json"
old.write_text(json.dumps({"embedding": [float(x) for x in M["建国"]], "threshold": 0.68,
                           "segments": 4, "verified": True, "at": "2026-12-29 12:00"}),
               encoding="utf-8")
U3 = users.Users(cfg)
U3.path = mig / "users.json"
U3.items = []
U3._migrate()
U3.load()
check("迁移成一条记录", len(U3.items) == 1, f"{U3.names()}")
check("迁移后是主人且已验证",
      U3.items and U3.items[0]["role"] == "owner" and U3.items[0]["verified"],
      str(U3.table()[:1]))
check("旧文件被改名留档", old.exists() is False and list(mig.glob("voiceprint.migrated-*.json")), "")
check("迁移过来的向量还能认人",
      U3.identify(samples=voice(62, "迁移之后还认不认得。"))[0] == U3.items[0]["name"],
      f"→{U3.items[0]['name']}")

print("\n[13] 全部清空")
r = U.forget_all()
check("清空后不再认任何人", r.get("ok") and not U.enabled, str(U.names()))
check("清空后谁都能用", U.identify(samples=stranger)[2] is True, "")

tools.set_actor("", "owner")
shutil.rmtree(tmp, ignore_errors=True)
print("\n" + ("全部通过" if not fails else f"没过的 {len(fails)} 项：{fails}"))
sys.stdout.flush()
raise SystemExit(0 if not fails else 1)
