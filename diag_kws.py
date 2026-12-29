"""KWS 诊断：判断「合成音不命中」是模型问题还是合成音问题。

三步：① 官方测试音频（自带关键词）能不能命中；② 项目关键词换多组阈值；③ 换 TTS 音色。
"""
from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jd import audio, config, speech  # noqa: E402

lines: list[str] = []


def log(s: str) -> None:
    print(s, flush=True)
    lines.append(s)


def spotter(sp: speech.Speech, kw_file: Path, score: float, thr: float):
    d = sp.root / speech.KWS_DIRNAME
    return sherpa_onnx.KeywordSpotter(
        tokens=str(d / "tokens.txt"),
        encoder=str(d / "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        decoder=str(d / "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        joiner=str(d / "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        num_threads=1, keywords_file=str(kw_file),
        keywords_score=score, keywords_threshold=thr, num_trailing_blanks=1, provider="cpu")


def run(sp_obj, x: np.ndarray) -> list[str]:
    st = sp_obj.create_stream()
    hits = []
    for i in range(0, len(x), 512):
        st.accept_waveform(16000, x[i:i + 512])
        while sp_obj.is_ready(st):
            sp_obj.decode_stream(st)
            r = sp_obj.get_result(st)
            if r:
                hits.append(r)
                sp_obj.reset_stream(st)
    return hits


def read_wav(p: Path) -> np.ndarray:
    with wave.open(str(p)) as w:
        sr, ch = w.getframerate(), w.getnchannels()
        raw = w.readframes(w.getnframes())
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch)[:, 0]
    return audio.resample_16k(a, sr)


def main() -> int:
    cfg = config.load()
    sp = speech.Speech(cfg)
    d = sp.root / speech.KWS_DIRNAME
    kf = d / "test_wavs" / "test_keywords.txt"

    log("== 1) 官方测试音频 ==")
    log(f"关键词文件存在: {kf.exists()}")
    if kf.exists():
        log("关键词: " + kf.read_text(encoding="utf-8").strip().replace("\n", " | "))
        sp_official = spotter(sp, kf, 1.0, 0.15)
        for name in ("0.wav", "1.wav", "2.wav"):
            p = d / "test_wavs" / name
            if p.exists():
                log(f"  {name} -> {run(sp_official, read_wav(p))}")

    log("== 2) 项目关键词 × 多组阈值（合成「嗨，贾维斯」） ==")
    kw = Path(cfg["log_dir"]) / "diag-keywords.txt"
    kw.write_text("\n".join(speech.KEYWORDS) + "\n", encoding="utf-8")
    pcm, sr = sp.say("嗨，贾维斯。")
    x = audio.resample_16k(pcm, sr)
    log(f"  合成音频 {len(x)/16000:.2f}s, tts sr={sr}")
    for score, thr in ((1.5, 0.25), (1.0, 0.15), (0.6, 0.10), (2.0, 0.05)):
        s = spotter(sp, kw, score, thr)
        log(f"  score={score} thr={thr} -> {run(s, x)}")

    log("== 3) 换音色 / 换说法 ==")
    tts = sp.tts()
    log(f"可用音色数: {tts.num_speakers}")
    s = spotter(sp, kw, 1.0, 0.15)
    for sid in range(min(tts.num_speakers, 4)):
        for phrase in ("嗨，贾维斯。", "贾维斯。"):
            a = tts.generate(phrase, sid=sid, speed=1.0)
            xx = audio.resample_16k(np.asarray(a.samples, dtype=np.float32), a.sample_rate)
            log(f"  sid={sid} 「{phrase}」 -> {run(s, xx)}")

    logfile = Path(cfg["log_dir"]) / "diag-kws.log"
    logfile.write_text("\n".join(lines), encoding="utf-8")
    log(f"日志: {logfile}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
