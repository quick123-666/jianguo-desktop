"""声纹：只认注册过的声音。

注册：`python -m jd.main --enroll`（双击 `录声纹.bat`，录十几秒）或自然说话攒 3 段后说「认我」。
运行：注册过才校验，没注册不拦人（先能用，再收紧）。
模型：%LOCALAPPDATA%\\Jarvis\\models\\speaker-campplus-zh\\（CAM++ 中文，输出 192 维）

2026-12-29 实测（TTS 同音色/异音色对照，`_test_voiceprint.py`）：
  同音色不同内容 0.95~0.97、异音色 0.43~0.49、噪声 0.06、过短 0.00。
注册不是「算个平均就完」——要剔离群、按质量定阈值、还要被一句真话验证过（见 `pending`）。
"""
from __future__ import annotations

import json
import os
import pathlib
import time

import numpy as np

MODEL_NAME = "3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx"


def default_model() -> pathlib.Path:
    base = pathlib.Path(os.environ.get("LOCALAPPDATA", pathlib.Path.home()))
    return base / "Jarvis" / "models" / "speaker-campplus-zh" / MODEL_NAME


def mean_vector(vectors, min_keep: int = 3, drop_below: float = 0.55) -> dict:
    """一组向量 → 一条可信的声纹。单人注册和多人注册共用这一套判据。

    两道关：
      1) 剔离群：先找最中心那段（medoid），把跟它不像的丢掉，不让一句杂音把平均向量拽偏。
         剩不到 min_keep 段就判定「攒的不是同一个人的声音」，宁可拒绝也不注册半成品。
      2) 阈值按实际质量定：注册样本跟均值的相似度有多低，阈值就往下让一点；
         上限 0.72 保安全，下限 0.45 保可用。
    返回 {"ok": True, "mean": 向量, "threshold", "min_sim", "avg_sim", "segments", "dropped"}。
    """
    good = [v for v in vectors if v is not None]
    if not good:
        return {"ok": False, "error": "没采到可用的人声段"}
    # 有人会把原始音频当向量传进来（那就是几千上万维的波形）。那样点积会崩，
    # 与其抛 ValueError，不如直接说清楚。
    good = [np.asarray(v, dtype=np.float32).ravel() for v in good]
    if len({v.size for v in good}) != 1:
        return {"ok": False,
                "error": f"这些不是同一种向量（长度 {sorted({v.size for v in good})}），"
                         f"注册要传声纹向量，不是原始音频"}

    kept, dropped = good, 0
    if len(good) >= 3:
        sim = np.asarray([[float(np.dot(a, b)) for b in good] for a in good], dtype=np.float32)
        medoid = int(np.argmax(sim.mean(axis=1)))
        kept = [good[i] for i in range(len(good)) if float(sim[medoid][i]) >= drop_below]
        dropped = len(good) - len(kept)
    if len(kept) < min_keep:
        return {"ok": False,
                "error": f"只有 {len(kept)} 段像同一个人的声音（采了 {len(good)} 段），"
                         f"至少 {min_keep} 段才注册，你再多说几句"}

    m = np.mean(kept, axis=0)
    m = m / (np.linalg.norm(m) or 1.0)
    sims = [float(np.dot(v, m)) for v in kept]
    lo, avg = min(sims), sum(sims) / len(sims)
    return {"ok": True, "mean": m, "threshold": round(min(0.72, max(0.45, lo - 0.15)), 3),
            "min_sim": round(lo, 3), "avg_sim": round(avg, 3),
            "segments": len(kept), "dropped": dropped}


class Voice:
    CAND_MIN, CAND_MAX = 3, 8          # 采到 3 段就能启用；最多留 8 段

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.threshold = float(cfg.get("voice_threshold") or 0.55)
        self.path = pathlib.Path.home() / ".jardesk" / "voiceprint.json"
        self.print: np.ndarray | None = None
        self.verified = False
        self.cands: list[np.ndarray] = []
        self._ex = None
        self._load()
        self._load_cands()

    # -- 状态 ---------------------------------------------------------
    @property
    def enabled(self) -> bool:
        """注册过声纹才启用校验。"""
        return self.print is not None

    @property
    def pending(self) -> bool:
        """刚注册、还没被一句真话验证过。

        为什么要这个状态：候选样本是边听边攒的，可能攒到的是环境噪声或别人的声音
        （2026-12-29 实测：8 段候选里有一组彼此 0.99 雷同，那是噪声不是人）。
        所以注册完先挂「待验证」，紧接着听一句：
          - 这句话过了 → 确认是本人才启用；
          - 这句话没过 → 说明注册的是噪声，立刻自己作废。
        宁可回到「谁说话都听」，也不能注册出一个把人挡在外面的声纹。
        """
        return self.print is not None and not getattr(self, "verified", False)

    @property
    def model_path(self) -> pathlib.Path:
        return pathlib.Path(self.cfg.get("speaker_model") or default_model())

    # -- 模型 ---------------------------------------------------------
    def _extractor(self):
        if self._ex is None:
            import sherpa_onnx as so

            p = self.model_path
            if not p.exists():
                raise FileNotFoundError(str(p))
            self._ex = so.SpeakerEmbeddingExtractor(
                so.SpeakerEmbeddingExtractorConfig(model=str(p), num_threads=2, provider="cpu"))
        return self._ex

    def embed(self, samples, sr: int = 16000) -> np.ndarray | None:
        """一段音频 → 归一化 192 维向量；太短或失败返回 None。

        `sr` 必须给对：模型只吃 16k，把 24k 的 TTS 输出当 16k 硬塞进去不会报错，
        只会算出一个音调不对的向量——2026-12-29 就这么假通过了一次（模块自洽但认人失效）。
        非 16k 一律先重采样，绝不静默。
        """
        if samples is None or len(samples) == 0:
            return None
        if sr != 16000:
            from jd import audio

            samples = audio.resample_16k(np.asarray(samples, dtype=np.float32), int(sr))
        if len(samples) < 8000:                    # 不足 0.5 秒，模型算不出可信向量
            return None
        try:
            ex = self._extractor()
            s = ex.create_stream()
            s.accept_waveform(16000, np.asarray(samples, dtype=np.float32))
            s.input_finished()
            v = np.asarray(ex.compute(s), dtype=np.float32)
        except Exception:
            return None
        n = float(np.linalg.norm(v))
        return v / n if n else None

    # -- 校验 ---------------------------------------------------------
    def check(self, samples) -> tuple[bool, float]:
        if self.print is None:
            return True, 1.0
        v = self.embed(samples)
        if v is None:
            return False, 0.0
        score = float(np.dot(v, self.print))
        return score >= self.threshold, score

    # -- 注册 ---------------------------------------------------------
    def save(self, vectors: list, min_keep: int = CAND_MIN, drop_below: float = 0.55) -> dict:
        """算主人声纹（单人版）。判据全在 `mean_vector` 里，多人版用的是同一份。"""
        r = mean_vector(vectors, min_keep=min_keep, drop_below=drop_below)
        if not r.get("ok"):
            return r
        m, thr = r["mean"], r["threshold"]

        self.print = m
        self.threshold = thr
        self.verified = False                      # 等一句真话验证，验过才算数
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "embedding": [round(float(x), 6) for x in m],
            "at": time.strftime("%Y-%m-%d %H:%M"),
            "segments": r["segments"],
            "dropped": r["dropped"],
            "threshold": thr,
            "min_sim": r["min_sim"],
            "avg_sim": r["avg_sim"],
            "verified": False,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"ok": True, "saved": str(self.path), "segments": r["segments"],
                "dropped": r["dropped"], "min_sim": r["min_sim"], "avg_sim": r["avg_sim"],
                "threshold": thr}

    def mark_verified(self) -> dict:
        """验证那一句说对了：把 verified 写死进文件，以后重启也不再怀疑。"""
        self.verified = True
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            d["verified"] = True
            d["verified_at"] = time.strftime("%Y-%m-%d %H:%M")
            self.path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": True}

    def _load(self) -> None:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            v = np.asarray(d["embedding"], dtype=np.float32)
            if v.size:
                self.print = v / (np.linalg.norm(v) or 1.0)
            self.verified = bool(d.get("verified", False))
            if d.get("threshold"):                    # 注册时按质量定的阈值优先于配置
                self.threshold = float(d["threshold"])
        except Exception:
            self.print = None
            self.verified = False

    # -- 自动采样：没注册时边听边攒，攒够一句话就能启用 ---------------
    @property
    def cand_path(self) -> pathlib.Path:
        return self.path.with_name("voiceprint-candidate.json")

    def add_candidate(self, samples) -> int:
        """听到一段有效人声就留一份样本（不启用、不拦人），返回已攒段数。

        只往**主簇**里攒：第一段就是主簇的种子，之后与主簇均值相似度 < 0.60 的一律不采。
        为什么（2026-12-29 两次踩坑）：不设这道闸，环境噪声和别人的声音会一起攒进来，
        8 段候选分成两组互相 0.9 雷同，注册时就不知道哪组才是人。
        """
        if self.print is not None or len(self.cands) >= self.CAND_MAX:
            return len(self.cands)
        v = self.embed(samples, sr=16000)
        if v is None:
            return len(self.cands)
        if self.cands:
            m = np.mean(self.cands, axis=0)
            m = m / (np.linalg.norm(m) or 1.0)
            if float(np.dot(v, m)) < 0.60:          # 不像主簇 → 不采，别把候选搅浑
                return len(self.cands)
        self.cands.append(v)
        self._save_cands()
        return len(self.cands)

    def activate(self) -> dict:
        """用攒下的样本立刻启用声纹。

        自动攒的样本比主动录的可疑，所以门槛更严：剔离群用 0.65（录的时候是 0.55）。
        """
        if not self.cands:
            return {"ok": False, "error": "还没攒到你的声音，先说几句话再来"}
        res = self.save(self.cands, drop_below=0.65)
        if res.get("ok"):
            self._save_cands()
        return res

    def forget(self) -> dict:
        """把已注册的和攒的一起清掉，回到「谁说话都听」。"""
        self.print = None
        self.verified = False
        self.cands = []
        for p in (self.path, self.cand_path):
            try:
                p.unlink()
            except Exception:
                pass
        return {"ok": True, "msg": "声纹已清空，现在谁说话我都听"}

    def _save_cands(self) -> None:
        try:
            self.cand_path.parent.mkdir(parents=True, exist_ok=True)
            self.cand_path.write_text(json.dumps({
                "vectors": [[round(float(x), 5) for x in v] for v in self.cands],
                "at": time.strftime("%Y-%m-%d %H:%M"),
            }, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _load_cands(self) -> None:
        try:
            d = json.loads(self.cand_path.read_text(encoding="utf-8"))
            self.cands = [np.asarray(v, dtype=np.float32) for v in d.get("vectors") or []]
        except Exception:
            self.cands = []
