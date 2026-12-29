"""临时造一份演示名册（两个成员），给面板截图用；用完 `off` 清掉。

不碰真实数据：off 时把 users.json 删掉（真机现在是干净起点，没有名册）。
"""
import json
import pathlib
import sys

from jd import audio, config, speech, users

HOME = pathlib.Path.home() / ".jardesk"
UJ = HOME / "users.json"
BAK = HOME / "users.demo-backup.json"

cfg = config.load()
mode = sys.argv[1] if len(sys.argv) > 1 else "on"

if mode == "off":
    if BAK.exists():
        BAK.replace(UJ)
        print("已恢复真实名册")
    else:
        UJ.unlink(missing_ok=True)
        print("已清掉演示名册，回到干净起点")
    raise SystemExit(0)

if UJ.exists() and not BAK.exists():
    UJ.replace(BAK)
    print("先把真实名册备份成 users.demo-backup.json")

U = users.Users(cfg)
U.items = []
U.voice.print = None
U.voice.cands = []
sp = speech.Speech(cfg)
tts = sp.tts()


def vec(sid, text):
    a = tts.generate(text, sid=sid, speed=1.0)
    return U.voice.embed(audio.resample_16k(a.samples, a.sample_rate))


L1 = ["我是建国，先录三句把声音记下来。", "今天有件事要安排一下。", "你先把这句话记住。"]
L2 = ["我是小芳，声音和建国不一样。", "麻烦帮我查一下日程。", "这句也拿去当样本。"]

r = U.add("建国", [vec(62, t) for t in L1], role="owner")
print("建国:", r.get("ok"), r.get("threshold"))
r2 = U.add("小芳", [vec(50, t) for t in L2], role="member")
print("小芳:", r2.get("ok"), r2.get("threshold"))
d = json.loads(UJ.read_text(encoding="utf-8"))
d["users"][0]["verified"] = True
d["users"][0]["verified_at"] = "2026-12-29 15:40"
d["users"][0]["last_seen"] = "2026-12-29 15:52"
UJ.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
print("演示名册就绪:", [u["name"] for u in d["users"]])
