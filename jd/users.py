"""多人声纹：一人一条，各自有名、各自判定线、各自权限档。

跟单人的区别（2026-12-29 晚加的）：
  - 存 `~/.jardesk/users.json`，一条一个人：名字、向量、判定线、角色、验证状态、最后说话时间。
  - 每句话跟**所有人**比一遍，取最高分；最高分过他自己的判定线才算认出来。
  - 最高分跟第二高分贴太近（< `MARGIN`）就不认——两个人声音像时，认错比不认更糟。
  - 角色分两档：`owner` 能动手（control_desktop），`member` 只能对话和记忆。
  - 原来单人那份 `voiceprint.json` 会自动迁成一条 `owner`，老数据不丢。

候选样本（边听边攒）仍然走 `Voice` 那套：只往主簇攒，与均值 < 0.60 的不采。
"""
from __future__ import annotations

import json
import pathlib
import re
import time

import numpy as np

from jd import voice

OWNER = "owner"
MEMBER = "member"
ROLES = (OWNER, MEMBER)
NAME_MAX = 8
MARGIN = 0.06          # 第一名跟第二名差不到这么多 → 不敢认
SEEN_GAP = 5.0         # last_seen 最多每 5 秒写一次盘，别每句都写


def clean_name(name: str) -> str:
    """名字只留字：去掉空格、标点、括号，最长 8 个字。"""
    s = re.sub(r"[\s·.,，。、:：;；\"'“”‘’()（）\[\]【】<>《》!！?？~～]", "", str(name or ""))
    return s[:NAME_MAX]


class Users:
    CAND_MIN, CAND_MAX = voice.Voice.CAND_MIN, voice.Voice.CAND_MAX

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.voice = voice.Voice(cfg)              # 只借它的 embed 与模型路径
        base = pathlib.Path.home() / ".jardesk"
        self.path = base / "users.json"
        self.cand_path = base / "voiceprint-candidate.json"   # 沿用旧的候选文件
        self.items: list[dict] = []
        self._last_seen_write = 0.0
        self._migrate()
        self.load()

    # -- 基础 ---------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.items)

    @property
    def cands(self) -> list:
        return self.voice.cands

    def embed(self, samples, sr: int = 16000):
        return self.voice.embed(samples, sr=sr)

    def names(self) -> list[str]:
        return [u["name"] for u in self.items]

    def get(self, name: str) -> dict | None:
        for u in self.items:
            if u["name"] == name:
                return u
        return None

    def role_of(self, name: str | None) -> str:
        u = self.get(name) if name else None
        return u["role"] if u else ""

    def owner_name(self) -> str:
        for u in self.items:
            if u["role"] == OWNER:
                return u["name"]
        return ""

    def stranger_chat(self) -> bool:
        """陌生人的话要不要也回。默认不回（认不出来的声音凭什么指挥它）。"""
        return bool(self.cfg.get("stranger_chat", False))

    def pending_name(self) -> str:
        """刚注册、还没被一句真话验证过的那个人（没有就空）。"""
        for u in self.items:
            if not u.get("verified"):
                return u["name"]
        return ""

    # -- 存取 ---------------------------------------------------------
    def load(self) -> None:
        self.items = []
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return
        for u in d.get("users") or []:
            v = np.asarray(u.get("embedding") or [], dtype=np.float32)
            if not v.size:
                continue
            n = float(np.linalg.norm(v))
            self.items.append({
                "name": str(u.get("name") or "")[:NAME_MAX],
                "role": u.get("role") if u.get("role") in ROLES else MEMBER,
                "embedding": v / (n or 1.0),
                "threshold": float(u.get("threshold") or self.cfg.get("voice_threshold") or 0.55),
                "segments": int(u.get("segments") or 0),
                "dropped": int(u.get("dropped") or 0),
                "min_sim": u.get("min_sim"),
                "avg_sim": u.get("avg_sim"),
                "at": u.get("at") or "",
                "verified": bool(u.get("verified", False)),
                "verified_at": u.get("verified_at") or "",
                "last_seen": u.get("last_seen") or "",
                "seen": 0,
                "fail": int(u.get("fail") or 0),
            })

    def save(self) -> dict:
        d = {"version": 2, "updated": time.strftime("%Y-%m-%d %H:%M"), "users": [
            {"name": u["name"], "role": u["role"],
             "embedding": [round(float(x), 6) for x in u["embedding"]],
             "threshold": u["threshold"], "segments": u["segments"], "dropped": u["dropped"],
             "min_sim": u["min_sim"], "avg_sim": u["avg_sim"],
             "at": u["at"], "verified": u["verified"], "verified_at": u["verified_at"],
             "last_seen": u["last_seen"], "fail": int(u.get("fail") or 0)}
            for u in self.items]}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": True, "saved": str(self.path)}

    def _migrate(self) -> None:
        """老的单人 voiceprint.json → users.json 里一条 owner。只做一次。"""
        old = self.path.with_name("voiceprint.json")
        if self.path.exists() or not old.exists():
            return
        try:
            d = json.loads(old.read_text(encoding="utf-8"))
            v = np.asarray(d.get("embedding") or [], dtype=np.float32)
            if not v.size:
                return
            n = float(np.linalg.norm(v))
            name = clean_name(self.cfg.get("owner_name") or "主人") or "主人"
            self.items = [{
                "name": name, "role": OWNER, "embedding": v / (n or 1.0),
                "threshold": float(d.get("threshold") or 0.6),
                "segments": int(d.get("segments") or 0), "dropped": int(d.get("dropped") or 0),
                "min_sim": d.get("min_sim"), "avg_sim": d.get("avg_sim"),
                "at": d.get("at") or "", "verified": bool(d.get("verified", False)),
                "verified_at": d.get("verified_at") or "", "last_seen": "", "seen": 0, "fail": 0}]
            res = self.save()
            if res.get("ok"):
                old.replace(old.with_name(f"voiceprint.migrated-{time.strftime('%Y%m%d-%H%M')}.json"))
                self.items = []
        except Exception:
            self.items = []

    # -- 注册 ---------------------------------------------------------
    def add(self, name: str, vectors, role: str = MEMBER, drop_below: float = 0.55) -> dict:
        name = clean_name(name)
        if not name:
            return {"ok": False, "error": "得给个名字"}
        if self.get(name):
            return {"ok": False, "error": f"已经有一个叫「{name}」的了，换个名字，或者先把他删掉"}
        r = voice.mean_vector(vectors, min_keep=self.CAND_MIN, drop_below=drop_below)
        if not r.get("ok"):
            return r
        role = role if role in ROLES else MEMBER
        if not any(u["role"] == OWNER for u in self.items):
            role = OWNER                       # 第一个注册的人自动是主人
        self.items.append({
            "name": name, "role": role, "embedding": r["mean"], "threshold": r["threshold"],
            "segments": r["segments"], "dropped": r["dropped"],
            "min_sim": r["min_sim"], "avg_sim": r["avg_sim"],
            "at": time.strftime("%Y-%m-%d %H:%M"), "verified": False,
            "verified_at": "", "last_seen": "", "seen": 0, "fail": 0})
        res = self.save()
        if not res.get("ok"):
            self.items.pop()
            return res
        return {"ok": True, "name": name, "role": role, "segments": r["segments"],
                "dropped": r["dropped"], "threshold": r["threshold"],
                "min_sim": r["min_sim"], "avg_sim": r["avg_sim"], "saved": res.get("saved")}

    def mark_verified(self, name: str) -> dict:
        u = self.get(name)
        if not u:
            return {"ok": False, "error": f"没有叫「{name}」的人"}
        u["verified"] = True
        u["verified_at"] = time.strftime("%Y-%m-%d %H:%M")
        u["fail"] = 0
        return self.save()

    def bump_fail(self, name: str) -> int:
        """待确认的人验证失败一次，记到名册里（内存计数一重启就归零，永远删不掉）。"""
        u = self.get(name)
        if not u:
            return 0
        u["fail"] = int(u.get("fail") or 0) + 1
        self.save()
        return u["fail"]

    def remove(self, name: str) -> dict:
        u = self.get(name)
        if not u:
            return {"ok": False, "error": f"没有叫「{name}」的人"}
        self.items = [x for x in self.items if x["name"] != name]
        res = self.save()
        return {"ok": True, "msg": f"「{name}」已删掉，现在有 {len(self.items)} 个人", **res}

    def rename(self, old: str, new: str) -> dict:
        u = self.get(old)
        if not u:
            return {"ok": False, "error": f"没有叫「{old}」的人"}
        new = clean_name(new)
        if not new:
            return {"ok": False, "error": "新名字不能为空"}
        if new != old and self.get(new):
            return {"ok": False, "error": f"已经有一个叫「{new}」的了"}
        u["name"] = new
        return self.save()

    def set_role(self, name: str, role: str) -> dict:
        u = self.get(name)
        if not u:
            return {"ok": False, "error": f"没有叫「{name}」的人"}
        if role not in ROLES:
            return {"ok": False, "error": f"角色只有 {ROLES}"}
        u["role"] = role
        return self.save()

    # -- 认人 ---------------------------------------------------------
    def scores(self, vec) -> list[tuple[str, float]]:
        if vec is None or not self.items:
            return []
        out = [(u["name"], float(np.dot(vec, u["embedding"]))) for u in self.items]
        out.sort(key=lambda x: -x[1])
        return out

    def identify(self, vec=None, samples=None, sr: int = 16000) -> tuple[str | None, float, bool, str]:
        """→ (名字 | None, 分数, 过没过, 补充说明)

        判据三层：
          1) 过他自己的判定线（注册质量定的，不是全局一个数）；
          2) 跟第二名差 >= MARGIN（不然就是「两个人都像」，不认）；
          3) 没有注册人时一律放行（enabled=False，等于不校验）。
        """
        if not self.items:
            return None, 1.0, True, "没注册任何人"
        if vec is None:
            vec = self.embed(samples, sr=sr)
        if vec is None:
            return None, 0.0, False, "这段算不出向量"
        s = self.scores(vec)
        top, score = s[0]
        second = s[1][1] if len(s) > 1 else 0.0
        if score < (self.get(top) or {}).get("threshold", 0.55):
            return None, score, False, f"最像{top}但只有 {score:.2f}，不够"
        if len(s) > 1 and (score - second) < MARGIN:
            return None, score, False, f"{top} {score:.2f} 和 {s[1][0]} {second:.2f} 太接近"
        return top, score, True, ""

    def note_seen(self, name: str) -> None:
        u = self.get(name)
        if not u:
            return
        u["seen"] = u.get("seen", 0) + 1
        now = time.time()
        if now - self._last_seen_write < SEEN_GAP:
            return
        self._last_seen_write = now
        u["last_seen"] = time.strftime("%Y-%m-%d %H:%M")
        self.save()

    def forget_all(self) -> dict:
        self.items = []
        self.voice.cands = []
        res = self.save()
        for p in (self.cand_path,):
            try:
                p.unlink()
            except Exception:
                pass
        return {"ok": True, "msg": "所有人都不认了，现在谁说话我都听", **res}

    # -- 候选（自动攒样本）--------------------------------------------
    def add_candidate(self, samples) -> int:
        if self.enabled:
            return len(self.voice.cands)
        return self.voice.add_candidate(samples)

    def activate(self, name: str = "", drop_below: float = 0.65) -> dict:
        """用攒下的样本注册一个人。名字不给就用配置里的 owner_name / 「主人」。"""
        if not self.voice.cands:
            return {"ok": False, "error": "还没攒到你的声音，先说几句话再来"}
        name = clean_name(name) or clean_name(self.cfg.get("owner_name") or "主人") or "主人"
        role = OWNER if not any(u["role"] == OWNER for u in self.items) else MEMBER
        res = self.add(name, list(self.voice.cands), role=role, drop_below=drop_below)
        if res.get("ok"):
            self.voice.cands = []
            self.voice._save_cands()
        return res

    # -- 给界面用的简表 -----------------------------------------------
    def table(self) -> list[dict]:
        return [{"name": u["name"], "role": u["role"], "segments": u["segments"],
                 "threshold": u["threshold"], "verified": u["verified"],
                 "at": u["at"], "verified_at": u["verified_at"],
                 "last_seen": u["last_seen"], "seen": u.get("seen", 0)}
                for u in self.items]
