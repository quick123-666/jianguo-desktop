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

PRIVILEGED = {"control_desktop", "desktop_task"}          # 会真改桌面的工具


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


def _ff_raw(args: list[str], timeout: int = 120, env: dict | None = None) -> dict:
    """调 Freefall，不截断输出；给流水线解析 JSON 用。"""
    repo = _repo()
    py = repo / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        return {"ok": False, "rc": 2, "output": "", "error": f"Freefall 的 venv 不在：{py}",
                "sec": 0.0, "note": None}
    t0 = time.time()
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
    try:
        r = subprocess.run(
            [str(py), "-m", "freefall.cli", *args],
            cwd=str(repo), capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="replace", creationflags=NO_WINDOW, env=run_env,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "rc": 124, "output": "",
                "error": f"超时 {timeout}s 被终止", "sec": round(time.time() - t0, 2), "note": None}
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    # Freefall 每次都会往 stderr 打一条「扫 inbox 目录失败」，那目录本来就不存在，
    # 跟这次指令成没成无关。留着会让大脑误判成执行失败，所以剔掉，其余错误照旧上报。
    noise = [ln for ln in err.splitlines() if NOISE.match(ln)]
    err = "\n".join(ln for ln in err.splitlines() if not NOISE.match(ln)).strip()
    res = {"ok": r.returncode == 0, "rc": r.returncode, "output": out,
           "error": err or None, "sec": round(time.time() - t0, 2)}
    if noise:
        res["note"] = "Freefall 扫 inbox 目录的既有报错已忽略（该目录不存在，与本次执行无关）"
    return res


def _ff(args: list[str], timeout: int = 120, env: dict | None = None,
        tail: int = 1500, error_tail: int = 600) -> dict:
    res = _ff_raw(args, timeout=timeout, env=env)
    res["output"] = (res.get("output") or "")[-tail:]
    if res.get("error"):
        res["error"] = res["error"][-error_tail:]
    return res


# ---------------------------------------------------------------- 词表单源
# 分类、空承诺兜底、工具描述共用这一份词表；改行为只改这里，不再在三处各写一套漂移。
# 桌面动作动词（含口语 / ASR 容错写法）
DESKTOP_VERBS = (
    "打开|启动|关闭|关掉|退出|退出去|切到|切换到|点开|点击|点一下|打开一下|输入|打字|"
    "按下|按一下|搜索|滚动|拖|最小化|最大化|安装|卸载|搞一下|弄开|调出来|弄一下|点开它"
)
# 多步连接词：并列连接词，或「再/并 + 动作动词」，或分号 / 逗号后接动作
MULTI_CONNECTORS = (
    r"然后|接着|之后|最后|并且|再者|"
    r"再(?=(?:打开|启动|关闭|关掉|退出|切|点开|点击|输入|打字|搜索|按|滚动|看|核对|确认|检查|弄|调))|"
    r"并(?=(?:打开|启动|关闭|关掉|退出|切|点开|点击|输入|打字|搜索|按|滚动|核对|确认|检查|弄|调))|"
    r"[；;]|，\s*(?:打开|启动|关闭|关掉|点开|点击|输入|打字|搜索|按|切|核对|确认|检查|看|弄|调)"
)
# 快链黑名单：带这些词的短链也不能走 instant-chain，必须分步计划 + 看屏核对
FAST_BLOCK = (
    "搜索|搜一下|查一下|帮我查|查查|发给|发送|邮件|为什么|怎么|核对|确认|检查|看看|读取|总结|写"
)
# 意图分类信号词（schedule / memory / system）
SCHEDULE_RE = re.compile(r"(提醒|日程|待办|安排|定时|几点叫我|明天早上|明天晚上|下周|后天|记个时间)")
MEMORY_RE = re.compile(
    r"(记住|我叫|我的名字|我住在|我家在|我喜欢|我不喜欢|以后都|别再|不要叫|我习惯|偏好|别记|不要记)"
)
FORGET_RE = re.compile(r"(忘掉|忘了这个|别记着|不要记着|忘记)")
SYSTEM_RE = re.compile(r"(CPU|内存|电量|电池|风扇|卡不卡|现在几点|几点了|什么时间|几点钟)")

_DESKTOP_VERB = re.compile(DESKTOP_VERBS)
_MULTI_CONNECTOR = re.compile(MULTI_CONNECTORS)
_FAST_CHAIN_BLOCK = re.compile(FAST_BLOCK)


def looks_multi_step(text: str) -> bool:
    """至少两步，或长到单动作兜不住：这种活不能再按单动作糊弄。"""
    t = (text or "").strip()
    if not t:
        return False
    if _MULTI_CONNECTOR.search(t):
        return True
    if len(t) >= 22:
        return True
    return len(_DESKTOP_VERB.findall(t)) >= 2


def _is_fast_chain(text: str) -> bool:
    t = (text or "").strip()
    return bool(looks_multi_step(t) and len(t) <= 24 and not _FAST_CHAIN_BLOCK.search(t))


# ---------------------------------------------------------------- 意图分类
def classify(text: str) -> list[str]:
    """把一句话归到一个或多个车道（分类信号单源，供工具子集预筛和兜底强制选择复用）。

    车道：desktop_single / desktop_multi / memory / schedule / system / chat。
    多意图时并列返回；拿不准的句子最后由 schemas_for 保留元工具，绝不挡能力入口。
    """
    t = (text or "").strip()
    if not t:
        return ["chat"]
    cats: list[str] = []
    if SCHEDULE_RE.search(t):
        cats.append("schedule")
    if MEMORY_RE.search(t) or FORGET_RE.search(t):
        cats.append("memory")
    if SYSTEM_RE.search(t):
        cats.append("system")
    if _DESKTOP_VERB.search(t):
        cats.append("desktop_multi" if looks_multi_step(t) else "desktop_single")
    if not cats:
        cats.append("chat")
    return cats


def _parse_pipeline_state(text: str) -> dict:
    """从 freefall.cli pipeline --json 的 stdout 里取出最后那段 JSON。"""
    s = text or ""
    idx = s.rfind("\n{")
    if idx < 0:
        idx = s.find("{")
    if idx < 0:
        return {}
    try:
        return json.loads(s[idx:].strip())
    except Exception:  # noqa: BLE001
        return {}


def _dispatch_single(text: str, dry_run: bool, timeout: int, tail: int = 1500) -> dict:
    args = ["dispatch", "screen", text, "--json"]
    if not dry_run:
        args.append("--live")
    res = _ff(args, timeout=timeout, tail=tail)
    res["text"] = text
    res["dry_run"] = dry_run
    res["route"] = "dispatch"
    body = res.get("output") or ""
    data = None
    idx = body.find("{")
    if idx >= 0:
        try:
            data = json.loads(body[idx:])
        except Exception:  # noqa: BLE001
            data = None
    if isinstance(data, dict):
        res["channel"] = data.get("channel") or ""
        meta = data.get("meta") or {}
        status = meta.get("status") or ""
        if status:
            res["status"] = status
        # 视觉车道「跑满轮数 / 未确认 / 反问」不等于做成；以前 controller 把它们都算 ok=True，
        # 导致工具明明没做成、大脑却照着回复「已经打开了」。这里按实战口径改成失败。
        if not dry_run and res["channel"] == "freefall-screen" and status in {"max_turns", "unverified", "asked"}:
            res["ok"] = False
            res["unverified"] = True
            res["error"] = f"Freefall 视觉车道没有确认做完（状态：{status}），不能当作已成功"
        if res.get("ok") and res["channel"] == "instant-local":
            detail = data.get("output") or ""
            if "Launched" in detail or "Opened shortcut" in detail:
                res["confirm"] = "started-not-confirmed"
    elif res.get("ok") and "Launched" in body:
        res["confirm"] = "started-not-confirmed"
    return res


def _try_fast_chain(text: str, dry_run: bool) -> dict | None:
    """短动作链先试 Freefall 本地 instant-chain（约 2~4 秒）；没命中返回 None。"""
    res = _dispatch_single(text, dry_run, timeout=25, tail=3000)
    body = res.get("output") or ""
    if res.get("ok") and ("instant-chain" in body or '"chain"' in body):
        res["route"] = "dispatch-chain"
        return res
    return None


def desktop_task(text: str, dry_run: bool = False, timeout: int = 480,
                 force_pipeline: bool = False, **_):
    """多步桌面任务：短链先走 instant-chain，其余交给 Freefall 七帽流水线。

    `force_pipeline=True` 用于快路径刚刚失败后的回退，避免同一个短链试两遍。
    """
    if not (text or "").strip():
        return {"ok": False, "error": "没有给桌面任务", "route": "pipeline"}
    if not force_pipeline and _is_fast_chain(text):
        got = _try_fast_chain(text, dry_run)
        if got:
            got["upgraded_from"] = "desktop_task"
            return got
    args = ["pipeline", text, "--json"]
    if dry_run:
        args.append("--dry-run")
    env = {"FREEFALL_TTS": "0"}
    # 计划走纯文字小队（编号步骤）；不开 --crew-tools，避免模型把「TOOL: uia.list」
    # 当成计划步骤写进 build，实测会整轮跑偏。单步失败仍由 Freefall 自己的视觉车道兜底。
    raw = _ff_raw(args, timeout=timeout, env=env)
    out = {
        "ok": bool(raw.get("ok")), "rc": raw.get("rc"), "sec": raw.get("sec"),
        "text": text, "dry_run": bool(dry_run), "route": "pipeline",
    }
    st = _parse_pipeline_state(raw.get("output") or "")
    if st:
        out["dir"] = st.get("dir") or ""
        out["stage"] = st.get("stage") or ""
        out["exit"] = st.get("exit")
        stages = st.get("stages") or {}
        tri = (stages.get("triage") or [{}])[0]
        out["decision"] = tri.get("decision") or ""
        out["why"] = tri.get("why") or ""
        out["steps"] = [
            {
                "step": r.get("step") or "",
                "ok": bool(r.get("ok")),
                "channel": r.get("channel") or "",
                "sec": r.get("secs") or r.get("sec"),
                "output": (r.get("output") or "")[:400],
                "error": (r.get("error") or None),
            }
            for r in (stages.get("build") or [])
        ]
        if out["decision"] == "direct":
            out["steps"] = out["steps"][-1:]
        else:
            plan_rec = (stages.get("plan") or [{}])[-1]
            out["plan"] = (plan_rec.get("text") or "")[:1200]
            review = (stages.get("review") or [{}])[-1]
            out["verdict"] = review.get("verdict") or ""
            close = (stages.get("close") or [{}])[-1]
            out["receipt"] = close.get("receipt") or ""
        if not out["ok"]:
            blocked = st.get("blocked") or {}
            errs = [s.get("error") for s in out["steps"] if s.get("error")]
            out["error"] = raw.get("error") or blocked.get("why") or (errs[-1] if errs else None) \
                or f"流水线停在 {out.get('stage') or '中途'}"
    else:
        out["output"] = (raw.get("output") or "")[-1200:]
        out["error"] = raw.get("error") or "Freefall 流水线没有返回 JSON"
    return out


def control_desktop(text: str, dry_run: bool = False, timeout: int = 120, **_):
    """单步走 Freefall dispatch；短动作链先试 instant-chain，失败再升七帽流水线。

    实测口径：instant 0.1~1.5 秒、instant-chain 约 2 秒、视觉车道 45~52 秒。
    单步预算 120 秒；多步流水线单独放宽到 480 秒（小队规划/评审慢时也够用）。
    """
    fast_err = None
    if _is_fast_chain(text):
        got = _try_fast_chain(text, dry_run)
        if got:
            got["upgraded_from"] = "control_desktop"
            return got
        fast_err = "未命中 instant-chain"

    if looks_multi_step(text):
        out = desktop_task(text, dry_run=dry_run, timeout=max(int(timeout or 120), 480),
                           force_pipeline=True)
        out["upgraded_from"] = "control_desktop"
        if not out.get("ok") and fast_err:
            out["error"] = f"快路径没走通（{fast_err}）；流水线：{out.get('error')}"
        return out
    return _dispatch_single(text, dry_run, timeout=timeout)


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
    """when 用 YYYY-MM-DD HH:MM；到点前 5 分钟提醒。日程挂在当前账号名下。"""
    items = _load_sched()
    item = {"id": f"s{int(time.time())}", "when": when, "what": what, "done": False,
            "owner": ACTOR.get("name") or "",
            "created": time.strftime("%Y-%m-%d %H:%M")}
    items.append(item)
    _save_sched(items)
    return {"ok": True, "item": item, "total": len(items)}


def list_schedule(**_):
    who = ACTOR.get("name") or ""
    items = [i for i in _load_sched()
             if not i.get("done") and (not i.get("owner") or i.get("owner") == who)]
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
def _remember_scope(fact: str, scope: str | None) -> str:
    """没写明 scope 时的默认口径：认得出是谁 → 私人；没账号/没认出 → 共享。"""
    text = fact or ""
    if scope in ("shared", "private"):
        return scope
    if any(w in text for w in ("大家", "所有人", "共享", "公共约定", "都要遵守", "谁都要")):
        return "shared"
    if any(w in text for w in ("只有我", "别告诉", "不要告诉", "私下", "秘密")):
        return "private"
    return "private" if (ACTOR.get("name") or "") else "shared"


def remember(fact: str, scope: str | None = None, **_):
    from jd import mem as memmod

    who = ACTOR.get("name") or ""
    sc = _remember_scope(fact, scope)
    if sc == "private" and not who:
        sc = "shared"                 # 没账号可挂的私卡会变成谁都看不见，降级为共享
    got = memmod.mem().put(kind="fact", text=fact, topic="事实",
                           scope=sc, owner=(who if sc == "private" else ""))
    return {"ok": bool(got.get("ok")), "remembered": fact, "id": got.get("id"),
            "scope": sc, "owner": who if sc == "private" else "",
            "deduped": bool(got.get("deduped")), "error": got.get("error")}


def recall(query: str = "", **_):
    from jd import mem as memmod

    who = ACTOR.get("name") or ""
    m = memmod.mem()
    if query:
        rows = m.search(query, k=8, kind="fact", viewer=who)
        return {"ok": True, "items": [{"fact": r["title"], "score": r["score"]} for r in rows],
                "total": len(rows)}
    facts = [c for c in m.cards if c.kind == "fact" and c.visible_to(who)]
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
        "description": "在用户电脑上真的动手做单个动作：打开程序、点击、输入文字、按键、滚动、关掉窗口。"
                       "只要用户要操作桌面就必须调工具，不许自己编造结果。"
                       "如果一句话里有两步以上（然后/接着/再/并打开/先…再…）会自动转给 desktop_task。",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string", "description": "一句桌面指令，例如「打开计算器」「点击开始」「关掉记事本」"},
            "dry_run": {"type": "boolean", "description": "true 只演练不动桌面，默认 false"}},
            "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "desktop_task",
        "description": "多步桌面任务：先分步计划，再逐步执行并核对（打开→输入→点击→核对，跨应用或一句里有‘然后/接着/再/并/搜索/确认’）。"
                       "两步以上必须调用这个，不要因为步骤多就拒绝；它会返回每一步成功与否和最终回执。",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string", "description": "完整的多步任务，例如「打开浏览器，搜索今天天气，然后核对搜索结果」"},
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
        "description": "记住一件长期有用的事（偏好、习惯、事实）。scope=private 只给当前说话账号看；"
                       "scope=shared 所有人都能用（公共约定、大家都要知道的事）。个人的事默认 private。",
        "parameters": {"type": "object", "properties": {
            "fact": {"type": "string"},
            "scope": {"type": "string", "enum": ["private", "shared"],
                      "description": "private=当前账号独有；shared=共享给所有账号"}},
            "required": ["fact"]}}},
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
        "name": "now",
        "description": "查当前日期时间（系统已在提示里给过时间，只有用户明确追问时点才用）。",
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
    "desktop_task": desktop_task,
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


# 车道 → 核心工具名（预筛子集用；核心工具排前，动态能力工具在后并入）
_CATEGORY_TOOLS: dict[str, list[str]] = {
    "desktop_single": ["control_desktop", "desktop_logs"],
    "desktop_multi": ["desktop_task", "desktop_logs"],
    "memory": ["remember", "recall", "forget"],
    "schedule": ["add_schedule", "list_schedule"],
    "system": ["system_status", "now"],
    # 闲聊不预筛掉桌面（动手是高频、拿不准就让模型自选），只隔离记忆/日程/系统工具
    "chat": ["control_desktop", "desktop_task", "desktop_logs"],
}
# 元工具任何车道都带上：缺能力登记入口 / 能力管理不能被预筛挡掉
_META_TOOLS = ["note_cannot_do", "manage_abilities"]


def _ability_schemas() -> list[dict]:
    try:
        from jd import abilities

        extra, _ = abilities.tools()
        return list(extra)
    except Exception:
        return []


def schemas_for(categories: list[str] | str) -> list[dict]:
    """按车道给工具子集；拿不准/chat 也保留元工具。动态能力工具全部并入，不挡扩展。"""
    if isinstance(categories, str):
        categories = [categories]
    names: list[str] = []
    for cat in categories:
        for n in _CATEGORY_TOOLS.get(cat, []):
            if n not in names:
                names.append(n)
    for n in _META_TOOLS:
        if n not in names:
            names.append(n)
    by_name = {(t.get("function") or {}).get("name"): t for t in SCHEMAS}
    out = [by_name[n] for n in names if n in by_name]
    have = {t["function"]["name"] for t in out}
    out += [t for t in _ability_schemas() if (t.get("function") or {}).get("name") not in have]
    return out


def schemas() -> list[dict]:
    """露给大模型的完整工具清单：核心的 + 已装能力带进来的。能力写坏了不影响核心。"""
    out = list(SCHEMAS)
    have = {(t.get("function") or {}).get("name") for t in out}
    out += [t for t in _ability_schemas() if (t.get("function") or {}).get("name") not in have]
    return out


def log_routing(record: dict) -> None:
    """工具选择留痕：车道、候选集、最终调谁、是否兜底/强制/改道，落 memory/tool-routing.jsonl。"""
    try:
        p = config.plan("memory") / "tool-routing.jsonl"
        rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **record}
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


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
    base = ("单个桌面动作走 control_desktop；两步以上、带然后/接着/再/并/搜索/核对，"
            "或跨应用的任务一律走 desktop_task（七帽流水线，分步计划+逐步执行+核对）。"
            "日程走 add_schedule（when 用 YYYY-MM-DD HH:MM）；"
            "要记住的事走 remember（个人偏好/私事传 scope=private，公共约定/大家都要知道的传 scope=shared），"
            "用户让忘掉的走 forget。工具返回 ok=false 时，如实告诉用户哪一步失败。"
            "没有任何工具能做到的事，先 note_cannot_do 记一笔再老实说做不到。")
    try:
        from jd import abilities

        extra = abilities.hint()
        if extra:
            base += "\n" + extra
    except Exception:
        pass
    return base
