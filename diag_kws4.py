"""KWS 四次诊断：检查 API 签名，并换 fp32 / epoch-99 模型再试。"""
from __future__ import annotations

import inspect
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

    try:
        log("sherpa_onnx 版本: " + str(sherpa_onnx.__version__))
    except Exception:
        pass
    try:
        sig = inspect.signature(sherpa_onnx.KeywordSpotter.__init__)
        log("KeywordSpotter 签名: " + str(sig))
    except Exception as exc:
        log(f"签名读取失败: {exc}")

    x = read_wav(d / "test_wavs" / "0.wav")

    def attempt(tag, enc, dec, join, score, thr, kw_name="keywords.txt"):
        try:
            s = sherpa_onnx.KeywordSpotter(
                tokens=str(d / "tokens.txt"), encoder=str(d / enc), decoder=str(d / dec),
                joiner=str(d / join), num_threads=1, keywords_file=str(d / kw_name),
                keywords_score=score, keywords_threshold=thr, num_trailing_blanks=1, provider="cpu")
        except Exception as exc:
            log(f"{tag}: 构造失败 {type(exc).__name__}: {exc}")
            return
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
        log(f"{tag}: {hits}")

    e12, e99 = "epoch-12-avg-2-chunk-16-left-64", "epoch-99-avg-1-chunk-16-left-64"
    attempt("int8/e12/1.0-0.25", f"encoder-{e12}.int8.onnx", f"decoder-{e12}.int8.onnx", f"joiner-{e12}.int8.onnx", 1.0, 0.25)
    attempt("fp32/e12/1.0-0.25", f"encoder-{e12}.onnx", f"decoder-{e12}.onnx", f"joiner-{e12}.onnx", 1.0, 0.25)
    attempt("fp32/e99/1.0-0.25", f"encoder-{e99}.onnx", f"decoder-{e99}.onnx", f"joiner-{e99}.onnx", 1.0, 0.25)
    attempt("fp32/e99/3.0-0.05", f"encoder-{e99}.onnx", f"decoder-{e99}.onnx", f"joiner-{e99}.onnx", 3.0, 0.05)

    logfile = Path(cfg["log_dir"]) / "diag-kws4.log"
    logfile.write_text("\n".join(out), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
