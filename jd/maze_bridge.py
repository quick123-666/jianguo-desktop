"""贾建国的迷宫统一入口桥接层：每次有效语音指令都先过 maze-solver MCP，不靠模型自觉。

三档分工：
- M0 非桌面动作：调用 maze_run(is_desktop_action=False) 留 0-LLM 直通 trace，随后走原非桌面技能/大脑；
- M1 熟路断点续搜：命中技能或单动作快链作为 initial_plan 交给 maze_run，失败由迷宫在预算内换岔路，
  已通过的步骤绝不重跑（治原技能回放失败后前 N-1 步被 brain.chat 从头重做一遍的状态失忆）；
- M2 探索：迷宫内 LLM 只出候选岔路，权限、不可逆拦截、出口探针、重复封禁与 L2 窗口回收全由引擎强制执行。
"""
from __future__ import annotations

import re
import threading

from jd import skills, tools
from jd.mcp_client import McpClient, default_server_root

_CLIENT = None
_CLIENT_KEY = None
_CLIENT_LOCK = threading.Lock()

_QUESTION_RE = re.compile(r"^\s*(怎么|如何|为什么|为啥|是什么|什么叫|会不会|能不能介绍一下)")
_DESKTOP_VERB_RE = re.compile(
    r"(打开|启动|关闭|关掉|点击|点开|输入|打字|按下|按一下|滚动|切换|最小化|最大化|切换到|重启|关机|注销)"
)
_IRREVERSIBLE_RE = re.compile(r"(Remove-Item|rm\s+-rf|不可逆|删除目录|删除文件|格式化|发邮件|发送邮件)")


def is_desktop_command(cmd: str) -> bool:
    t = (cmd or "").strip()
    if not t or _QUESTION_RE.search(t):
        return False
    return bool(_DESKTOP_VERB_RE.search(t))


def get_client(app) -> McpClient:
    global _CLIENT, _CLIENT_KEY
    mcfg = (getattr(app, "cfg", None) or {}).get("maze") or {}
    root = mcfg.get("server_root") or default_server_root()
    home = mcfg.get("home") or ""
    key = (root, home)
    with _CLIENT_LOCK:
        if _CLIENT is not None and _CLIENT_KEY == key:
            return _CLIENT
        if _CLIENT is not None:
            try:
                _CLIENT.close()
            except Exception:
                pass
        _CLIENT = McpClient(root=root, home=home or None, startup_timeout=10.0)
        _CLIENT_KEY = key
        return _CLIENT


def _normalize_cmd(cmd: str) -> str:
    """把泛称「打开/启动浏览器」落到本机默认的豆包浏览器，避免 Freefall 对泛称超时。"""
    t = (cmd or "").strip()
    m = re.match(r"^(?:(?:请|麻烦|帮我|拜托|劳驾)\s*)*(打开|启动)\s*(?:一下)?\s*(?:默认)?浏览器\s*[吧啊呀]?$", t)
    if m:
        return f"{m.group(1)}豆包浏览器"
    return t


def _auto_expect(cmd: str) -> list:
    if "打开" not in cmd and "启动" not in cmd:
        return []
    if "记事本" in cmd:
        return [{"type": "window_exists", "title": "记事本"}]
    if "计算器" in cmd:
        return [{"type": "window_exists", "title": "计算器"}]
    if "任务管理器" in cmd:
        return [{"type": "process_running", "name": "Taskmgr"}]
    if "豆包浏览器" in cmd:
        return [{"type": "window_exists", "title": "豆包浏览器"}]
    if "画图" in cmd:
        return [{"type": "window_exists", "title": "画图"}]

    m = re.match(r"^\s*(?:(?:请|麻烦|帮我|帮我一下|拜托|劳驾)\s*)*(?:打开|启动)\s*(.*)$", cmd)
    if not m:
        return []
    rest = m.group(1).strip()
    rest = re.sub(r"^(?:一下|下)\s*", "", rest)
    rest = re.sub(r"(?:吧|啊|呀|呗|哦|嘛|好吗|谢谢|[\s。.!！?？\"'“”])+$", "", rest).strip()
    if not rest or len(rest) > 30:
        return []
    if re.search(r"(然后|接着|并且|给|发消息|发送|输入|点击|关闭|关掉|删除)", rest):
        return []
    if rest in ("浏览器", "默认浏览器"):
        rest = "豆包浏览器"
    return [{"type": "window_exists", "title": rest}]


def _skill_plan(sk: dict | None, cmd: str):
    if not sk or not sk.get("steps"):
        return [{"kind": "freefall", "text": cmd}], False
    steps = sk["steps"]
    if not all(s.get("tool") in ("control_desktop", "desktop_task") for s in steps):
        # 含非桌面工具（如日程/记忆）的混合技能不进 Freefall 迷宫，避免桥接错层执行
        return None, False
    plan = []
    for s in steps:
        txt = str((s.get("args") or {}).get("text") or cmd).strip()
        plan.append({"kind": "freefall", "text": txt})
    return plan, True


def _allow_pipeline_fallback(app, cmd: str, res: dict, role: str) -> bool:
    mcfg = (getattr(app, "cfg", None) or {}).get("maze") or {}
    if not mcfg.get("pipeline_fallback", True):
        return False
    if role != "owner" or res.get("dry_run"):
        return False
    if res.get("status") == "denied" or res.get("blocked"):
        return False
    err = str(res.get("error") or "")
    if _IRREVERSIBLE_RE.search(err):
        return False
    return tools.looks_multi_step(cmd)


def iteration_summary(app, task: str | None = None, action: str = "pool") -> dict:
    """经 MCP maze_iterate 查询学科树公式迭代池（供贾建国状态查询或上层诊断调用）。"""
    mcfg = (getattr(app, "cfg", None) or {}).get("maze") or {}
    args = {"action": action, "domain": str(mcfg.get("domain") or "jianguo")}
    if task:
        args["task"] = task
    try:
        return get_client(app).call_tool("maze_iterate", args, timeout=15)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def run_entry(app, cmd: str) -> bool:
    """返回 True 表示已由迷宫入口处理完（含如实播报失败）；False 表示交回原 M0 技能/大脑车道。"""
    try:
        mcfg = (getattr(app, "cfg", None) or {}).get("maze") or {}
        if not mcfg.get("enabled", True):
            return False
        cmd = _normalize_cmd((cmd or "").strip())
        if not cmd:
            return False
        role = getattr(app, "actor_role", None) or tools.ACTOR.get("role") or "owner"
        if role not in ("owner", "member", "guest"):
            role = "guest"
        domain = str(mcfg.get("domain") or "jianguo")

        # ---- M0：非桌面动作过统一入口登记（0 LLM）后走原零 token 技能回放或大脑 ----
        if not is_desktop_command(cmd):
            try:
                cli = get_client(app)
                r = cli.call_tool("maze_run", {
                    "task": cmd, "is_desktop_action": False, "domain": domain, "role": role,
                }, timeout=15)
                app.log(f"[maze] M0 直通 status={r.get('status')} llm={r.get('llm_calls')} trace={r.get('trace_id')}")
            except Exception as exc:
                app.log(f"[maze] M0 登记异常不阻塞对话 {type(exc).__name__}: {exc}")
            return False

        # ---- 桌面动作：M1/M2 全部走 MCP maze_run ----
        budget = {
            "max_depth": int(mcfg.get("max_depth", 4)),
            "branch_k": int(mcfg.get("branch_k", 3)),
            "max_llm_calls": int(mcfg.get("max_llm_calls", 4)),
            "max_seconds": float(mcfg.get("max_seconds", 90)),
        }
        if role != "owner":
            budget["max_llm_calls"] = 0

        sk = None
        initial_plan, from_skill = None, False
        if role == "owner":
            try:
                sk = skills.match(cmd)
            except Exception:
                sk = None
            initial_plan, from_skill = _skill_plan(sk, cmd)
        if initial_plan is None:
            initial_plan = [{"kind": "freefall", "text": cmd}]

        lcfg = (getattr(app, "cfg", None) or {}).get("llm") or {}
        llm_cfg = {k: lcfg[k] for k in ("base_url", "model", "key_env") if lcfg.get(k)}
        payload = {
            "task": cmd, "domain": domain, "role": role, "is_desktop_action": True,
            "initial_plan": initial_plan, "expect": _auto_expect(cmd),
            "use_llm": bool(role == "owner" and mcfg.get("use_llm", True)),
            "budget": budget, "llm_config": llm_cfg,
            "use_iter": bool(mcfg.get("use_iter", True)),
            "explore_policy": str(mcfg.get("explore_policy") or "evpi"),
        }
        if mcfg.get("server_root"):
            payload.setdefault("default_kind", "freefall")

        app.log(f"[maze] 进入迷宫 lane=desktop-maze initial_plan={len(initial_plan)} role={role} budget={budget}")
        try:
            client = get_client(app)
            res = client.call_tool("maze_run", payload, timeout=budget["max_seconds"] + 45)
        except Exception as exc:
            app.log(f"[maze] MCP 调用异常降级原车道 {type(exc).__name__}: {exc}")
            return False

        status = res.get("status")
        elapsed = float(res.get("elapsed_sec") or 0.0)
        nsteps = len(res.get("path") or [])
        app.log(f"[maze] 结果 status={status} ok={res.get('ok')} mode={res.get('mode')} "
                f"path={nsteps} attempts={res.get('attempts')} llm={res.get('llm_calls')} "
                f"dead_preload={len(res.get('dead_preloaded_sigs') or [])} "
                f"evpi_skip={res.get('evpi_skipped')} trace={res.get('trace_id')}")

        if status == "solved" and res.get("ok") is True:
            if sk and from_skill:
                try:
                    skills.mark(sk["id"], True, elapsed)
                except Exception:
                    pass
            # 胜出的免费桌面路径同时喂给贾建国技能层（仅成功才沉淀）
            try:
                if res.get("path"):
                    learn_steps = []
                    for s in res["path"]:
                        a = s.get("action") or {}
                        t = a.get("text") or a.get("command") or ""
                        if a.get("kind", "freefall") == "freefall" and t:
                            learn_steps.append({"tool": "control_desktop", "args": {"text": t}})
                    if learn_steps and not (sk and from_skill):
                        skills.learn(cmd, learn_steps, True, elapsed)
            except Exception as exc:
                app.log(f"[maze] 技能沉淀失败不影响播报：{type(exc).__name__}: {exc}")
            attempts = int(res.get("attempts") or nsteps)
            if attempts > nsteps:
                reply = f"做好了：{cmd}。用时 {elapsed:.1f} 秒。"
            else:
                reply = f"做好了：{cmd}。用时 {elapsed:.1f} 秒。"
            app._reply_out(reply)
            return True

        # 桌面被其他进程/会话占用
        if res.get("blocked") == "desktop_busy":
            app._reply_out("桌面上另一个任务还在跑，我先不跟它抢，等它停下你再喊我。")
            return True

        if sk and from_skill:
            try:
                skills.mark(sk["id"], False, elapsed)
            except Exception:
                pass

        # 非主人权限拒绝 / 策略或不可逆拒绝：绝不兜底升级，如实说明
        if role != "owner":
            app.log(f"[maze] 权限拦截 role={role} status={status} blocked={res.get('blocked')} trace={res.get('trace_id')}")
            app._reply_out(f"「{getattr(app, 'actor', '') or '这位朋友'}」没有动手权限，只有主人能让我操作桌面。")
            return True

        if _allow_pipeline_fallback(app, cmd, res, role):
            app.log("[maze] 迷宫内未走通，按配置兜底 Freefall 七帽流水线（多步分支）")
            try:
                pr = tools.desktop_task(cmd, timeout=480)
            except Exception as exc:
                pr = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            if pr.get("ok"):
                app._reply_out(f"做好了：{cmd}。")
                return True
            app._reply_out(f"这次没做成：{cmd}。我已经停下来了。")
            return True

        reason = res.get("error") or status or "未找到出口"
        app._reply_out(f"这次没做成：{cmd}。我已经停下来了。")
        app.log(f"[maze] 未达成原因：{reason}")
        return True
    except Exception as exc:
        try:
            app.log(f"[err] 迷宫入口异常降级原车道 {type(exc).__name__}: {exc}")
        except Exception:
            pass
        return False
