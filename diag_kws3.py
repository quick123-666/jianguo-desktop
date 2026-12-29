"""KWS 三次诊断：用包内正确的 keywords.txt（你好军哥等）配 0-6.wav。"""
from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jd import audio, config, speech  # noqa: E402


def read_wav(p: Path):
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
    out = []

    def log(s):
        print(s, flush=True)
        out.append(s)

    s = sherpa_onnx.KeywordSpotter(
        tokens=str(d / "tokens.txt"),
        encoder=str(d / "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        decoder=str(d / "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        joiner=str(d / "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        num_threads=1, keywords_file=str(d / "keywords.txt"),
        keywords_score=1.0, keywords_threshold=0.25,
        num_trailing_blanks=1, provider="cpu")

    for n in range(7):
        p = d / "test_wavs" / f"{n}.wav"
        if not p.exists():
            continue
        x = read_wav(p)
        st = s.create_stream()
        hits = []
        for i in range(0, len(x), 512):
            st.accept_waveform(16000, x[i:i + 512])
            while s.is_ready(st):
                s.decode_stream(st)
                r = s.get_result(st)
                if r:
                    hits.append(r)
                    s.reset_stream(st)
        log(f"{n}.wav ({len(x)/16000:.2f}s) -> {hits}")

    logfile = Path(cfg["log_dir"]) / "diag-kws3.log"
    logfile.write_text("\n".join(out), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
