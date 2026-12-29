"""KWS 二次诊断：确认是模型/词表不配套，还是喂数据的方式不对。

四组对照全用官方 test_wavs/0.wav + 官方关键词，避免合成音干扰。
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


def read_wav(p: Path):
    with wave.open(str(p)) as w:
        sr, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        raw = w.readframes(n)
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch)[:, 0]
    return audio.resample_16k(a, sr), sr


def main() -> int:
    cfg = config.load()
    sp = speech.Speech(cfg)
    d = sp.root / speech.KWS_DIRNAME

    log("== 包内文件 ==")
    for f in sorted(d.iterdir()):
        if f.is_file():
            log(f"  {f.name}  {f.stat().st_size}")
    tok = d / "tokens.txt"
    rows = tok.read_text(encoding="utf-8", errors="replace").splitlines()
    log(f"tokens.txt 行数 = {len(rows)}；前 3 行 = {rows[:3]}")

    x, sr = read_wav(d / "test_wavs" / "0.wav")
    log(f"0.wav 原始 sr={sr} -> {len(x)/16000:.2f}s")

    def try_cfg(trailing: int, chunk: int, whole: bool):
        kw = d / "test_wavs" / "test_keywords.txt"
        s = sherpa_onnx.KeywordSpotter(
            tokens=str(tok),
            encoder=str(d / "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
            decoder=str(d / "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
            joiner=str(d / "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
            num_threads=1, keywords_file=str(kw),
            keywords_score=1.0, keywords_threshold=0.15,
            num_trailing_blanks=trailing, provider="cpu")
        st = s.create_stream()
        hits = []
        if whole:
            st.accept_waveform(16000, x)
            while s.is_ready(st):
                s.decode_stream(st)
                r = s.get_result(st)
                if r:
                    hits.append(r)
                    s.reset_stream(st)
        else:
            for i in range(0, len(x), chunk):
                st.accept_waveform(16000, x[i:i + chunk])
                while s.is_ready(st):
                    s.decode_stream(st)
                    r = s.get_result(st)
                    if r:
                        hits.append(r)
                        s.reset_stream(st)
        log(f"  trailing={trailing} chunk={chunk}{' 整段' if whole else ''} -> {hits}")

    log("== 对照：喂数据方式 / trailing blanks ==")
    try_cfg(1, 512, False)
    try_cfg(1, 1600, False)
    try_cfg(0, 1600, False)
    try_cfg(2, 1600, False)
    try_cfg(1, 0, True)

    log("== spotter 属性 ==")
    s = sp.kws()
    log(f"  {[a for a in dir(s) if not a.startswith('_')]}")

    logfile = Path(cfg["log_dir"]) / "diag-kws2.log"
    logfile.write_text("\n".join(lines), encoding="utf-8")
    log(f"日志: {logfile}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
