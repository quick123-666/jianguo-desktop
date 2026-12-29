"""首次声纹认证录制完成后的欢迎语音。

设置（``~/.jardesk/config.json``）：
    welcome_after_enroll  true   首次认证录制完成后播不播欢迎语音
    welcome_audio         ""     自定义欢迎语音路径（16-bit PCM wav）；空 = 项目自带 ``welcome/欢迎.wav``

只播一次：播完把播放过的那个音频文件从磁盘删掉，并在 ``~/.jardesk/welcome.json``
落一条已播记录（就算文件被重新放回来，也不再播第二次）。
"""
from __future__ import annotations

import json
import time
import wave
from pathlib import Path

import numpy as np

from jd import config

# 与 welcome/欢迎.wav 的合成文稿一致（状态条字幕用）
TEXT = ("你好，我是贾建国。声音录好了，从这一刻起，我认得你了。"
        "以后直接开口就行——问时间、记事情、开程序，都交给我。"
        "欢迎使用贾建国项目，很高兴认识你。")

BUNDLED = Path(__file__).resolve().parent.parent / "welcome" / "欢迎.wav"


def marker(home: Path | None = None) -> Path:
    return Path(home if home is not None else config.HOME) / "welcome.json"


def resolve(cfg: dict) -> Path:
    raw = str(cfg.get("welcome_audio") or "").strip()
    return Path(raw).expanduser() if raw else BUNDLED


def pending(cfg: dict, home: Path | None = None) -> Path | None:
    """该播就返回音频路径；设置关了 / 播过了 / 文件不在 → None。"""
    if not cfg.get("welcome_after_enroll", True):
        return None
    if marker(home).exists():
        return None
    p = resolve(cfg)
    return p if p.is_file() else None


def _play_wav(path: Path) -> None:
    import sounddevice as sd

    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"只支持 16-bit PCM wav：{path.name}")
        sr, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        raw = w.readframes(n)
    pcm = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1)
    sd.play(pcm, sr)
    sd.wait()


def play_once(cfg: dict, home: Path | None = None, log=print, play=None) -> dict:
    """播一次欢迎语音；播完删除这份音频文件并落「已播」标记。

    ``play`` 可注入（测试用，默认走 sounddevice 放 wav）。
    返回 ``{"played", "reason", "file", "deleted", "marked"}``。
    """
    if not cfg.get("welcome_after_enroll", True):
        return {"played": False, "reason": "welcome_after_enroll=false（设置关了）",
                "file": "", "deleted": False, "marked": False}
    if marker(home).exists():
        return {"played": False, "reason": "已经播过（welcome.json 在）",
                "file": "", "deleted": False, "marked": False}
    p = resolve(cfg)
    if not p.is_file():
        return {"played": False, "reason": f"欢迎音频不存在：{p}",
                "file": str(p), "deleted": False, "marked": False}

    try:
        (play or _play_wav)(p)
    except Exception as exc:  # noqa: BLE001
        msg = f"播放失败 {type(exc).__name__}: {exc}"
        try:
            log(f"[welcome] {msg}")
        except Exception:
            pass
        return {"played": False, "reason": msg, "file": str(p), "deleted": False, "marked": False}

    deleted, derr = False, ""
    try:
        p.unlink()
        deleted = True
    except Exception as exc:  # noqa: BLE001
        derr = f"音频文件删不掉 {type(exc).__name__}: {exc}"

    marked, merr = False, ""
    try:
        m = marker(home)
        m.parent.mkdir(parents=True, exist_ok=True)
        m.write_text(json.dumps({
            "played_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "file": str(p),
            "deleted": deleted,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        marked = True
    except Exception as exc:  # noqa: BLE001
        merr = f"标记写失败 {type(exc).__name__}: {exc}"

    note = "；".join(x for x in (derr, merr) if x)
    out = {"played": True, "reason": "", "file": str(p), "deleted": deleted, "marked": marked}
    if note:
        out["note"] = note
    return out
