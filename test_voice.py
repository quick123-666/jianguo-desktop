"""声纹模型自测：加载 CAM++ 中文模型，用 TTS 合成两段同音色音频算余弦相似度。

同音色应显著高（>0.7），叠加白噪声后仍应偏高；这验证声纹判定链路可用。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import sherpa_onnx as so

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jd import audio, config, speech  # noqa: E402

MODEL = Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / "models" / "speaker-campplus-zh" \
    / "3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx"


def embed(ex, samples: np.ndarray) -> np.ndarray:
    s = ex.create_stream()
    s.accept_waveform(16000, samples.astype(np.float32))
    s.input_finished()
    return np.asarray(ex.compute(s), dtype=np.float32)


def cos(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    return float(np.dot(a, b) / (na * nb)) if na and nb else 0.0


cfg = so.SpeakerEmbeddingExtractorConfig(model=str(MODEL), num_threads=2, provider="cpu")
ex = so.SpeakerEmbeddingExtractor(cfg)
print("模型就绪:", ex.is_ready, "维度:", ex.dim, "文件存在:", MODEL.exists())

sp = speech.Speech(config.load())
pcm1, sr1 = sp.say("今天天气怎么样，我想出去走走。")
pcm2, sr2 = sp.say("明天九点提醒我开会，别忘了带材料。")
a = audio.resample_16k(pcm1, sr1)
b = audio.resample_16k(pcm2, sr2)
ea, eb = embed(ex, a), embed(ex, b)
print(f"同音色不同内容 余弦 {cos(ea, eb):.3f}")

rng = np.random.default_rng(7)
noisy = b + rng.normal(0, 0.01, len(b)).astype(np.float32)
print(f"同音色加噪声   余弦 {cos(ea, embed(ex, noisy)):.3f}")

other, osr = sp.say("这是一段完全不同的说话内容，用来说明文本本身不影响声纹。")
eo = embed(ex, audio.resample_16k(other, osr))
print(f"同音色第三种   余弦 {cos(ea, eo):.3f}")
print("无声输入       余弦", round(cos(ea, embed(ex, np.zeros(16000, np.float32))), 3))
