"""中期断点层：记「现在在办什么事、做到哪一步、还差什么」，重启后不用再问用户「我们干到哪了」。

为什么补这一层（2026-12-29）：原来的记忆只有三档——
- 短期 `dialog.jsonl`：最近 500 轮原话，管「刚才说了什么」；
- 长期 `cards/*.md`：结论与事实，管「关于这个人我知道什么」；
- 流水 `episodes.jsonl`：每次执行留痕，管「做过哪些动作」。

缺的是中间那档：一件事要跨好几轮才办完（比如「把我桌面的报表整理一下，先改名再归档」），
办到一半关窗口，下次开机它只记得零散原话，不知道这件事还没办完。
这一层就一条记录，对应知识库那套的 `handoff.md`。

口径：只存一件事（不做待办清单），超过 6 小时没动就自动降级成「上次在办」，不再冒充当前任务。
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


def _write(data: dict) -> dict:
    data["ts"] = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        FOCUS.parent.mkdir(parents=True, exist_ok=True)
        FOCUS.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass
    return data


def set_task(task: str, keep_if_fresh: bool = True) -> dict:
    """记下正在办的事。keep_if_fresh=True 时，手上这件还没办完就别被新的一句顶掉。"""
    task = (task or "").strip()
    if not task:
        return {"ok": False, "reason": "空任务不记"}
    cur = _read()
    if keep_if_fresh and cur.get("task") and cur.get("todo") and _age(cur) < FRESH_SEC:
        return {"ok": True, "kept": True, "task": cur["task"]}
    return {"ok": True, **_write({"task": task[:120], "step": "", "todo": task[:120]})}


def note_step(step: str) -> dict:
    """记下走到哪一步了。"""
    cur = _read()
    if not cur.get("task"):
        return {"ok": False, "reason": "还没有在办的任务"}
    cur["step"] = (step or "")[:120]
    return {"ok": True, **_write(cur)}


def set_todo(todo: str) -> dict:
    """记下还差什么。todo 空 = 这件事办完了。"""
    cur = _read()
    if not cur.get("task"):
        return {"ok": False, "reason": "还没有在办的任务"}
    cur["todo"] = (todo or "")[:120]
    return {"ok": True, **_write(cur)}


def clear() -> dict:
    try:
        FOCUS.unlink(missing_ok=True)
    except Exception:
        pass
    return {"ok": True}


def _age(data: dict) -> float:
    try:
        t = time.mktime(time.strptime(str(data.get("ts", "")), "%Y-%m-%d %H:%M:%S"))
    except Exception:
        return 1e9
    return max(0.0, time.time() - t)


def get() -> str:
    """给 system 注入用的一段中文。没有在办的事就返回空串（别让模型自己脑补任务）。"""
    data = _read()
    if not data.get("task"):
        return ""
    fresh = _age(data) < FRESH_SEC
    head = "正在办的事（办完为止都算数）：" if fresh else "上次没办完的事（时间久了，先跟用户确认还要不要办）："
    lines = [head, f"- 在办：{data['task']}"]
    if data.get("step"):
        lines.append(f"- 走到：{data['step']}")
    if data.get("todo"):
        lines.append(f"- 还差：{data['todo']}")
    return "\n".join(lines)


def stats() -> dict:
    data = _read()
    return {"task": data.get("task", ""), "step": data.get("step", ""),
            "todo": data.get("todo", ""), "age_h": round(_age(data) / 3600, 1) if data else None,
            "fresh": bool(data) and _age(data) < FRESH_SEC}
