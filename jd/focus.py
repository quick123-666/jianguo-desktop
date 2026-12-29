"""中期断点层：记「现在在办什么事、做到哪一步、还差什么」，重启后不用再问用户「我们干到哪了」。

为什么补这一层（2026-12-29）：原来的记忆只有三档——
- 短期 `dialog.jsonl`：最近 500 轮原话，管「刚才说了什么」；
- 长期 `cards/*.md`：结论与事实，管「关于这个人我知道什么」；
- 流水 `episodes.jsonl`：每次执行留痕，管「做过哪些动作」。

缺的是中间那档：一件事要跨好几轮才办完（比如「把我桌面的报表整理一下，先改名再归档」），
办到一半关窗口，下次开机它只记得零散原话，不知道这件事还没办完。
这一层就一条记录，对应知识库那套的 `handoff.md`。

口径：一个账号一条在办任务（`by` 里按账号分开存），互不覆盖；超过 6 小时没动就自动降级成
「上次在办」，不再冒充当前任务。老的单条格式自动按 `s`（或空账号）读回来。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from jd import config

FOCUS = config.plan("memory") / "focus.json"
FRESH_SEC = 6 * 3600        # 多久之内算「正在办」，超过就只是「上次在办」


def _read() -> dict:
    try:
        return json.loads(FOCUS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _key(speaker: str = "") -> str:
    return speaker or ""


def _records(data: dict | None = None) -> dict:
    """取全部账号的在办任务；兼容老的单条顶层格式。"""
    data = _read() if data is None else data
    by = data.get("by")
    recs: dict = {}
    if isinstance(by, dict):
        for k, v in by.items():
            if isinstance(v, dict) and v.get("task"):
                recs[str(k)] = dict(v)
    if not recs and data.get("task"):
        recs[_key(str(data.get("s") or ""))] = {
            "task": data.get("task", ""), "step": data.get("step", ""),
            "todo": data.get("todo", ""), "s": data.get("s") or "", "ts": data.get("ts", "")}
    return recs


def _store(recs: dict, latest: str) -> dict:
    """写盘：顶层保留最新一条（兼容老字段），by 里保留所有账号自己的那条。"""
    top = dict(recs.get(latest) or {})
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    top["ts"] = now
    recs[latest] = top
    data = {"task": top.get("task", ""), "step": top.get("step", ""),
            "todo": top.get("todo", ""), "s": top.get("s", ""), "ts": now, "by": recs}
    try:
        FOCUS.parent.mkdir(parents=True, exist_ok=True)
        FOCUS.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass
    return data


def set_task(task: str, keep_if_fresh: bool = True, speaker: str = "") -> dict:
    """记下正在办的事。keep_if_fresh=True 时，同一账号手上这件还没办完就别被新的一句顶掉；
    每个账号各记各的，换账号不覆盖别人的在办任务。"""
    task = (task or "").strip()
    if not task:
        return {"ok": False, "reason": "空任务不记"}
    key = _key(speaker)
    recs = _records()
    cur = recs.get(key) or {}
    if keep_if_fresh and cur.get("task") and cur.get("todo") and _age(cur) < FRESH_SEC:
        return {"ok": True, "kept": True, "task": cur["task"]}
    recs[key] = {"task": task[:120], "step": "", "todo": task[:120],
                 "s": speaker or "", "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
    return {"ok": True, **_store(recs, key)}


def note_step(step: str, speaker: str = "") -> dict:
    """记下走到哪一步了（只改当前账号自己的在办任务）。"""
    key = _key(speaker)
    recs = _records()
    cur = recs.get(key)
    if not cur:
        return {"ok": False, "reason": "还没有在办的任务"}
    cur["step"] = (step or "")[:120]
    return {"ok": True, **_store(recs, key)}


def set_todo(todo: str, speaker: str = "") -> dict:
    """记下还差什么。todo 空 = 这件事办完了。"""
    key = _key(speaker)
    recs = _records()
    cur = recs.get(key)
    if not cur:
        return {"ok": False, "reason": "还没有在办的任务"}
    cur["todo"] = (todo or "")[:120]
    return {"ok": True, **_store(recs, key)}


def clear(speaker: str | None = None) -> dict:
    """清空：不给 speaker 清全部；给了只清那个账号的。"""
    if speaker is None:
        try:
            FOCUS.unlink(missing_ok=True)
        except Exception:
            pass
        return {"ok": True}
    recs = _records()
    key = _key(speaker)
    if key not in recs:
        return {"ok": True, "cleared": 0}
    recs.pop(key, None)
    if not recs:
        try:
            FOCUS.unlink(missing_ok=True)
        except Exception:
            pass
    else:
        _store(recs, next(iter(recs)))
    return {"ok": True, "cleared": 1}


def _age(data: dict) -> float:
    try:
        t = time.mktime(time.strptime(str(data.get("ts", "")), "%Y-%m-%d %H:%M:%S"))
    except Exception:
        return 1e9
    return max(0.0, time.time() - t)


def get(speaker: str = "") -> str:
    """给 system 注入用的一段中文。只取当前账号自己的；老的无主断点只回给主人。"""
    recs = _records()
    key = _key(speaker)
    data = recs.get(key)
    if not data and speaker:
        try:
            from jd import tools

            if (tools.actor() or {}).get("role") == "owner":
                data = recs.get("")
        except Exception:  # noqa: BLE001
            pass
    if not data or not data.get("task"):
        return ""
    fresh = _age(data) < FRESH_SEC
    head = "正在办的事（办完为止都算数）：" if fresh else "上次没办完的事（时间久了，先跟用户确认还要不要办）："
    lines = [head, f"- 在办：{data['task']}"]
    if data.get("step"):
        lines.append(f"- 走到：{data['step']}")
    if data.get("todo"):
        lines.append(f"- 还差：{data['todo']}")
    return "\n".join(lines)


def stats(speaker: str = "") -> dict:
    recs = _records()
    key = _key(speaker)
    data = recs.get(key) or {}
    return {"task": data.get("task", ""), "step": data.get("step", ""),
            "todo": data.get("todo", ""), "speaker": data.get("s", ""),
            "age_h": round(_age(data) / 3600, 1) if data else None,
            "fresh": bool(data) and _age(data) < FRESH_SEC,
            "accounts": len(recs)}