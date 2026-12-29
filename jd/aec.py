"""回声消除：把自己的播报声从麦克风里减掉，这样播报期间用户也能插话。

用的不是自己写的滤波，是 WebRTC 的 AEC3（`livekit-rtc` 的轮子里带，Windows 也能跑）：
- 扬声器信号（reference / reverse stream）按帧喂进去，APM 自己估延迟、自适应抵消；
- 麦克风信号（capture stream）过同一模块，出来的就是「减掉自己声音」的近端音频。

原版 `GDDXX-Jarvis/jarvis/aec.py` 用的是同一个 APM，但它那边一次性把整段参考 concat 后喂完，
时间轴提前了整段时长，抵消效果靠运气。这里改成**按实时节奏喂**（10 ms 一帧，跟着播报走），
外加一个离线成对推进的 `run_pair()` 专供自测——自测要的是可重复，实时链路要的是对齐。
"""
from __future__ import annotations

import collections
import threading
import time

import numpy as np

SR = 16000
HOP = 160           # WebRTC APM 只吃 10 ms 帧


def _frame(x: np.ndarray):
    from livekit import rtc

    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    return rtc.AudioFrame(pcm.tobytes(), SR, 1, HOP)


def _pcm(fr) -> np.ndarray:
    return np.frombuffer(bytes(fr.data), np.int16).astype(np.float32) / 32767.0


class Echo:
    """一路 AEC。`start_playback()` 播报前调，`capture()` 采集侧每块调。"""

    def __init__(self, delay_ms: int = 40, noise_suppression: bool = False):
        from livekit import rtc

        self.enabled = True
        self.apm = rtc.AudioProcessingModule(
            echo_cancellation=True,
            noise_suppression=noise_suppression,   # 默认关：降噪会吃掉识别要用的弱音节
            high_pass_filter=True,
            auto_gain_control=False,
        )
        self.apm.set_stream_delay_ms(int(delay_ms))
        self._mic = np.zeros(0, np.float32)
        self._ref = collections.deque()      # 待喂的参考帧（实时线程消费）
        self._lock = threading.Lock()
        self._th: threading.Thread | None = None
        self._stop = threading.Event()
        self.ref_frames = 0
        self.mic_frames = 0
        self.last_ref_at = 0.0

    # -- 实时链路 -----------------------------------------------------
    def start_playback(self, ref16: np.ndarray, lead_ms: int = 30) -> None:
        """播报前调：把要播的 16k 音频登记为参考流，后台按 10 ms 节奏喂给 APM。

        lead_ms 是留给「sd.play 真正出声」的提前量——参考流不能比扬声器早太多，
        否则 APM 估出来的延迟是错的。
        """
        if not self.enabled:
            return
        self.stop_playback()
        ref16 = np.asarray(ref16, np.float32)
        with self._lock:
            self._ref.clear()
            for i in range(0, len(ref16) - HOP + 1, HOP):
                self._ref.append(ref16[i:i + HOP])
        self._stop.clear()
        self._th = threading.Thread(target=self._pump, args=(lead_ms,), daemon=True)
        self._th.start()

    def _pump(self, lead_ms: int) -> None:
        time.sleep(max(0, lead_ms) / 1000.0)
        next_at = time.perf_counter()
        while not self._stop.is_set():
            with self._lock:
                if not self._ref:
                    break
                f = self._ref.popleft()
            try:
                self.apm.process_reverse_stream(_frame(f))
                self.ref_frames += 1
                self.last_ref_at = time.time()
            except Exception:
                break
            next_at += HOP / SR
            delay = next_at - time.perf_counter()
            if delay > 0:
                time.sleep(delay)

    def stop_playback(self, wait: float = 1.0) -> None:
        self._stop.set()
        th = self._th
        if th is not None and th.is_alive():
            th.join(timeout=wait)
        self._th = None

    def capture(self, x16: np.ndarray) -> np.ndarray:
        """麦克风 16k 进来，减掉自己声音后出去（可能短几毫秒，调用方自己攒）。"""
        if not self.enabled or x16 is None or len(x16) == 0:
            return np.asarray(x16, np.float32)
        self._mic = np.concatenate([self._mic, np.asarray(x16, np.float32)])
        out = []
        while len(self._mic) >= HOP:
            f = self._mic[:HOP]
            self._mic = self._mic[HOP:]
            fr = _frame(f)
            try:
                self.apm.process_stream(fr)
                self.mic_frames += 1
                out.append(_pcm(fr))
            except Exception:
                out.append(f)
        return np.concatenate(out) if out else np.zeros(0, np.float32)

    # -- 离线自测 -----------------------------------------------------
    def run_pair(self, ref16: np.ndarray, mic16: np.ndarray) -> np.ndarray:
        """成对推进：每条麦克风帧之前先喂同位置的参考帧，保持时间轴对齐。

        这条路径专供 `_test_aec.py` 用——它能给出可重复的 ERLE 数字；
        实时链路（start_playback + capture）走的是线程版，两者共用同一个 APM 模块。
        """
        ref16 = np.asarray(ref16, np.float32)
        mic16 = np.asarray(mic16, np.float32)
        n = min(len(ref16), len(mic16)) // HOP
        out = []
        for i in range(n):
            try:
                self.apm.process_reverse_stream(_frame(ref16[i * HOP:(i + 1) * HOP]))
                fr = _frame(mic16[i * HOP:(i + 1) * HOP])
                self.apm.process_stream(fr)
                out.append(_pcm(fr))
            except Exception:
                out.append(mic16[i * HOP:(i + 1) * HOP])
        return np.concatenate(out) if out else np.zeros(0, np.float32)

    def tail(self, mic16: np.ndarray) -> np.ndarray:
        """只推麦克风（没有参考在播时用）：让 APM 内部滤波继续收敛，不做抵消假设。"""
        return self.capture(mic16)

    def stats(self) -> dict:
        return {"enabled": self.enabled, "ref_frames": self.ref_frames, "mic_frames": self.mic_frames,
                "playing": bool(self._th and self._th.is_alive()),
                "ref_since": round(time.time() - self.last_ref_at, 1) if self.last_ref_at else None}
