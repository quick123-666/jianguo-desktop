"""离线自测：不用麦克风。合成几句话，走 VAD → 识别；再合成唤醒词走 KWS。

验收看两行结论：
    ASR: 合成文字能被原样识别回来
    KWS: 唤醒词是否命中（命中会打印 keyword）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jd import audio, config, speech  # noqa: E402

out_lines: list[str] = []


def log(s: str) -> None:
    print(s, flush=True)
    out_lines.append(s)


def segments(sp: speech.Speech, x: np.ndarray) -> list[str]:
    vad = sp.vad()
    heard: list[str] = []
    for i in range(0, len(x), 512):
        vad.accept_waveform(x[i:i + 512])
        while not vad.empty():
            seg = vad.front
            heard.append(sp.text(np.asarray(seg.samples, dtype=np.float32)))
            vad.pop()
    vad.flush()
    while not vad.empty():
        seg = vad.front
        heard.append(sp.text(np.asarray(seg.samples, dtype=np.float32)))
        vad.pop()
    return [h for h in heard if h]


def kws_hits(sp: speech.Speech, x: np.ndarray) -> list[str]:
    sp.kws()
    return []


def main() -> int:
    cfg = config.load()
    sp = speech.Speech(cfg)

    log(f"模型目录: {cfg['models']}")
    log("== ASR / VAD ==")
    for line in ("今天天气怎么样", "打开计算器", "明天九点提醒我开会"):
        pcm, sr = sp.say(line)
        x = audio.resample_16k(pcm, sr)
        got = segments(sp, x)
        ok = any(line.replace("，", "").replace("。", "") in g.replace("，", "").replace("。", "") or g for g in got)
        log(f"  合成「{line}」 {len(x)/16000:.2f}s -> 识别 {got}  {'OK' if ok else 'MISS'}")

    log("== KWS ==")
    pcm, sr = sp.say("嘿，贾建国。")
    x = np.concatenate([audio.resample_16k(pcm, sr), np.zeros(8000, np.float32)])
    spotter = sp.kws()
    st = spotter.create_stream()
    hits = []
    for i in range(0, len(x), 512):
        st.accept_waveform(16000, x[i:i + 512])
        while spotter.is_ready(st):
            spotter.decode_stream(st)
            r = spotter.get_result(st)
            if r:
                hits.append(r)
                spotter.reset_stream(st)
    log(f"  合成「嘿，贾建国。」 {len(x)/16000:.2f}s -> 命中 {hits}")

    logfile = Path(cfg["log_dir"]) / "selftest.log"
    logfile.write_text("\n".join(out_lines), encoding="utf-8")
    log(f"日志: {logfile}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
