# -*- coding: utf-8 -*-
"""验收「第一次声纹认证录制完成 → 播欢迎语音 → 播完自动删文件」。

全用临时目录和注入的播放函数（不碰真机名册、不碰仓库里的 welcome/欢迎.wav），
最后一项用 0.4 秒提示音真走一遍 sounddevice，确认 wav 能解码能出声。

    python _test_welcome.py
"""
from __future__ import annotations

import json
import pathlib
import shutil
import tempfile
import time
import wave
from collections import deque

import numpy as np

from jd import config, main, welcome

PROJ = pathlib.Path(__file__).resolve().parent
BUNDLED = PROJ / "welcome" / "欢迎.wav"
fails: list[str] = []
tmp = pathlib.Path(tempfile.mkdtemp(prefix="jd-welcome-"))
OLD_HOME = config.HOME


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        fails.append(name)


def make_wav(path: pathlib.Path, seconds: float = 0.3, freq: float = 440.0, sr: int = 24000) -> None:
    n = int(sr * seconds)
    t = np.arange(n, dtype=np.float32) / sr
    pcm = (np.sin(2 * np.pi * freq * t) * 0.25 * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


print("== 1. 仓库自带欢迎语音 ==")
with wave.open(str(BUNDLED), "rb") as w:
    dur = w.getnframes() / w.getframerate()
    chk = (w.getsampwidth() == 2 and w.getnchannels() == 1 and w.getframerate() > 0)
print(f"  文件 {BUNDLED.name} {BUNDLED.stat().st_size} 字节 {dur:.2f}s")
check("自带 wav 存在且是 16-bit 单声道", chk)
check("时长合理（5~25 秒）", 5 <= dur <= 25, f"{dur:.2f}s")

print("\n== 2. 设置开关 / 文件缺失 / 播放失败 ==")
home1 = tmp / "home1"
home1.mkdir()
wav = tmp / "a.wav"
make_wav(wav)
cfg_off = {"welcome_after_enroll": False, "welcome_audio": str(wav)}
r = welcome.play_once(cfg_off, home=home1, play=lambda p: None)
check("设置关了不播", r["played"] is False and wav.exists(), r["reason"])
cfg_missing = {"welcome_after_enroll": True, "welcome_audio": str(tmp / "nope.wav")}
r = welcome.play_once(cfg_missing, home=home1, play=lambda p: None)
check("音频不存在不播", r["played"] is False and "不存在" in r["reason"], r["reason"])
calls = []
def boom(p):
    calls.append(str(p))
    raise RuntimeError("没有声卡")
r = welcome.play_once({"welcome_audio": str(wav)}, home=home1, play=boom)
check("播放失败：不删文件、不落标记", r["played"] is False and wav.exists() and not welcome.marker(home1).exists(), r["reason"])

print("\n== 3. 正常播一次：播完删文件 + 落标记，第二次不再播 ==")
seen = []
r = welcome.play_once({"welcome_audio": str(wav)}, home=home1, play=lambda p: seen.append(str(p)))
check("播了，播的就是配置的那个文件", r["played"] is True and seen == [str(wav)])
check("播完文件被删掉", r["deleted"] is True and not wav.exists())
check("落 welcome.json 标记", welcome.marker(home1).exists() and json.loads(welcome.marker(home1).read_text(encoding="utf-8"))["deleted"] is True)
wav2 = tmp / "b.wav"
make_wav(wav2)
seen2 = []
r = welcome.play_once({"welcome_audio": str(wav2)}, home=home1, play=lambda p: seen2.append(str(p)))
check("第二次不再播（标记在）", r["played"] is False and seen2 == [] and wav2.exists(), r["reason"])

print("\n== 4. 真走一遍 sounddevice 播 wav ==")
wav3 = tmp / "tone.wav"
make_wav(wav3, seconds=0.4)
ok_play = True
try:
    welcome._play_wav(wav3)
except Exception as exc:  # noqa: BLE001
    ok_play = False
    print("  异常:", type(exc).__name__, exc)
check("sounddevice 能解码并播完 16-bit wav", ok_play)


print("\n== 5. Desk._finish_enroll 端到端：第一次录完 → 自动播 → 删 → 第二次录不播 ==")
config.HOME = tmp / "home2"
config.HOME.mkdir()
try:
    played_paths: list[str] = []
    orig_play = welcome._play_wav
    welcome._play_wav = lambda p: played_paths.append(str(p))

    class FakeVad:
        def reset(self): pass
        def accept_waveform(self, fr): pass
        def is_speech_detected(self): return True

    class FakeUsers:
        OWNER = "owner"
        def __init__(self): self.cands = []
        def get(self, name): return None
        def remove(self, name): return None
        def add(self, name, vecs): return {"ok": True, "segments": len(vecs), "threshold": 0.7, "dropped": 0}
        def embed(self, s): return np.ones(4, np.float32)
        def table(self): return [{"name": "测试员", "role": "owner", "verified": False}]
        def pending_name(self): return "测试员"
        def stranger_chat(self): return False

    class Bar:
        def __init__(self): self.states = []; self.hints = []; self.subs = []
        def state(self, s): self.states.append(s)
        def subtitle(self, t): self.subs.append(t)
        def hint(self, t): self.hints.append(t)
        def voiceinfo(self, d): pass

    def make_desk(wav_path):
        d = object.__new__(main.Desk)
        d.cfg = {"welcome_after_enroll": True, "welcome_audio": str(wav_path)}
        d.bar = Bar()
        d.voice = False
        d.vad = FakeVad()
        d.state, d.until = "standby", 0.0
        d._buf = np.zeros(0, np.float32)
        d.hist = deque(maxlen=700)
        d.n = 0
        d.start_f, d.sil = None, 0
        d.enrolling = 0.0
        d.enroll_raw = [np.ones(16000 * 2, np.float32) * 0.1]
        d.enroll_seconds = 15.0
        d.enroll_name = "测试员"
        d._enroll_left = None
        d.echo_until = 0.0
        d.welcoming = False
        d.actor, d.actor_role = "", "owner"
        d.users = FakeUsers()
        d.auto_enroll = True
        d.self_enroll = True
        d.wake_required = False
        d.logs = []
        d.log = lambda s: d.logs.append(s)
        return d

    w1 = tmp / "w1.wav"; make_wav(w1)
    desk = make_desk(w1)
    desk._finish_enroll()
    txt = "\n".join(desk.logs)
    check("第一次录完触发了欢迎语音", played_paths == [str(w1)], str(played_paths))
    check("播完 w1 被删、welcome.json 已落", (not w1.exists()) and welcome.marker(config.HOME).exists())
    check("日志有 [welcome] 播完记录", "[welcome] 欢迎语音播完" in txt and "音频文件已删=True" in txt)
    check("状态条先「在说」再回「在听」并显示欢迎字幕",
          "在说" in desk.bar.states and desk.bar.states[-1] == "在听" and desk.bar.subs and "欢迎使用贾建国项目" in desk.bar.subs[-1])
    check("播完 welcoming 关掉、回声保护窗已设", desk.welcoming is False and desk.echo_until > time.time())

    w2 = tmp / "w2.wav"; make_wav(w2)
    played_paths.clear()
    desk2 = make_desk(w2)
    desk2._finish_enroll()
    check("第二次录完不再播（文件原样在）", played_paths == [] and w2.exists())

    # welcoming=True 时麦克风进来的音频全丢
    d3 = make_desk(tmp / "w3.wav")
    d3.welcoming = True
    d3.feed(np.ones(1024, np.float32))
    check("放欢迎语音时麦克风音频全丢（_buf 仍空）", len(d3._buf) == 0)
    welcome._play_wav = orig_play
finally:
    config.HOME = OLD_HOME

print("\n" + ("全部通过" if not fails else f"没过的 {len(fails)} 项：{fails}"))
try:
    shutil.rmtree(tmp, ignore_errors=True)
except Exception:
    pass
raise SystemExit(0 if not fails else 1)