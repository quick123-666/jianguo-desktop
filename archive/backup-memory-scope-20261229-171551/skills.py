"""技能层：同一句意图、同一串动作、连续成功，就沉淀成一张「技能卡」；下次同类指令直接回放，不再问大模型。

和记忆层共用一套卡面（`jd/mem.py`），只是 kind=skill，另有独立的步骤文件 `memory/skills/<id>.json`。

三档状态（卡面 status）：
- draft  —— 同一签名成功满 2 次自动生成，可以试用，但还在观察
- active —— draft 再回放成功 1 次，升正式
- stale  —— 回放连续失败 2 次，自动降级，之后这类话重新交给大脑

为什么值得这么做：Freefall 的 instant 车道能 1.3 秒开个计算器，但只要还得过大模型那一圈
function calling，一次就要几秒到几十秒。技能命中后完全不进 LLM，是真正的零 token 车道。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from jd import mem as memmod
from jd import tools

SKILLS = memmod.MEM / "skills"
EPS = memmod.MEM / "episodes.jsonl"
ARCHIVE = memmod.MEM / "episodes"      # 老的执行史按月落这里，主文件只留最近的那些
MIN_OK = 2          # 同签名成功几次才敢生成技能
MAX_FAIL = 2        # 回放连败几次就降级
KEEP = 1000         # 主文件最多留多少条，超了归档
_ARCHIVED_AT = [0.0]


def _steps_file(card_id: str) -> Path:
    SKILLS.mkdir(parents=True, exist_ok=True)
    return SKILLS / f"{card_id}.json"


def _load_steps(card_id: str) -> dict:
    p = _steps_file(card_id)
    if not p.exists():
        return {"steps": [], "ok": 0, "fail": 0}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"steps": [], "ok": 0, "fail": 0}


def _save_steps(card_id: str, data: dict) -> None:
    _steps_file(card_id).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def key_of(text: str, steps: list[dict]) -> str:
    """动作签名：工具序列 + 这句话所属的动作类。同一个签名才算「同一类活」。"""
    seq = ">".join(s.get("tool", "") for s in steps)
    cls = ",".join(sorted(memmod.fire_class(text)))
    return f"{seq}|{cls}"


def log_episode(text: str, steps: list[dict], ok: bool, sec: float = 0.0, note: str = "") -> dict:
    """一次执行留痕。steps 只留工具名和参数，不留大段输出。"""
    rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "text": text,
           "steps": [{"tool": s.get("tool"), "args": s.get("args", {})} for s in steps],
           "ok": bool(ok), "sec": round(sec, 2), "note": note}
    try:
        EPS.parent.mkdir(parents=True, exist_ok=True)
        with EPS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return rec


def archive_episodes(keep: int = KEEP, force: bool = False) -> dict:
    """执行史按月归档：主文件只留最近 keep 条，老的按 ts 的月份写进 episodes/YYYY-MM.jsonl。

    为什么要淘汰：`_ok_count` 每次都要把整个 EPS 读完再逐行解析，行数涨到几万条时
    每轮「学技能」都要付这笔钱。归档后主文件恒定在 keep 以内，老账仍然留档可查。
    """
    if not EPS.exists():
        return {"ok": True, "skipped": "还没有执行史", "kept": 0, "archived": 0}
    try:
        lines = [ln for ln in EPS.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"读不了执行史：{exc}"}
    if len(lines) <= keep:
        return {"ok": True, "skipped": f"{len(lines)} 条，没到 {keep}", "kept": len(lines), "archived": 0}
    old, new = lines[:-keep], lines[-keep:]
    files: dict[str, int] = {}
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for ln in old:
        try:
            ts = str(json.loads(ln).get("ts", ""))
        except Exception:
            ts = ""
        month = ts[:7] if len(ts) >= 7 else "unknown"
        with (ARCHIVE / f"{month}.jsonl").open("a", encoding="utf-8") as f:
            f.write(ln + "\n")
        files[month] = files.get(month, 0) + 1
    EPS.write_text("\n".join(new) + "\n", encoding="utf-8")
    _ARCHIVED_AT[0] = time.time()
    return {"ok": True, "kept": len(new), "archived": len(old), "files": files,
            "dir": str(ARCHIVE)}


def _maybe_archive() -> None:
    """顺手归档：十分钟最多查一次，且只在行数真超了才动手（_ok_count 里调）。"""
    if not force_gate():
        return
    try:
        n = sum(1 for _ in EPS.open("r", encoding="utf-8", errors="ignore")) if EPS.exists() else 0
    except Exception:
        return
    if n > KEEP:
        archive_episodes()


def force_gate(gap: float = 600.0) -> bool:
    """节流：距上次检查不到 gap 秒就跳过，避免每轮都数一遍行数。"""
    if time.time() - _ARCHIVED_AT[0] < gap:
        return False
    _ARCHIVED_AT[0] = time.time()
    return True


def _ok_count(key: str) -> int:
    if not EPS.exists():
        return 0
    _maybe_archive()
    n = 0
    for ln in EPS.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if r.get("ok") and key_of(r.get("text", ""), r.get("steps") or []) == key:
            n += 1
    return n


def learn(text: str, steps: list[dict], ok: bool, sec: float = 0.0) -> dict:
    """执行完调一次：留 episode；成功次数够了就自动生成技能卡。"""
    log_episode(text, steps, ok, sec)
    if not ok or not steps:
        return {"learned": False, "reason": "没成功不沉淀"}
    key = key_of(text, steps)
    m = memmod.mem()
    # 已经有这个签名的技能，就不重复建卡
    for c in m.cards:
        if c.kind == "skill" and (c.extra or {}).get("skill_key") == key:
            return {"learned": False, "reason": "已有技能", "id": c.id}
    n = _ok_count(key)
    if n < MIN_OK:
        return {"learned": False, "reason": f"成功 {n}/{MIN_OK} 次，还不够"}
    cls = sorted(memmod.fire_class(text))
    body = f"同类指令：{text}\n按固定步骤回放，命中后不再问大模型。\n"
    for i, s in enumerate(steps, 1):
        body += f"{i}. 调 {s.get('tool')}（{json.dumps(s.get('args', {}), ensure_ascii=False)}）\n"
    got = m.put(kind="skill", text=body, title=f"技能：{text[:24]}",
                topic="方法", keywords=cls, fires_on=cls, status="draft",
                extra={"skill_key": key})
    if not got.get("ok"):
        return {"learned": False, "reason": got.get("error")}
    _save_steps(got["id"], {"key": key, "text": text,
                            "steps": [{"tool": s.get("tool"), "args": s.get("args", {})} for s in steps],
                            "ok": 0, "fail": 0})
    return {"learned": True, "id": got["id"], "status": "draft", "path": got.get("path")}


def match(text: str, min_cover: float = 0.45) -> dict | None:
    """找一条能直接回放的技能。要求：动作类对上 + 字面覆盖够。"""
    m = memmod.mem()
    qg = memmod._grams(text)
    qfire = memmod.fire_class(text)
    if not qfire or not qg:
        return None
    best, best_s = None, 0.0
    for c in m.cards:
        if c.kind != "skill" or c.status not in ("draft", "active", "生效"):
            continue
        fires = set(c.fires or []) or memmod.fire_class(c.title + " " + c.body)
        if not (qfire & fires):
            continue
        cover = len(qg & c.grams) / len(qg)
        if cover < min_cover:
            continue
        s = cover * 10 + len(qfire & fires) * 3 + min(15.0, m.eff_use(c))
        if s > best_s:
            best, best_s = c, s
    if not best:
        return None
    data = _load_steps(best.id)
    if not data.get("steps"):
        return None
    m._hit([best.id], text, "skill")
    return {"id": best.id, "title": best.title, "status": best.status,
            "score": round(best_s, 2), "steps": data["steps"], "ok": data.get("ok", 0),
            "fail": data.get("fail", 0)}


def run(skill: dict, text: str) -> dict:
    """按步骤回放。control_desktop / desktop_task 的指令参数用本次原话替换，其余参数照抄。"""
    outs = []
    for i, s in enumerate(skill["steps"], 1):
        name = s.get("tool")
        args = dict(s.get("args") or {})
        if name in ("control_desktop", "desktop_task"):
            args["text"] = text
        r = tools.call(name, args)
        outs.append({"i": i, "tool": name, "ok": bool(r.get("ok")), "error": r.get("error")})
        if not r.get("ok"):
            return {"ok": False, "steps": outs, "failed_at": i, "error": r.get("error")}
    return {"ok": True, "steps": outs}


def mark(skill_id: str, ok: bool, sec: float = 0.0) -> dict:
    """回放完调一次：成功升档，连败两次降成 stale。"""
    m = memmod.mem()
    c = m.by_id.get(skill_id)
    data = _load_steps(skill_id)
    if ok:
        data["ok"] = int(data.get("ok", 0)) + 1
        data["fail"] = 0
    else:
        data["fail"] = int(data.get("fail", 0)) + 1
    _save_steps(skill_id, data)
    if not c:
        return {"ok": ok, "status": "gone", "fail": data["fail"]}
    if ok and c.status == "draft" and data["ok"] >= 1:
        m.set_status(skill_id, "active", note=f"{data['ok']} 次回放成功")
        return {"ok": True, "status": "active", "ok_count": data["ok"]}
    if not ok and data["fail"] >= MAX_FAIL:
        m.set_status(skill_id, "stale", note=f"连败 {data['fail']} 次，已降级")
        return {"ok": False, "status": "stale", "fail": data["fail"]}
    return {"ok": ok, "status": c.status, "ok_count": data.get("ok", 0), "fail": data.get("fail", 0)}


def stats() -> dict:
    m = memmod.mem()
    sk = [c for c in m.cards if c.kind == "skill"]
    eps = 0
    if EPS.exists():
        eps = len(EPS.read_text(encoding="utf-8", errors="ignore").splitlines())
    return {"skills": len(sk), "by_status": {s: sum(1 for c in sk if c.status == s)
                                             for s in {c.status for c in sk}} if sk else {},
            "episodes": eps}
