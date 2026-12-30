from __future__ import annotations
import numpy as np
from jd import speech

class AcousticWake:
    def __init__(self, sp: speech.Speech):
        self.sp = sp
        self.spotter = sp.kws()
        self.stream = self.spotter.create_stream()
        self.enabled = True

    def feed(self, frame: np.ndarray) -> str:
        if not self.enabled:
            return ""
        try:
            arr = np.asarray(frame, dtype=np.float32)
            self.stream.accept_waveform(speech.SR, arr)
            while self.spotter.is_ready(self.stream):
                self.spotter.decode_stream(self.stream)
                r = self.spotter.get_result(self.stream)
                if r:
                    self.spotter.reset_stream(self.stream)
                    return str(r)
            return ""
        except Exception:
            self.enabled = False
            return ""

    def reset(self) -> None:
        if self.enabled:
            try:
                self.stream = self.spotter.create_stream()
            except Exception:
                self.enabled = False
