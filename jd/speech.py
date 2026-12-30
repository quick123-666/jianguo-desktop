"""离线语音模型：唤醒（KWS）、端点检测（VAD）、识别（SenseVoice）、合成（Kokoro）。

模型文件与已装好的 Jarvis 共用同一份，不再下载第二遍：
    %LOCALAPPDATA%\\Jarvis\\models
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

import numpy as np
import sherpa_onnx

SR = 16000

KWS_DIRNAME = "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
ASR_DIRNAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"
TTS_DIRNAME = "kokoro-multi-lang-v1_1"

# 唤醒词：sherpa 中文 KWS 要带声调的拼音串。末尾 [score, threshold] 可按关键词微调。
KEYWORDS = [
    "h āi j iǎ j iàn g uó :2.0 #0.25 @嗨贾建国",
    "h ēi j iǎ j iàn g uó :2.0 #0.25 @嘿贾建国",
    "j iǎ j iàn g uó :1.5 #0.3 @贾建国",
    "h āi j iǎ w éi s ī :2.0 #0.25 @嗨贾维斯",
    "h ēi j iǎ w éi s ī :2.0 #0.25 @嘿贾维斯",
    "j iǎ w éi s ī :1.5 #0.3 @贾维斯",
]

TAG = re.compile(r"<\|[^|]*\|>")

# SenseVoice 对短中文应用名的常见误听：按整词优先替换，再兜底单字误听。
ASR_FIXES = (
    ("肉包浏览器", "豆包浏览器"),
    ("肉包电脑", "豆包电脑"),
    ("斗包浏览器", "豆包浏览器"),
    ("都包浏览器", "豆包浏览器"),
    ("逗包浏览器", "豆包浏览器"),
    ("豆宝浏览器", "豆包浏览器"),
    ("肉包", "豆包"),
    ("斗包", "豆包"),
    ("都包", "豆包"),
    ("逗包", "豆包"),
    ("豆宝", "豆包"),
)


def fix_text(text: str) -> str:
    out = (text or "").strip()
    for wrong, right in ASR_FIXES:
        out = out.replace(wrong, right)
    return out


class Speech:
    def __init__(self, cfg: dict):
        self.root = Path(cfg["models"])
        self.kws_score = float(cfg.get("kws_score", 1.5))
        self.kws_threshold = float(cfg.get("kws_threshold", 0.25))
        self.vad_threshold = float(cfg.get("vad_threshold", 0.5))
        self.vad_min_silence = float(cfg.get("vad_min_silence", 0.45))
        self.sid = int(cfg.get("tts_sid", 65))       # 音色：65=基频 154Hz（贴近介绍旁白 155Hz）；62=低沉男声 104Hz
        self.speed = float(cfg.get("tts_speed", 1.0))
        self._kws = None
        self._vad = None
        self._asr = None
        self._tts = None

    # -- 唤醒 ---------------------------------------------------------
    def kws(self):
        if self._kws is None:
            d = self.root / KWS_DIRNAME
            kw_file = Path(tempfile.gettempdir()) / "jardesk-keywords.txt"
            kw_file.write_text("\n".join(KEYWORDS) + "\n", encoding="utf-8")
            self._kws = sherpa_onnx.KeywordSpotter(
                tokens=str(d / "tokens.txt"),
                encoder=str(d / f"encoder-epoch-13-avg-2-chunk-16-left-64.int8.onnx"),
                decoder=str(d / f"decoder-epoch-13-avg-2-chunk-16-left-64.onnx"),
                joiner=str(d / f"joiner-epoch-13-avg-2-chunk-16-left-64.int8.onnx"),
                num_threads=1, keywords_file=str(kw_file),
                keywords_score=self.kws_score, keywords_threshold=self.kws_threshold,
                num_trailing_blanks=1, provider="cpu",
            )
        return self._kws

    # -- 端点检测 -----------------------------------------------------
    def vad(self):
        if self._vad is None:
            cfg = sherpa_onnx.VadModelConfig()
            cfg.silero_vad.model = str(self.root / "silero_vad.onnx")
            cfg.silero_vad.threshold = self.vad_threshold
            cfg.silero_vad.min_silence_duration = self.vad_min_silence
            cfg.silero_vad.min_speech_duration = 0.15
            cfg.silero_vad.window_size = 512
            cfg.silero_vad.max_speech_duration = 12.0
            cfg.sample_rate = SR
            self._vad = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=60)
        return self._vad

    # -- 识别 ---------------------------------------------------------
    def asr(self):
        if self._asr is None:
            d = self.root / ASR_DIRNAME
            self._asr = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(d / "model.int8.onnx"), tokens=str(d / "tokens.txt"),
                num_threads=2, use_itn=True, language="auto",
            )
        return self._asr

    def text(self, samples: np.ndarray) -> str:
        if len(samples) < SR // 5:
            return ""
        rec = self.asr()
        st = rec.create_stream()
        st.accept_waveform(SR, samples.astype(np.float32))
        rec.decode_stream(st)
        return fix_text(TAG.sub("", st.result.text).strip())

    # -- 合成 ---------------------------------------------------------
    def tts(self):
        if self._tts is None:
            d = self.root / TTS_DIRNAME
            cfg = sherpa_onnx.OfflineTtsConfig(
                model=sherpa_onnx.OfflineTtsModelConfig(
                    kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                        model=str(d / "model.onnx"), voices=str(d / "voices.bin"),
                        tokens=str(d / "tokens.txt"), data_dir=str(d / "espeak-ng-data"),
                        dict_dir=str(d / "dict"),
                        lexicon=f"{d / 'lexicon-us-en.txt'},{d / 'lexicon-zh.txt'}"),
                    num_threads=2),
                rule_fsts=f"{d / 'date-zh.fst'},{d / 'phone-zh.fst'},{d / 'number-zh.fst'}",
            )
            self._tts = sherpa_onnx.OfflineTts(cfg)
        return self._tts

    def say(self, text: str) -> tuple[np.ndarray, int]:
        a = self.tts().generate(text, sid=self.sid, speed=self.speed)
        return np.asarray(a.samples, dtype=np.float32), a.sample_rate

    def play(self, pcm: np.ndarray, sr: int) -> None:
        import sounddevice as sd

        sd.play(pcm, sr)
        sd.wait()
