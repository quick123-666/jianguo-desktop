"""工具层：桌面动手交给 Freefall，日程/记忆/系统状态留在本地 JSON。

设计原则：模型只能通过这里碰系统，每个工具都返回可核对的字典（ok / 原始输出 / 耗时）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from jd import config

NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# 现在是谁在说话（多人声纹认出来的人）。只有 owner 能动手。
# 主循环每认出一个说话人就 set_actor 一次；没注册声纹时 role=owner，等于不校验。
ACTOR = {"name": "", "role": "owner"}

PRIVILEGED = {"control_desktop"}          # 会真改桌面的工具


def set_actor(name: str, role: str) -> None:
    ACTOR["name"] = name or ""
    ACTOR["role"] = role or "owner"


def actor() -> dict:
    return dict(ACTOR)


# ---------------------------------------------------------------- Freefall
def _repo() -> Path:
    cache = Path.home() / ".freefall" / "capsule-repo.txt"
    if cache.exists():
        p = Path(cache.read_text(encoding="utf-8").strip())
        if (p / "src" / "freefall").exists():
            return p
    fallback = Path(os.environ.get("LOCALAPPDATA", "")) / "Doubao" / "User Data" / "Default" / ".doubao" / \
        "agent_mode" / "workspace" / "repos" / "freefall-windows"
    return fallback


NOISE = re.compile(r"^\s*Cannot scan .*?(?:WinError 3|not found|系统找不到).*$", re.I)


def _ff(args: list[str], timeout: int = 120) -> dict:
    repo = _repo()
    py = repo / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        return {"ok": False, "error": f"Freefall 的 venv 不在：{py}"}
    t0 = time.time()
    try:
        r = subprocess.run(
            [str(py), "-m", "freefall.cli", *args],
            cwd=str(repo), capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"超时 {timeout}s 被终止", "sec": round(time.time() - t0, 2)}
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    # Freefall 每次都会往 stderr 打一条「扫 inbox 目录失败」，那目录本来就不存在，
    # 跟这次指令成没成无关。留着会让大脑误判成执行失败，所以剔掉，其余错误照旧上报。
    noise = [ln for ln in err.splitlines() if NOISE.match(ln)]
    err = "\n".join(ln for ln in err.splitlines() if not NOISE.match(ln)).strip()
    res = {"ok": r.returncode == 0, "rc": r.returncode, "output": out[-1500:],
           "error": err[-600:] or None, "sec": round(time.time() - t0, 2)}
    if noise:
        res["note"] = "Freefall 扫 inbox 目录的既有报错已忽略（该目录不存在，与本次执行无关）"
    return res


def control_desktop(text: str, dry_run: bool = False, timeout: int = 60, **_):
    """把一句桌面指令交给 Freefall 执行（开程序、点击、输入、按键、滚动、关窗）。

    timeout 60 秒是实测口径：instant 通道 0.1~1.5 秒，视觉通道最长 47.5 秒；
    超过 60 秒基本是它在死等「用户空闲」，再等也不会更好，直接判没做成。
    """
    args = ["dispatch", "screen", text, "--json"]
    if not dry_run:
        args.append("--live")
    res = _ff(args, timeout=timeout)
    res["text"] = text
    res["dry_run"] = dry_run
    # launch 语义是「已发起」，不是「窗口真的出来了」，别把这两件事混成一句
    body = res.get("output") or ""
    if res.get("ok") and "Launched" in body:
        res["confirm"] = "started-not-confirmed"
    return res


def desktop_logs(n: int = 5, only_fail: bool = False, **_):
    """最近的任务日志（胶囊 / 命令行 / 流水线共用一份）。"""
    args = ["logs", "-n", str(int(n)), "--json"]
    if only_fail:
        args.append("--fail")
    return _ff(args, timeout=40)


# ---------------------------------------------------------------- 日程
def _sched_file() -> Path:
    return config.plan("schedule") / "items.json"


def _load_sched() -> list:
    p = _sched_file()
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_sched(items: list) -> None:
    _sched_file().write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def add_schedule(when: str, what: str, **_):
    """when 用 YYYY-MM-DD HH:MM；到点前 5 分钟提醒。"""
    items = _load_sched()
    item = {"id": f"s{int(time.time())}", "when": when, "what": what, "done": False,
            "created": time.strftime("%Y-%m-%d %H:%M")}
    items.append(item)
    _save_sched(items)
    return {"ok": True, "item": item, "total": len(items)}


def list_schedule(**_):
    items = [i for i in _load_sched() if not i.get("done")]
    return {"ok": True, "items": items[:20], "total": len(items)}


def due_soon(minutes: int = 6, **_):
    """内部用：给播报线程判断有没有快到点的日程。"""
    now = time.time()
    out = []
    for i in _load_sched():
        if i.get("done"):
            continue
        try:
            t = time.mktime(time.strptime(i["when"], "%Y-%m-%d %H:%M"))
        except Exception:
            continue
        delta = t - now
        if -60 <= delta <= minutes * 60:
            out.append(i)
    return out


def mark_done(ident: str, **_):
    items = _load_sched()
    for i in items:
        if i.get("id") == ident:
            i["done"] = True
    _save_sched(items)
    return {"ok": True}


# ---------------------------------------------------------------- 记忆
# 真源已换成卡式记忆（jd/mem.py）：一张卡一条结论，检索按相关度取，命中会记进 _hits.jsonl。
# 这两个工具保留原签名，大脑那边不用改。
def remember(fact: str, **_):
    from jd import mem as memmod

    got = memmod.mem().put(kind="fact", text=fact, topic="事实")
    return {"ok": bool(got.get("ok")), "remembered": fact, "id": got.get("id"),
            "deduped": bool(got.get("deduped")), "error": got.get("error")}


def recall(query: str = "", **_):
    from jd import mem as memmod

    m = memmod.mem()
    if query:
        rows = m.search(query, k=8, kind="fact")
        return {"ok": True, "items": [{"fact": r["title"], "score": r["score"]} for r in rows],
                "total": len(rows)}
    facts = [c for c in m.cards if c.kind == "fact"]
    return {"ok": True, "items": [{"fact": c.title} for c in facts[-15:]], "total": len(facts)}


def forget(fact: str, **_):
    """真删掉一条记忆。用户说「忘掉我的生日」走这里——不是标失效，是连卡带文件一起删。"""
    from jd import mem as memmod

    r = memmod.mem().forget(fact)
    return {"ok": bool(r.get("ok")), "forgot": r.get("title"), "id": r.get("id"),
            "reason": r.get("reason"), "cover": r.get("cover"),
            "ambiguous": bool(r.get("ambiguous"))}


# ---------------------------------------------------------------- 系统
def system_status(**_):
    try:
        import psutil

        vm = psutil.virtual_memory()
        bat = psutil.sensors_battery()
        return {"ok": True,
                "cpu_percent": psutil.cpu_percent(interval=0.3),
                "mem_percent": vm.percent, "mem_free_gb": round(vm.available / 2**30, 1),
                "battery": None if not bat else {"percent": bat.percent, "plugged": bat.power_plugged}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def now(**_):
    return {"ok": True, "time": time.strftime("%Y-%m-%d %H:%M:%S %A")}


# ---------------------------------------------------------------- 能力与学习单
# 这两个是「元工具」：让大脑自己记账、自己管能力，而不是我替它决定装什么。
def note_cannot_do(what: str = "", asked: str = "", **_):
    """做不到就记账。用户要的能力没有任何工具能做时先记一笔，再老实说做不到。"""
    from jd import abilities

    return abilities.note_cannot_do(what=what, asked=asked)


def manage_abilities(action: str = "list", name: str = "", **_):
    """管文件夹式能力：看列表 / 跑自测 / 转正 / 撤掉 / 回滚 / 看学习单。"""
    from jd import abilities

    if action == "list":
        return {"ok": True, **abilities.listing(), "learning": abilities.learning()}
    if action == "test":
        return abilities.test(name, "trial")
    if action == "promote":
        return abilities.promote(name)
    if action == "remove":
        return abilities.remove(name)
    if action == "rollback":
        return abilities.rollback(name)
    if action == "learning":
        return {"ok": True, "items": abilities.learning()}
    return {"ok": False, "error": f"不认识的 action：{action}"}


# ---------------------------------------------------------------- 给模型看的清单
SCHEMAS = [
    {"type": "function", "function": {
        "name": "control_desktop",
        "description": "在用户电脑上真的动手：打开程序、点击、输入文字、按键、滚动、关掉窗口。"
                       "只要用户要操作桌面，就必须调用这个工具，不许自己编造结果。",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string", "description": "一句桌面指令，例如「打开计算器」「点击开始」「关掉记事本」"},
            "dry_run": {"type": "boolean", "description": "true 只演练不动桌面，默认 false"}},
            "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "desktop_logs",
        "description": "看最近几条桌面任务日志，用于回答「刚才那个做成了吗」。",
        "parameters": {"type": "object", "properties": {
            "n": {"type": "integer", "description": "条数，默认 5"},
            "only_fail": {"type": "boolean", "description": "只看失败的"}}}}},
    {"type": "function", "function": {
        "name": "add_schedule",
        "description": "记一条日程，到点前 5 分钟提醒。when 必须是 YYYY-MM-DD HH:MM，你要自己按用户说的相对时间算好。",
        "parameters": {"type": "object", "properties": {
            "when": {"type": "string"}, "what": {"type": "string"}}, "required": ["when", "what"]}}},
    {"type": "function", "function": {
        "name": "list_schedule",
        "description": "列出还没到期的日程。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "remember",
        "description": "记住一件长期有用的事（偏好、习惯、事实）。",
        "parameters": {"type": "object", "properties": {"fact": {"type": "string"}}, "required": ["fact"]}}},
    {"type": "function", "function": {
        "name": "recall",
        "description": "查回以前记住的事，可按关键词过滤。",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}},
    {"type": "function", "function": {
        "name": "forget",
        "description": "忘掉一件以前记住的事（真删除）。用户说「忘掉…」「别记着了」「以后不用记这个」时调用。",
        "parameters": {"type": "object", "properties": {
            "fact": {"type": "string", "description": "要忘掉的那件事，用用户的原话"}},
            "required": ["fact"]}}},
    {"type": "function", "function": {
        "name": "system_status",
        "description": "查 CPU、内存、电量。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "note_cannot_do",
        "description": "当用户要的事没有任何工具能做到时，先调这个把缺的能力记下来，再老实说做不到，不要假装做了。",
        "parameters": {"type": "object", "properties": {
            "what": {"type": "string", "description": "缺的能力，几个字说清，例如「设置倒计时」"},
            "asked": {"type": "string", "description": "用户原话"}}, "required": ["what"]}}},
    {"type": "function", "function": {
        "name": "manage_abilities",
        "description": "管自己的额外能力（文件夹式）：list 看列表，test 跑自测，promote 装上一个试用能力（必须用户同意），"
                       "remove 撤掉，rollback 回滚到上一版，learning 看学习单。",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["list", "test", "promote", "remove", "rollback", "learning"]},
            "name": {"type": "string", "description": "能力的文件夹名"}}, "required": ["action"]}}},
]

REGISTRY = {
    "control_desktop": control_desktop,
    "desktop_logs": desktop_logs,
    "add_schedule": add_schedule,
    "list_schedule": list_schedule,
    "remember": remember,
    "recall": recall,
    "forget": forget,
    "system_status": system_status,
    "note_cannot_do": note_cannot_do,
    "manage_abilities": manage_abilities,
    "now": now,
}


def schemas() -> list[dict]:
    """露给大模型的完整工具清单：核心的 + 已装能力带进来的。能力写坏了不影响核心。"""
    out = list(SCHEMAS)
    try:
        from jd import abilities

        extra, _ = abilities.tools()
        have = {(t.get("function") or {}).get("name") for t in out}
        out += [t for t in extra if (t.get("function") or {}).get("name") not in have]
    except Exception:
        pass
    return out


def call(name: str, args: dict) -> dict:
    if name in PRIVILEGED and ACTOR.get("role") != "owner":
        who = ACTOR.get("name") or "陌生人"
        return {"ok": False,
                "error": f"「{who}」没有动手权限——只有主人能操作桌面。"
                         f"要给他权限，在「认人」面板里把他设成主人。"}
    fn = REGISTRY.get(name)
    if fn:
        try:
            return fn(**(args or {}))
        except TypeError as exc:
            return {"ok": False, "error": f"参数不对：{exc}"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    # 核心表里没有：可能是文件夹式能力装进来的新工具
    try:
        from jd import abilities

        got = abilities.call(name, args or {})
        if got is not None:
            return got
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"能力层出错：{type(exc).__name__}: {exc}"}
    return {"ok": False, "error": f"没有这个工具：{name}"}


def hint() -> str:
    base = ("桌面动作一律走 control_desktop；日程走 add_schedule（when 用 YYYY-MM-DD HH:MM）；"
            "要记住的事走 remember，用户让忘掉的走 forget。工具返回 ok=false 时，如实告诉用户哪一步失败。"
            "没有任何工具能做到的事，先 note_cannot_do 记一笔再老实说做不到。")
    try:
        from jd import abilities

        extra = abilities.hint()
        if extra:
            base += "\n" + extra
    except Exception:
        pass
    return base
