"""主循环：麦克风 → 逐帧人声判定 → 自己切句 → 识别 → 唤醒/命令状态机 → 状态条。

切句不依赖 sherpa 的 SpeechSegment（实测分块喂时 samples 会是空段），只借它的
`is_speech_detected()`，边界由这里的帧计数决定。

用法：
    python -m jd.main              # 常驻，屏底状态条 + 真实麦克风
    python -m jd.main --selftest   # 不用麦克风：合成「嗨贾维斯」「打开计算器」灌进来验证
    python -m jd.main --no-bar     # 不开窗口，只走控制台
"""
from __future__ import annotations

import json
import queue
import re
import sys
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jd import audio, brain, config, kws_wake, speech, tools, users, voice, wake, welcome  # noqa: E402


def too_short(text: str, limit: int = 3) -> bool:
    """去掉标点后不到 limit 个字就别猜了——「任务」两个字猜出来的全是错的，直接追问。"""
    core = re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]", "", text or "")
    return 1 < len(core) <= limit


# 语气词表：整句都是这些字，就是噪声或口头语，不该回话。
# 2026-12-29 实测：一天里「嗯」被识别出 10 次，每次都播报一整句「太短了我猜不准」——
# 人没说话，程序自己在说，这是最吵的一种错。
FILLERS = set("嗯啊哦噢呃唉哎诶呀哈呵哼唔喂恩额欸咩嘿哟欸麼么")
NOISE_RMS = 0.012      # 段内 RMS 低于此值当噪声（实测误触段 0.004~0.024，真人 0.067~0.107 是 peak，rms 约三分之一）


def _core(text: str) -> str:
    return re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]", "", text or "")


def is_filler(text: str) -> bool:
    """整句都是语气词（含重复，如「嗯嗯」「啊啊」），或压根没有字。"""
    core = _core(text)
    return (not core) or all(ch in FILLERS for ch in core)


def cut_speech(x: np.ndarray, vad, frame: int = 512, min_frames: int = 16) -> list[np.ndarray]:
    """按 VAD 把人声切成段（每段至少 16 帧 ≈ 0.32 s）。

    录声纹的两条路（`--enroll` 命令行、状态条上的「认人」面板）共用这一份，
    免得两边切法不一样、录出来的样本对不上。
    """
    try:
        vad.reset()
    except Exception:
        pass
    out, cur = [], []
    for i in range(0, len(x) - frame, frame):
        fr = x[i:i + frame]
        vad.accept_waveform(fr)
        if vad.is_speech_detected():
            cur.append(fr)
        elif cur:
            if len(cur) >= min_frames:
                out.append(np.concatenate(cur))
            cur = []
    if len(cur) >= min_frames:
        out.append(np.concatenate(cur))
    return out

FRAME = 512            # silero 的窗口（32 ms）
HIST = 700             # 保留最近 700 帧 ≈ 22 s，供切句回溯
PRE = 4                # 前导 128 ms：silero 常把第一个音节切掉
MIN_SIL = 16           # 0.5 s 静音判为一句结束
MIN_SEG = 10           # 最短一句 0.32 s，短于此当噪声丢掉
AWAKE_SECONDS = 12.0


class Desk:
    def __init__(self, cfg: dict, bar=None, speak=False, self_enroll: bool = True):
        self.cfg = cfg
        self.bar = bar
        # self_enroll=False 用于自检：自检灌进来的是合成音，不能当成用户的声纹样本
        self.self_enroll = self_enroll
        self.voice = speak or bool(cfg.get("speak", True))
        self.sp = speech.Speech(cfg)
        self.vad = self.sp.vad()
        self.brain = brain.Brain(cfg)
        self.state = "standby"
        self.until = 0.0
        self._buf = np.zeros(0, np.float32)
        self.hist: deque = deque(maxlen=HIST)
        self.n = 0                 # 已处理的帧数（绝对帧号）
        self.start_f: int | None = None
        self.sil = 0
        self.paused_file = config.HOME / "paused"     # 存在即暂停聆听（跨进程可读）
        self.noise_rms = float(cfg.get("noise_rms", NOISE_RMS))   # 段能量下限，低于当噪声
        self.enrolling = 0.0                          # 录声纹的结束时间（0 = 没在录）
        self.welcoming = False                        # 正在放欢迎语音（期间麦克风全丢，别把自己的欢迎词当说话）
        self.enroll_raw: list[np.ndarray] = []
        self.enroll_seconds = 15.0
        self.enroll_name = ""                         # 这次录声纹是给谁录（空 = 自动起名）
        self._reminded: set[str] = set()
        self.users = users.Users(cfg)                 # 多人声纹：一人一条，各自的名字和权限
        self.actor = ""                               # 当前说话人（认出来的名字）
        self.actor_role = "owner"                     # 认不出来且注册过 → 空；没注册 → owner
        self.auto_enroll = bool(cfg.get("auto_enroll", True))   # 一个人都没注册时边听边攒样本
        self.wake_required = bool(cfg.get("wake_required", False))
        self.acoustic = None                          # 严格唤醒模式用的声学 KWS（按需加载）
        self._acoustic_tried = False
        self.kws_hit_at = 0.0                         # 最近一次声学唤醒命中时间
        self.echo_until = 0.0                         # 播报后的回流保护窗口
        self._say_lock = threading.Lock()             # 播报互斥：一次只允许一路音频出声
        self.aec = None                               # 回声消除：播报时把自己的声音减掉
        if cfg.get("aec", True):
            try:
                from jd import aec as aecmod

                self.aec = aecmod.Echo(delay_ms=int(cfg.get("aec_delay_ms", 40)))
            except Exception as exc:  # noqa: BLE001
                self.aec = None
                print(f"[aec] 关掉了：{type(exc).__name__}: {exc}", flush=True)
        self.log_path = Path(cfg["log_dir"]) / f"desk-{time.strftime('%Y%m%d')}.log"
        self._set_actor("")                        # 起来先按"还没人说话"设权限档

    # -- 输出 ---------------------------------------------------------
    def log(self, s: str) -> None:
        line = f"{time.strftime('%H:%M:%S')} {s}"
        print(line, flush=True)
        try:
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def _state(self, name: str) -> None:
        if self.bar:
            self.bar.state(name)
        self.log(f"[state] {name}")

    def _sub(self, text: str) -> None:
        if self.bar:
            self.bar.subtitle(text)

    def _hint_text(self) -> str:
        return "说「嗨，贾建国」叫我" if self.wake_required else "直接说要干什么，我在听"

    # -- 音频 ---------------------------------------------------------
    def feed(self, block: np.ndarray) -> None:
        if block is None or len(block) == 0:
            return
        if self.enrolling:                        # 录声纹期间：只收原始音频，不判人声也不识别
            if time.time() < self.enrolling:
                self.enroll_raw.append(np.asarray(block, dtype=np.float32))
            return
        if self.welcoming:                        # 放欢迎语音期间：麦克风全丢（含自己的回声）
            return
        x = np.asarray(block, dtype=np.float32)
        if self.aec is not None:                 # 先把自己播出去的声音减掉，再判人声
            x = self.aec.capture(x)
            if len(x) == 0:
                return
        self._buf = np.concatenate([self._buf, x])
        while len(self._buf) >= FRAME:
            frame, self._buf = self._buf[:FRAME], self._buf[FRAME:]
            self._frame(frame)

    def _frame(self, frame: np.ndarray) -> None:
        if self.paused_file.exists():      # 暂停时不判人声，省算力，也不误触发
            self.start_f, self.sil = None, 0
            return
        if time.time() < self.echo_until:  # 播报刚结束：丢掉回流音频，也把积压的旧音频吃掉
            self.start_f, self.sil = None, 0
            return
        if self.wake_required and self.state == "standby":
            if not self._acoustic_tried:
                self._acoustic_tried = True
                try:
                    self.acoustic = kws_wake.AcousticWake(self.sp)
                except Exception as exc:  # noqa: BLE001
                    self.log(f"[kws] 关掉了：{type(exc).__name__}: {exc}")
            if self.acoustic is not None and self.acoustic.enabled:
                hit = self.acoustic.feed(frame)
                if not hit:
                    return
                self.kws_hit_at = time.time()
                self.log(f"[kws] 命中 {hit}")
                self.state = "awake"
                self.until = time.time() + AWAKE_SECONDS
                self._state("在听")
                try:
                    self.vad.reset()
                except Exception:
                    pass
                self.start_f, self.sil = None, 0
                self.hist.clear()
                return
        self.hist.append(frame)
        self.n += 1
        self.vad.accept_waveform(frame)
        speaking = self.vad.is_speech_detected()
        if speaking:
            if self.start_f is None:
                self.start_f = self.n - 1
            self.sil = 0
            return
        if self.start_f is None:
            return
        self.sil += 1
        if self.sil < MIN_SIL:
            return
        end_f = self.n - self.sil
        if end_f - self.start_f >= MIN_SEG:
            self._emit(self.start_f, end_f)
        self.start_f, self.sil = None, 0

    def _emit(self, a: int, b: int) -> None:
        frames = list(self.hist)
        base = self.n - len(frames)          # hist[0] 的绝对帧号
        lo = max(0, a - PRE - base)
        hi = min(len(frames), b - base)
        if hi <= lo:
            return
        samples = np.concatenate(frames[lo:hi])
        rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))
        if rms < self.noise_rms:                    # 太轻：环境底噪、隔壁说话、椅子响，别送进识别
            self.log(f"[guard] 太轻 rms={rms:.4f} 当噪声丢掉")
            return
        try:
            self._segment(samples)
        except Exception as exc:  # noqa: BLE001
            self.log(f"[err] 识别失败 {type(exc).__name__}: {exc}")

    def flush(self) -> None:
        if len(self._buf):
            pad = FRAME - len(self._buf)
            self._frame(np.concatenate([self._buf, np.zeros(pad, np.float32)]))
            self._buf = np.zeros(0, np.float32)
        if self.start_f is not None and self.n - self.start_f >= MIN_SEG:
            self._emit(self.start_f, self.n)
            self.start_f, self.sil = None, 0

    def expire(self) -> None:
        if self.enrolling and time.time() >= self.enrolling:     # 录声纹到点了，收工
            self._finish_enroll()
            return
        if self.enrolling and self.bar:                          # 录着的时候每秒报个剩余
            left = int(self.enrolling - time.time()) + 1
            if left != getattr(self, "_enroll_left", None):
                self._enroll_left = left
                self.bar.subtitle(f"正在录你的声音，还剩 {left} 秒，连着说几句")
                self._voice_info_push()                          # 面板上的倒计时也得跟着走，别停在 15
        if self.state == "awake" and time.time() > self.until:
            self.state = "standby"
            self._state("待命")
            if self.bar:
                self.bar.hint(self._hint_text())

    # -- 暂停 / 提醒 ---------------------------------------------------
    def toggle_pause(self) -> None:
        try:
            if self.paused_file.exists():
                self.paused_file.unlink()
                self.state = "standby"
                self._state("待命")
                if self.bar:
                    self.bar.hint(self._hint_text())
                self.log("[pause] 恢复聆听")
            else:
                self.paused_file.write_text("1", encoding="utf-8")
                self._state("暂停")
                if self.bar:
                    self.bar.hint("已暂停聆听，点「继续」恢复")
                self.log("[pause] 暂停聆听")
        except Exception as exc:  # noqa: BLE001
            self.log(f"[err] 暂停切换失败 {type(exc).__name__}: {exc}")

    def remind(self) -> None:
        """到期日程：出一次声 + 状态条提示，然后标完成（同一件只提醒一次）。"""
        try:
            items = tools.due_soon(minutes=6)      # 注意：返回的是 list，不是 dict
        except Exception as exc:  # noqa: BLE001
            self.log(f"[err] 查日程失败 {type(exc).__name__}: {exc}")
            return
        for it in items or []:
            ident = str(it.get("id") or "")
            if not ident or ident in self._reminded:
                continue
            self._reminded.add(ident)
            text = f"提醒：{it.get('what') or ''}"
            self.log(f"[remind] {text} @{it.get('when')}")
            self._sub(text)
            self._state("在说")
            self._speak(text)
            self._state("待命")
            try:
                tools.mark_done(ident)
            except Exception:
                pass

    def _collecting(self) -> bool:
        """现在该不该把这话当声纹样本攒起来。

        五个条件缺一不可，其中最后两条是为了不让程序**把自己的声音当成主人**：
        正在播报时、或者刚播完那 0.6 秒尾巴里，麦克风收到的都是自己。
        """
        return (not self.users.enabled and bool(self.auto_enroll) and bool(self.self_enroll)
                and self.state != "在说" and time.time() >= self.echo_until)

    # -- 谁在说话 -----------------------------------------------------
    def _set_actor(self, name: str, role: str = "") -> None:
        """记住这句话是谁说的，并把权限档同步给工具层。

        认不出来时不能顺手给 owner——注册过任何人就降成 guest（能聊、不能动手），
        一个人都没注册才放行（等于不校验）。
        """
        self.actor = name or ""
        if name:
            self.actor_role = role or self.users.role_of(name) or "guest"
        else:
            self.actor_role = "owner" if not self.users.enabled else "guest"
        tools.set_actor(self.actor, self.actor_role)

    def _auto_name(self) -> str:
        base = users.clean_name(self.cfg.get("owner_name") or "主人") or "主人"
        if not self.users.get(base):
            return base
        i = 2
        while self.users.get(f"{base}{i}"):
            i += 1
        return f"{base}{i}"

    # -- 声纹面板：状态投给界面，动作从界面来 ---------------------------
    def _voice_info(self) -> dict:
        d = {"state": "empty", "left": 0, "who": self.actor, "cands": len(self.users.cands),
             "members": self.users.table(), "pending": self.users.pending_name(),
             "stranger_chat": self.users.stranger_chat(), "enroll_name": self.enroll_name}
        if self.enrolling:
            d["state"] = "enrolling"
            d["left"] = max(0, int(self.enrolling - time.time()) + 1)
            return d
        if d["members"]:
            d["state"] = "pending" if d["pending"] else "ok"
        return d

    def _voice_info_push(self) -> None:
        if self.bar:
            try:
                self.bar.voiceinfo(self._voice_info())
            except Exception:
                pass

    def _voice_action(self, payload: str) -> None:
        """界面上点的：录 / 启用 / 删人 / 改角色 / 改名 / 全清 / 刷新。

        payload 形如 `enroll|张三`、`role|张三|owner`、`remove|张三`，用 | 分段。
        """
        parts = str(payload or "").split("|")
        cmd = parts[0] if parts else ""
        arg = parts[1] if len(parts) > 1 else ""
        arg2 = parts[2] if len(parts) > 2 else ""
        self.log(f"[voice] 面板点了 {cmd} {arg} {arg2}".replace("  ", " "))
        if cmd == "enroll":
            if self.enrolling:
                return
            self.enroll_name = users.clean_name(arg)
            self.enrolling = time.time() + self.enroll_seconds
            self.enroll_raw = []
            self._enroll_left = None
            self.paused_file.unlink(missing_ok=True)          # 别让「暂停」把录制挡成空的
            self.state, self.until = "standby", 0.0
            self._state("在听")
            who = self.enroll_name or "新成员"
            if self.bar:
                self.bar.subtitle(f"正在录「{who}」的声音，共 {int(self.enroll_seconds)} 秒，连着说几句")
            self._voice_info_push()
            return
        if cmd == "activate":
            res = self.users.activate(arg or self._auto_name())
        elif cmd == "remove":
            res = self.users.remove(arg)
        elif cmd == "role":
            res = self.users.set_role(arg, arg2)
        elif cmd == "rename":
            res = self.users.rename(arg, arg2)
        elif cmd == "forget_all":
            res = self.users.forget_all()
        else:
            self._voice_info_push()                            # refresh
            return
        self.log(f"[voice] 面板 {cmd} → {res}")
        if self.bar:
            if res.get("ok"):
                self.bar.hint({"remove": f"「{arg}」删掉了",
                               "role": f"「{arg}」现在是{'主人' if arg2 == users.OWNER else '成员'}",
                               "rename": f"改名叫「{arg2}」了",
                               "activate": f"用攒的 {res.get('segments', 0)} 段注册了「{res.get('name', arg)}」，"
                                           f"说一句话让我确认",
                               "forget_all": "所有人都清了，现在谁说话我都听"}.get(cmd, "好了"))
            else:
                self.bar.hint(str(res.get("error")))
        self._voice_info_push()
        if cmd == "activate" and res.get("ok"):
            self._maybe_welcome()

    def _maybe_welcome(self) -> None:
        """第一次声纹认证录制完成：放一遍欢迎语音，只放一次，播完把音频文件删掉。

        放的时候把麦克风整段丢掉（``self.welcoming``），否则自己的欢迎词会被当成「刚注册那个人
        的验证句」拿去比声纹，可能把刚录好的人直接判三次不像作废。
        """
        if not welcome.pending(self.cfg):
            return
        self.welcoming = True
        self._state("在说")
        self._sub(welcome.TEXT)
        if self.bar:
            self.bar.hint("欢迎使用贾建国项目")
        t0 = time.time()
        res = welcome.play_once(self.cfg, log=self.log)
        self.log(f"[welcome] {res}")
        if res.get("played"):
            self.log(f"[welcome] 欢迎语音播完 {time.time() - t0:.1f}s，音频文件已删={res.get('deleted')}")
        # 放完把这段时间积下的回流全清掉，别拿去识人或当声纹样本
        self._buf = np.zeros(0, np.float32)
        self.hist.clear()
        self.start_f, self.sil = None, 0
        self.echo_until = time.time() + 1.2
        self.welcoming = False
        self._state("在听")
        if self.bar:
            self.bar.hint(self._hint_text())

    def _finish_enroll(self) -> None:
        """面板录制到点：切段、注册成指定名字（同一套剔离群 + 定阈值 + 待确认）。"""
        self.enrolling = 0.0
        self._enroll_left = None
        raw, self.enroll_raw = self.enroll_raw, []
        name, self.enroll_name = self.enroll_name or self._auto_name(), ""
        self.start_f, self.sil = None, 0
        self.state, self.until = "standby", 0.0
        self._state("待命")
        if not raw:
            self.log("[enroll] 面板录制没收到音频")
            if self.bar:
                self.bar.hint("没收到声音，检查麦克风后再点一次")
            self._voice_info_push()
            return
        # mic.q 回调里已降到 16k（见 audio.Mic._cb 的 down），不能再按 48k 抽稀一次：
        # 否则 15 秒被压成 5 秒三倍速尖啸，VAD 切不出人声、声纹向量也失真。
        x = np.concatenate(raw).astype(np.float32)
        segs = cut_speech(x, self.vad)
        vecs = [self.users.embed(s) for s in segs]
        # 已经在的人 → 重录（先删后加，等于覆盖他那条）
        if self.users.get(name):
            self.users.remove(name)
        res = self.users.add(name, vecs)
        self.log(f"[enroll] 面板录制「{name}」{len(x)/16000:.1f}s peak={float(np.abs(x).max()):.3f} 切出 {len(segs)} 段 → {res}")
        if self.bar:
            if res.get("ok"):
                self.bar.hint(f"「{name}」录好了 {res['segments']} 段、判定线 {res['threshold']}；"
                              f"让他随便说一句话确认")
            else:
                self.bar.hint(f"「{name}」{res.get('error')}")
        self._voice_info_push()
        if res.get("ok"):
            self._maybe_welcome()

    # -- 状态机 -------------------------------------------------------
    def _segment(self, samples: np.ndarray) -> None:
        text = self.sp.text(samples)
        if not text:
            return
        # 先挡噪声：语气词整句（「嗯」「啊」「嗯嗯」）和一个字的碎片一律不回话。
        # 不回话 = 不播报、不进大模型、不改状态，只写一行日志。
        if is_filler(text):
            self.log(f"[guard] 语气词「{text}」不回应")
            return
        if len(_core(text)) <= 1:
            self.log(f"[guard] 一个字「{text}」不当指令")
            return
        low = text.replace(" ", "")
        # ---- 声纹口令（多人都能用）------------------------------------
        # 「我叫张三」：把攒下的样本注册成张三
        m = re.search(r"我叫([\u4e00-\u9fa5A-Za-z]{1,8})", low)
        if m:
            name = m.group(1)
            if self.users.get(name):
                self._reply_out(f"已经有一个叫「{name}」的了，换个名字，或者说「忘掉{name}的声音」先删掉")
                return
            res = self.users.activate(name)
            if res.get("ok"):
                msg = (f"记住了，「{name}」先记下 {res.get('segments', 0)} 段"
                       + (f"，剔掉 {res['dropped']} 段不像你的" if res.get("dropped") else "")
                       + f"，判定线 {res.get('threshold', 0)}。现在随便说一句，我确认是不是{name}")
            else:
                msg = str(res.get("error"))
            self.log(f"[voice] 注册 {name} → {res}")
            self._reply_out(msg)
            if res.get("ok"):
                self._maybe_welcome()
            return
        # 「都有谁」：报一遍名册
        if any(k in low for k in ("都有谁", "谁注册了", "几个人", "名册", "用户列表")):
            t = self.users.table()
            if not t:
                self._reply_out("还没注册任何人，谁说话我都听")
            else:
                parts = [f"{u['name']}（{'主人' if u['role'] == users.OWNER else '成员'}"
                         + ("" if u["verified"] else "，待确认") + "）" for u in t]
                self._reply_out(f"现在认 {len(t)} 个人：" + "、".join(parts))
            return
        # 「忘掉X的声音」/「忘掉我的声音」
        m = re.search(r"忘掉(.{1,8}?)的?声音", low)
        if m or any(k in low for k in ("不认人了", "取消声纹", "清空声纹")):
            who = m.group(1) if m else ""
            if who in ("我", ""):
                who = self.actor
            if who:
                res = self.users.remove(who)
            else:
                res = {"ok": False, "error": "没认出是谁，说「忘掉张三的声音」这种带名字的"}
            self.log(f"[voice] 删人 {who} → {res}")
            self._reply_out(str(res.get("msg") or res.get("error")))
            self._voice_info_push()
            return
        # 「认我」：第一个注册的人用这条（自动攒够样本后启用）
        if any(k in low for k in ("认我", "开始认人", "这是我的声音", "确认是我")):
            if self.users.owner_name():
                self._reply_out(f"已经有主人了（{self.users.owner_name()}）。要加别人，说「我叫张三」；"
                                f"要报一遍名册，说「都有谁」")
                return
            res = self.users.activate(self._auto_name())
            if res.get("ok"):
                msg = (f"记住了，先记下 {res.get('segments', 0)} 段"
                       + (f"，剔掉 {res['dropped']} 段不像你的" if res.get("dropped") else "")
                       + f"，判定线 {res.get('threshold', 0)}。"
                       f"现在随便说一句，我确认一下是不是你")
            else:
                msg = str(res.get("error"))
            self.log(f"[voice] 启用 {res}")
            self._reply_out(msg)
            if res.get("ok"):
                self._maybe_welcome()
            return
        # 攒样本见 _collecting()：一个人都没注册时边听边攒，且不在播报（否则把自己的声音当成主人）
        # 再加一条：短句不攒。噪声常被识别成一两个字（「嗯」「啊」），那是噪声不是人。
        if self._collecting() and len(low) >= 4:
            n = self.users.add_candidate(samples)
            if n in (users.Users.CAND_MIN, users.Users.CAND_MAX):
                self.log(f"[voice] 已自动采样 {n} 段")
                if self.bar:
                    self.bar.hint(f"已记住你的声音 {n} 段，说「认我」就只认你")
        # ---- 多人比对：这一句是谁说的 ---------------------------------
        if self.users.enabled:
            who, score, ok, note = self.users.identify(samples=samples)
            self.log(f"[voice] 认出 {score:.2f} → {who or '都不是'}" + (f"（{note}）" if note else ""))
            pend = self.users.pending_name()
            if ok:
                self._set_actor(who)
                self.users.note_seen(who)
                if who == pend:                     # 刚注册那个人，第一句过了才算真注册
                    res = self.users.mark_verified(who)
                    self.log(f"[voice] 自验证通过 {who} {score:.2f} {res}")
                    if self.bar:
                        self.bar.hint(f"确认了，「{who}」的声音记住了")
                    self._reply_out(f"确认了，「{who}」的声音我记住了")
                    return
            else:
                if pend:                            # 待确认那个人的验证句没过
                    p = self.users.get(pend) or {}
                    vec = self.users.embed(samples)
                    sc = self.users.scores(vec) if vec is not None else []
                    top_name = sc[0][0] if sc else ""
                    pscore = dict(sc).get(pend, 0.0)
                    # 只有「最像他、但不够他那条线」才算他本人验证失败；
                    # 别人在说话时最高分是别人，不能拿这个把待确认的人误删。
                    if top_name == pend and pscore < float(p.get("threshold", 0.6)):
                        fails = self.users.bump_fail(pend)
                        self.log(f"[voice] 「{pend}」验证没过 {pscore:.2f}（第 {fails} 次）")
                        if fails >= 3:
                            self.users.remove(pend)
                            self.log(f"[voice] 「{pend}」连续 3 次不像，注册作废")
                            if self.bar:
                                self.bar.hint(f"「{pend}」录的那组不像他，已作废")
                            self._voice_info_push()
                            self._reply_out(f"「{pend}」录的那几段不像他现在说话，我作废了，让他重新录")
                            return
                        if self.bar:
                            self.bar.hint(f"还不像「{pend}」，让他再说一句")
                        self._reply_out(f"这句不像「{pend}」，{pend} 再说一句我确认一下")
                        return
                    if top_name == pend:            # 够线但跟别人太接近，判不出是谁
                        peer = sc[1][0] if len(sc) > 1 else "别人"
                        self.log(f"[voice] 「{pend}」够线但跟{peer}太近，不判")
                        self._reply_out(f"分不清是你还是{peer}，{pend} 再单独说一句")
                        return
                self._set_actor("", "")
                if self.users.stranger_chat():
                    self.log("[voice] 没认出是谁（配置允许陌生人对话）")
                else:
                    if self.bar:
                        self.bar.hint("听到没注册的声音，已忽略")
                    self.log("[voice] 不是注册过的人，不响应")
                    return
        self.log(f"heard: {text}")
        self._sub(text)
        # 免唤醒（默认）：说出来就当指令，喊了唤醒词就把它剥掉；
        # 严格模式：standby 下必须先喊「贾维斯」。
        ok, cmd = wake.hit(text)
        if self.wake_required and self.state == "standby" and not ok:
            return
        self.state = "awake"
        self.until = time.time() + AWAKE_SECONDS
        if ok and not cmd:                 # 只喊了名字，等他说要干什么
            self._state("在听")
            return
        if not ok and too_short(text):     # 只听清两三个字，别猜，直接追问
            self.log(f"[guard] 太短不猜：{text}")
            self._reply_out(f"我只听到「{text}」，太短了我猜不准，你再说一遍？")
            return
        self._command(cmd if ok else text)

    def _command(self, cmd: str) -> None:
        self.log(f"command: {cmd}")
        self._buf = np.zeros(0, np.float32)      # 丢掉思考期间积压的旧音频
        self.hist.clear()
        self.start_f, self.sil = None, 0
        self.until = time.time() + AWAKE_SECONDS

        # 零档：每次有效指令必过独立迷宫 MCP 入口（M0 非桌面直通返回 False 后继续原车道；
        # M1/M2 桌面任务在迷宫里处理完含如实播报，绝不落回大脑从头重做一遍）
        from jd import maze_bridge
        if maze_bridge.run_entry(self, cmd):
            return

        # 一档：非桌面或未启用迷宫时命中技能就直接回放，完全不进大模型（零 token 车道）
        if self._try_skill(cmd):
            return

        self._state("在想")
        reply, trace = self.brain.chat(cmd)
        if trace:
            self.log(f"[route] {trace[0].get('route')} candidates={trace[0].get('candidates')}")
        for t in trace:
            up = f" upgraded={t.get('upgraded')}" if t.get("upgraded") else ""
            self.log(f"[tool] {t['tool']} ok={t['ok']} {t.get('sec')}s{up} {t.get('error') or ''}".strip())
        self._state("在说")
        self._sub(reply)
        self.log(f"reply: {reply}")
        if self.voice:
            self._speak(reply)
        self._state("在听")

    def _try_skill(self, cmd: str) -> bool:
        """有现成技能就按步骤回放；回放不成就退回大脑那一套，不硬撑。"""
        try:
            from jd import skills

            sk = skills.match(cmd)
            if not sk:
                return False
            t0 = time.time()
            self._state("在想")
            if self.bar:
                self.bar.hint(f"按技能回放（{sk['status']}，第 {sk['ok'] + 1} 次）：{sk['title']}")
            self.log(f"[skill] 命中 {sk['id']} {sk['title']} score={sk['score']} 步骤 {len(sk['steps'])}")
            got = skills.run(sk, cmd)
            sec = time.time() - t0
            mark = skills.mark(sk["id"], got["ok"], sec)
            self.log(f"[skill] 回放 ok={got['ok']} {sec:.2f}s 状态 {mark.get('status')}")
            if got["ok"]:
                reply = f"按上次的做法做完了，用了 {sec:.1f} 秒。"
                self._state("在说")
                self._sub(reply)
                self.log(f"reply: {reply}")
                if self.voice:
                    self._speak(reply)
                self._state("在听")
                return True
            self.log(f"[skill] 回放失败在第 {got['failed_at']} 步，交给大脑重来")
            return False
        except Exception as exc:  # noqa: BLE001
            self.log(f"[err] 技能层异常，退回大脑 {type(exc).__name__}: {exc}")
            return False

    def _reply_out(self, msg: str) -> None:
        """不经过大脑的固定答复：出字幕、播报、回到待命。"""
        self._state("在说")
        self._sub(msg)
        self.log(f"reply: {msg}")
        if self.voice:
            self._speak(msg)
        self._state("在听")

    def _speak(self, text: str) -> None:
        if self.enrolling:                        # 录制中不播报，否则把自己的声音录进样本
            self.log(f"[say] 录制中跳过播报 {len(text)}字")
            return
        # 播报互斥：采集线程与对话线程都可能触发播报，不锁的话两路音频会叠在一起，
        # 听起来像「两个人在同时说话」。锁在这里，谁先拿到谁说完，另一句排队。
        if not self._say_lock.acquire(blocking=False):
            self.log(f"[say] 上一句还没播完，这句排队（{len(text)}字）")
            self._say_lock.acquire()
        try:
            t0 = time.time()
            pcm, sr = self.sp.say(text)
            if self.aec is not None:
                # 先把「将要播出去的声音」登记成参考流，AEC 才认得哪些回声该减
                try:
                    self.aec.start_playback(audio.resample_16k(pcm, sr))
                except Exception as exc:  # noqa: BLE001
                    self.log(f"[aec] 参考流没喂上 {type(exc).__name__}: {exc}")
            self.sp.play(pcm, sr)
            if self.aec is not None:
                self.aec.stop_playback()
            self.echo_until = time.time() + 0.6      # 播完再压一小段尾巴（AEC 已能挡大部分）
            self.log(f"[say] 播报完成 {time.time() - t0:.2f}s {len(text)}字 "
                     f"{'aec' if self.aec else 'no-aec'}")
        except Exception as exc:  # noqa: BLE001
            self.log(f"[err] 播报失败 {type(exc).__name__}: {exc}")
        finally:
            try:
                self._say_lock.release()
            except Exception:
                pass


def selftest(cfg: dict, bar=None, plain: bool = False) -> int:
    """不用麦克风：合成语句灌进同一条流水线。

    plain=True 时只注入一句不带唤醒词的话，验证免唤醒直通大脑。
    """
    desk = Desk(cfg, bar=bar, self_enroll=False)
    sp = desk.sp
    gap = np.zeros(int(16000 * 0.9), np.float32)
    if plain:
        pcm, sr = sp.say("你能干什么。")
        x = np.concatenate([audio.resample_16k(pcm, sr), gap])
        desk.log("[selftest] 免唤醒模式：只注入一句「你能干什么」，不带唤醒词")
    else:
        pcm1, sr1 = sp.say("嗨，贾维斯。")
        pcm2, sr2 = sp.say("现在几点。")
        x = np.concatenate([audio.resample_16k(pcm1, sr1), gap,
                            audio.resample_16k(pcm2, sr2), gap])
    desk.log(f"[selftest] 注入 {len(x)/16000:.2f}s 音频")
    for i in range(0, len(x), 160):
        desk.feed(x[i:i + 160])
        desk.expire()
    desk.flush()
    desk.log(f"[selftest] 结束，最终状态 {desk.state}")
    return 0


def enroll(cfg: dict, seconds: float = 12.0) -> int:
    """录声纹：自然说十几秒话，切成若干人声段算平均向量，存 ~/.jardesk/voiceprint.json。

    段数不够会自动补录一轮——注册要求至少 3 段像同一个人的声音（见 `voice.Voice.save`），
    只录到一两段就判失败，不给用户「录了等于没录」的假成功。
    """
    from jd.bar import Bar

    bar = Bar().start()
    try:
        vp = voice.Voice(cfg)
        sp = speech.Speech(cfg)
        vad = sp.vad()
        mic = audio.Mic(cfg.get("mic", "usb audio"), int(cfg.get("mic_rate", 48000)))
        if not mic.open():
            print("[enroll]", mic.status, flush=True)
            bar.state("出错")
            bar.subtitle(mic.status)
            return 2

        def cut(x: np.ndarray) -> list[np.ndarray]:
            return cut_speech(x, vad)          # 与状态条面板共用同一套切法

        segs: list[np.ndarray] = []
        for round_i, dur in enumerate((seconds, seconds * 0.8)):
            try:
                vad.reset()
            except Exception:
                pass
            bar.state("在听")
            bar.hint(f"第 {round_i + 1} 轮：请连着说 {int(dur)} 秒话，说几句完整的短句")
            print(f"[enroll] 第 {round_i + 1} 轮，录 {int(dur)}s，请自然地说几句话…", flush=True)
            raw: list[np.ndarray] = []
            t0 = time.time()
            while time.time() - t0 < dur:
                try:
                    b = mic.q.get(timeout=0.3)
                except Exception:
                    continue
                if b is not None and len(b):
                    raw.append(b)
            if raw:
                x = audio.resample_16k(np.concatenate(raw), int(cfg.get("mic_rate", 48000)))
                segs.extend(cut(x))
            print(f"[enroll] 本轮切出人声段，累计 {len(segs)} 段", flush=True)
            if len(segs) >= vp.CAND_MIN:
                break

        mic.close()
        if not segs:
            print("[enroll] 没收到能用的语音段（麦克风端点为 %s）" % cfg.get("mic"), flush=True)
            bar.state("出错")
            bar.subtitle("没收到语音，检查麦克风")
            time.sleep(3)
            return 2

        res = vp.save([vp.embed(s) for s in segs])
        print("[enroll]", res, flush=True)
        if res.get("ok"):
            bar.state("待命")
            bar.hint(f"声纹已录好（{res['segments']} 段，判定线 {res['threshold']}）")
            if welcome.pending(cfg):
                bar.state("在说")
                bar.subtitle(welcome.TEXT)
                print("[welcome] 第一次录好声纹，播欢迎语音…", flush=True)
                w = welcome.play_once(cfg, log=lambda s: print(s, flush=True))
                print(f"[welcome] {w}", flush=True)
                bar.state("待命")
            print("[enroll] 录好了。重启后对着它随便说一句，它会拿这句话确认是不是你；"
                  "没通过会自动作废，不会把你挡在外面。", flush=True)
            time.sleep(2.5)
            return 0
        bar.state("出错")
        bar.subtitle(res.get("error", "录入失败"))
        time.sleep(4)
        return 2
    finally:
        try:
            bar.close()
        except Exception:
            pass


def route_check() -> int:
    """离线验收：路由分类与工具子集预筛的纯函数断言。不连模型、不碰桌面，退出码 0/2。"""
    failures: list[str] = []

    def check(cond: bool, msg: str) -> None:
        if not cond:
            failures.append(msg)

    # 分类车道
    cases = [
        ("打开计算器", {"desktop_single"}, {"desktop_multi", "memory", "schedule", "system"}),
        ("打开浏览器，搜索今天天气，然后核对结果", {"desktop_multi"}, {"memory", "schedule"}),
        ("记住我叫张三", {"memory"}, {"desktop_single", "schedule", "system"}),
        ("明天早上九点提醒我开会", {"schedule"}, {"memory", "desktop_single"}),
        ("现在几点", {"system"}, {"desktop_single", "memory"}),
        ("今天天气怎么样", {"chat"}, {"desktop_single", "desktop_multi", "memory", "schedule", "system"}),
    ]
    for text, must, forbid in cases:
        cats = set(tools.classify(text))
        check(must <= cats, f"分类缺车道：{text} 得 {cats}，应含 {must}")
        check(not (cats & forbid), f"分类多车道：{text} 得 {cats}，不应含 {forbid}")

    # 工具子集：包含 / 排除
    def names(cats):
        return [t["function"]["name"] for t in tools.schemas_for(list(cats))]

    single_n = names(["desktop_single"])
    multi_n = names(["desktop_multi"])
    mem_n = names(["memory"])
    sched_n = names(["schedule"])
    chat_n = names(["chat"])
    check("control_desktop" in single_n and "desktop_task" not in single_n, "单步子集工具错配")
    check("desktop_task" in multi_n and "control_desktop" not in multi_n, "多步子集工具错配")
    check("remember" in mem_n and "forget" in mem_n and "control_desktop" not in mem_n, "记忆子集工具错配")
    check("add_schedule" in sched_n and "remember" not in sched_n, "日程子集工具错配")
    for n in ("remember", "forget", "add_schedule", "list_schedule", "system_status", "now"):
        check(n not in chat_n, f"闲聊子集不该带 {n}")
    check({"control_desktop", "desktop_task"} <= set(chat_n), "闲聊车道丢了桌面兜底工具")
    check({"note_cannot_do", "manage_abilities"} <= set(chat_n), "元工具被预筛挡掉")

    if failures:
        print("[route-check] 失败：", flush=True)
        for f in failures:
            print(f"  - {f}", flush=True)
        return 2
    print(f"[route-check] 通过：{len(cases)} 条分类用例 + 子集包含/排除断言全部命中", flush=True)
    return 0


def main(argv: list[str]) -> int:
    cfg = config.load()
    if "--route-check" in argv:
        return route_check()
    if "--enroll" in argv:
        return enroll(cfg)
    if "--selftest" in argv or "--selftest-plain" in argv:
        from jd.bar import Bar

        bar = Bar().start() if "--no-bar" not in argv else None
        rc = selftest(cfg, bar, plain="--selftest-plain" in argv)
        time.sleep(0.6)
        if bar:
            bar.close()
        return rc

    from jd.bar import Bar

    # 单实例锁：两个贾建国同时抢麦克风 = 两个声音一起说话，用户分不清谁在回。
    # 锁是进程级的，进程一退操作系统就放，不存在「上次没清干净」。
    from jd import single

    lock = single.Single()
    got, why = lock.acquire()
    if not got:
        print(f"[stop] {why}。要重开就先关掉那个：任务管理器里结束 pythonw.exe（命令行含 jd.main）", flush=True)
        try:
            (config.HOME / f"desk-{time.strftime('%Y%m%d')}.log").open("a", encoding="utf-8").write(
                f"{time.strftime('%H:%M:%S')} [stop] {why}，本次启动放弃\n")
        except Exception:
            pass
        return 3

    bar = Bar().start() if "--no-bar" not in argv else None
    desk = Desk(cfg, bar=bar, speak="--voice" in argv)
    (config.HOME / "paused").unlink(missing_ok=True)      # 启动时先恢复聆听
    mic = audio.Mic(cfg.get("mic", "usb audio"), int(cfg.get("mic_rate", 48000)))
    if not mic.open():
        desk.log(f"[err] {mic.status}")
        if bar:
            bar.state("出错")
            bar.subtitle(mic.status)
        return 2
    desk.log(f"[mic] {mic.status} dev={mic.device}")
    if bar:
        bar.hint(desk._hint_text())
    try:
        last = time.time()
        last_remind = time.time()
        while True:
            if bar and bar.closed:            # 点了状态条标题栏的 ❌ → 整个程序退出
                desk.log("[stop] 状态条已关闭，程序退出")
                break
            try:
                block = mic.q.get(timeout=0.5)
            except Exception:
                block = None
            desk.feed(block)
            desk.expire()
            if bar:                                    # 状态条上的「暂停 / 认人」
                while True:
                    try:
                        kind, _val = bar.actions.get_nowait()
                    except queue.Empty:
                        break
                    if kind == "pause":
                        desk.toggle_pause()
                    elif kind == "voice":
                        desk._voice_info_push()        # 点「认人」：把状态推给面板，面板自己开
                    elif kind == "voice_action":
                        desk._voice_action(str(_val))
            if time.time() - last_remind > 30:          # 日程到期提醒
                desk.remind()
                last_remind = time.time()
            if time.time() - last > 15:
                desk.log(f"[alive] peak {mic.peak:.3f} state {desk.state}")
                mic.peak = 0.0
                last = time.time()
    except KeyboardInterrupt:
        desk.log("[stop] 用户中断")
    finally:
        try:
            bar and bar.close()
        except Exception:
            pass
        try:
            mic.close()
        except Exception:
            pass
        try:
            lock.release()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
