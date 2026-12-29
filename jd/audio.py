"""麦克风采集：显式选端点，48k 采、抽成 16k，给后面的 VAD / 唤醒 / 识别用。

本机踩过两个坑，写死在这里：
1. 系统默认输入端点（设备 1，板载）没有信号（峰值 3e-5），真麦是 USB AUDIO；
2. WASAPI 端点只接受 48k（16k 报 Invalid sample rate -9997），所以一律按 48k 打开再降采样。
"""
from __future__ import annotations

import queue
import threading

import numpy as np
import sounddevice as sd
from scipy.signal import firwin

SR = 16000
DEV_SR = 48000
DECIM = DEV_SR // SR          # 3
FRAME = 160                   # 10 ms @16k


def pick_input(prefer: str = "usb audio") -> int | None:
    """名字含 prefer 的输入端点，优先 WASAPI(2) → DirectSound(1) → MME(0)。"""
    want = (prefer or "").lower().strip()
    cands = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] < 1:
            continue
        if want and want not in d["name"].lower():
            continue
        rank = {2: 0, 1: 1, 0: 2}.get(d["hostapi"], 3)
        cands.append((rank, i, d["name"]))
    if cands:
        return sorted(cands)[0][1]
    fallback = sd.default.device[0]
    return fallback if fallback is not None and fallback >= 0 else None


class Mic:
    """一路采集线程：回调里只做降采样和入队，重活留给消费方。"""

    def __init__(self, prefer: str = "usb audio", rate: int = DEV_SR):
        self.prefer = prefer
        self.rate = rate
        self.device: int | None = None
        self.q: queue.Queue[np.ndarray] = queue.Queue(maxsize=200)
        self.peak = 0.0
        self.status = ""
        self._stream: sd.InputStream | None = None
        self._b = firwin(64, 7200, fs=rate)          # 抗混叠，7.2 kHz 以上切掉
        self._zi = np.zeros(len(self._b) - 1, np.float32)
        self._lock = threading.Lock()

    def open(self) -> bool:
        self.device = pick_input(self.prefer)
        if self.device is None:
            self.status = "没有可用输入设备"
            return False
        info = sd.query_devices(self.device)
        self._stream = sd.InputStream(
            samplerate=self.rate, blocksize=int(self.rate // 100), channels=1,
            dtype="float32", device=self.device, callback=self._cb,
        )
        self._stream.start()
        self.status = f"{info['name']} (api={info['hostapi']})"
        return True

    def _cb(self, indata, frames, t, status):  # noqa: ANN001
        with self._lock:
            x = indata[:, 0].astype(np.float32)
            filtered, self._zi = _filt(self._b, x, self._zi)
            down = filtered[::DECIM]
            self.peak = max(self.peak, float(np.abs(x).max()) if len(x) else 0.0)
            if status:
                self.status = str(status)
        try:
            self.q.put_nowait(down.astype(np.float32))
        except queue.Full:
            pass

    def close(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None


def _filt(b, x, zi):
    from scipy.signal import lfilter

    y, zo = lfilter(b, 1.0, x, zi=zi)
    return y.astype(np.float32), zo


def resample_16k(x: np.ndarray, sr: int) -> np.ndarray:
    """把任意采样率的一整段音频转成 16k（离线用，不进实时链路）。"""
    if sr == SR:
        return x.astype(np.float32)
    from scipy.signal import resample_poly

    g = np.gcd(int(sr), SR)
    return resample_poly(x, SR // g, int(sr) // g).astype(np.float32)
