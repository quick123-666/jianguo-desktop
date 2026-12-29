"""验收主循环里的声纹分支（不是模块层，是真跑一整套 selftest）。

要证明的事：
  A. 注册成「本人音色」→ 灌进本人的话 → 应当通过并写 verified: true
  B. 注册成「别人音色」→ 灌进本人的话 → 被挡、记一次失败，人还在（不误删）
  C. 失败攒到 3 次 → 自动作废（计数写在名册里，重启不清零）

安全：只动 ~/.jardesk/users.json，跑前备份、跑完恢复原样。
"""
import json
import pathlib
import subprocess
import sys
import time

import numpy as np

from jd import audio, config, speech

PROJ = pathlib.Path(__file__).resolve().parent
PY = sys.executable
HOME = pathlib.Path.home() / ".jardesk"
UJ = HOME / "users.json"
fails = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        fails.append(name)


cfg = config.load()
sp = speech.Speech(cfg)
tts = sp.tts()
LOG = pathlib.Path(cfg["log_dir"]) / f"desk-{time.strftime('%Y%m%d')}.log"


def pcm(text, sid=62):
    a = tts.generate(text, sid=sid, speed=1.0)
    return audio.resample_16k(np.asarray(a.samples, np.float32), a.sample_rate)


def vectors(sid, lines):
    from jd import users as u

    U = u.Users(cfg)
    return [U.voice.embed(pcm(t, sid)) for t in lines]


def write_roster(name, sid, lines, verified=False, fail=0):
    """直接把一个人写进真机名册（模拟"刚录完还没确认"）。"""
    from jd import users as u

    U = u.Users(cfg)
    U.items = []
    U.voice.print = None
    U.voice.cands = []
    res = U.add(name, vectors(sid, lines), role="owner")
    assert res.get("ok"), res
    d = json.loads(UJ.read_text(encoding="utf-8"))
    d["users"][0]["verified"] = verified
    d["users"][0]["fail"] = fail
    UJ.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    (HOME / "users.json.tmp").unlink(missing_ok=True)
    # 落盘后立刻用正式加载器读回来：避免「写进去了但主程序读不到」被误判成识别问题
    chk = u.Users(cfg)
    check("名册落盘后能读回（enabled 且有条目）",
          bool(chk.enabled and chk.get(name)),
          f"enabled={chk.enabled} 条目={bool(chk.get(name))}")
    return d


def log_len():
    try:
        return len(LOG.read_text(encoding="utf-8", errors="ignore").splitlines())
    except Exception:
        return 0


def log_since(mark):
    try:
        return "\n".join(LOG.read_text(encoding="utf-8", errors="ignore").splitlines()[mark:])
    except Exception:
        return ""


def selftest(mark):
    p = subprocess.run([PY, "-m", "jd.main", "--selftest-plain", "--no-bar"], cwd=str(PROJ),
                       capture_output=True, text=True, timeout=180)
    return p.returncode, log_since(mark)


def roster():
    try:
        return json.loads(UJ.read_text(encoding="utf-8"))["users"]
    except Exception:
        return []


LINES = ["我叫建国，这声音是我的。", "帮我看看今天有什么事。",
         "先别急，我再说一句完整的。", "桌面上那个窗口关掉吧。"]

backup = UJ.read_bytes() if UJ.exists() else None
print(f"备份现有名册：{'有' if backup else '没有（本来就是干净的）'}\n")
try:
    # ---- A. 本人音色 → 通过 --------------------------------------
    print("[A] 名册里放本人音色（62 男声，待确认），再灌一句本人的话")
    write_roster("建国", 62, LINES)
    check("名册里是待确认", roster()[0]["verified"] is False, "")

    mark = log_len()
    rc, out = selftest(mark)
    check("自检跑完退出码 0", rc == 0, f"rc={rc}")
    check("日志里出现「自验证通过 建国」", "[voice] 自验证通过 建国" in out,
          [l for l in out.splitlines() if "[voice]" in l][:3])
    check("名册里 verified 变成 true", roster()[0]["verified"] is True, "")
    check("验证那一句没被当成指令执行", "command: 你能干什么" not in out, "")

    # ---- B. 别人音色 → 挡住、记一次失败、人还在 --------------------
    print("\n[B] 名册里放外人音色（50 女声），再灌一句本人的话")
    write_roster("冒牌", 50, ["我是一个完全不同的人。", "这句子是拿来测挡不挡的。",
                              "系统要是认了我就说明没用。", "再来一句凑够四段。"])
    mark = log_len()
    rc, out = selftest(mark)
    check("自检跑完退出码 0", rc == 0, f"rc={rc}")
    check("日志里出现「验证没过」", "验证没过" in out, [l for l in out.splitlines() if "[voice]" in l][:3])
    check("只记了一次失败", roster() and roster()[0]["fail"] == 1, str(roster()[:1] and roster()[0]["fail"]))
    check("人还在（没被一次误删）", len(roster()) == 1 and roster()[0]["name"] == "冒牌", "")
    check("那一句被挡住（没有 command:）", "command: 你能干什么" not in out, "")

    # ---- C. 第 3 次失败 → 自动作废 --------------------------------
    print("\n[C] 失败计数改成 2，再灌一句外人（凑到第 3 次）")
    d = json.loads(UJ.read_text(encoding="utf-8"))
    d["users"][0]["fail"] = 2
    UJ.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    mark = log_len()
    rc, out = selftest(mark)
    check("自检跑完退出码 0", rc == 0, f"rc={rc}")
    check("日志里出现「连续 3 次不像」", "连续 3 次不像" in out,
          [l for l in out.splitlines() if "[voice]" in l][:3])
    check("名册里那个人被删掉", roster() == [], str(roster())[:80])
finally:
    if backup is not None:
        UJ.write_bytes(backup)
        print(f"\n已恢复原名册（{len(backup)} 字节）")
    else:
        UJ.unlink(missing_ok=True)
        print("\n已清理：恢复成没有名册的干净状态")

print("\n" + ("全部通过" if not fails else f"没过的 {len(fails)} 项：{fails}"))
raise SystemExit(0 if not fails else 1)
