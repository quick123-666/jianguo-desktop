"""贾建国接独立 maze-solver MCP 的接线考卷（每次有效指令必过迷宫入口）。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import pathlib
import sys
import time

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jd import brain, config, main as jdmain, tools  # noqa: E402

MAZE_ROOT = ROOT.parent / "maze-solver"


def _mc():
    try:
        from jd import mcp_client as mc
        return mc
    except ImportError as exc:
        pytest.fail(f"mcp_client 未实现：{exc}")


def _mb():
    try:
        from jd import maze_bridge as mb
        return mb
    except ImportError as exc:
        pytest.fail(f"maze_bridge 未实现：{exc}")


class FakeBrain:
    def __init__(self):
        self.calls = []

    def chat(self, text, speaker=None, role=None):
        self.calls.append(text)
        return f"大脑回复：{text}", []


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def call_tool(self, name, args, timeout=120):
        self.calls.append((name, dict(args)))
        return self.response(name, args) if callable(self.response) else dict(self.response)

    def close(self):
        pass


def _cfg(tmp_path, **over):
    m = {"enabled": True, "max_depth": 3, "branch_k": 2, "max_llm_calls": 2,
         "max_seconds": 20, "pipeline_fallback": False}
    m.update(over)
    return {"name": "先生", "speak": False, "maze": m,
            "llm": {"base_url": "http://127.0.0.1:9", "model": "glm-4-flash", "key_env": "ZHIPU_API_KEY"}}


def _desk(monkeypatch, cfg, client, role="owner"):
    mb = _mb()
    monkeypatch.setattr(mb, "get_client", lambda app: client)
    monkeypatch.setattr(mb.skills, "match", lambda *a, **k: None)
    monkeypatch.setattr(mb.skills, "mark", lambda *a, **k: {})
    monkeypatch.setattr(mb.skills, "learn", lambda *a, **k: {"learned": False})
    pipe_calls = []
    monkeypatch.setattr(mb.tools, "desktop_task",
                        lambda *a, **k: pipe_calls.append((a, k)) or {"ok": False, "error": "spy-pipeline"})
    d = jdmain.Desk.__new__(jdmain.Desk)
    d.cfg = cfg
    d.voice = False
    d.bar = None
    d.hist = []
    d._buf = np.zeros(0, dtype=np.float32)
    d.start_f, d.sil, d.until = None, 0, 0.0
    d.actor, d.actor_role = ("陌生人", role) if role != "owner" else ("贾建国", role)
    d.brain = FakeBrain()
    d.logs, d.speeches = [], []
    d.log = lambda s: d.logs.append(str(s))
    d._reply_out = lambda msg: d.speeches.append(msg)
    d._state = lambda *a: None
    d._sub = lambda *a: None
    d._speak = lambda *a: None
    d._pipe_calls = pipe_calls
    return d


def test_mcp_client_real_stdio_handshake_and_six_tools(tmp_path):
    """[positive] McpClient 用真实子进程 stdio 握手并列到 6 个迷宫工具"""
    mc = _mc()
    cli = mc.McpClient(root=str(MAZE_ROOT), home=str(tmp_path / "mhome"), startup_timeout=10.0)
    try:
        tools_resp = cli.request("tools/list", {}, timeout=10)
        names = {t["name"] for t in tools_resp.get("tools", [])}
        assert {"maze_run", "maze_start", "maze_step", "maze_verify", "maze_close", "maze_status"} <= names
        st = cli.call_tool("maze_status", {"domain": "itest"}, timeout=10)
        assert st["ok"] is True
    finally:
        cli.close()


def test_m0_non_desktop_passes_maze_and_reaches_brain(tmp_path, monkeypatch):
    """[positive] 非桌面闲聊也真实经过 MCP maze_run（M0 直通 0 LLM 留 trace），随后才走大脑"""
    home = tmp_path / "mhome"
    cli = _mc().McpClient(root=str(MAZE_ROOT), home=str(home), startup_timeout=10.0)
    d = _desk(monkeypatch, _cfg(tmp_path), cli)
    try:
        d._command("今天星期几")
    finally:
        cli.close()
    assert d.brain.calls == ["今天星期几"], f"非桌面应交给大脑：{d.brain.calls}"
    traces = [json.loads(p.read_text(encoding="utf-8")) for p in (home / "traces").glob("mz-*.json")]
    assert any(t.get("mode") == "M0" and t.get("status") == "passthrough" and t.get("llm_calls") == 0 for t in traces), traces


def test_m1_solved_desktop_never_reaches_brain(tmp_path, monkeypatch):
    """[positive] 桌面任务在迷宫判 solved 后直接播报完成，不再落进 brain.chat 重复执行"""
    res = {"ok": True, "status": "solved", "mode": "M1", "elapsed_sec": 1.5, "trace_id": "mz-t1",
           "path": [{"action": {"kind": "freefall", "text": "打开记事本"}, "ok": True}]}
    cli = FakeClient(res)
    d = _desk(monkeypatch, _cfg(tmp_path), cli)
    d._command("打开记事本")
    assert d.brain.calls == [], f"迷宫已做成还进了大脑：{d.brain.calls}"
    assert len(cli.calls) == 1 and cli.calls[0][0] == "maze_run"
    payload = cli.calls[0][1]
    assert payload["is_desktop_action"] is True and payload["role"] == "owner"
    assert payload.get("domain") == "jianguo"
    assert d.speeches and "做好" in d.speeches[-1]


def test_m1_skill_replay_sends_step_texts_and_marks(tmp_path, monkeypatch):
    """[positive] 命中多步桌面技能时转 M1 initial_plan，保留各步自身指令文本并回填技能成功次数"""
    mb = _mb()
    sk = {"id": "sk-itest", "title": "两步", "status": "draft", "score": 9.0, "ok": 2, "fail": 0,
          "steps": [{"tool": "control_desktop", "args": {"text": "打开记事本"}},
                    {"tool": "control_desktop", "args": {"text": "在记事本里输入你好"}}]}
    monkeypatch.setattr(mb.skills, "match", lambda *a, **k: sk)
    marks = []
    monkeypatch.setattr(mb.skills, "mark", lambda sid, ok, sec=0.0: marks.append((sid, ok)))
    monkeypatch.setattr(mb.skills, "learn", lambda *a, **k: {"learned": False})
    pipe_calls = []
    monkeypatch.setattr(mb.tools, "desktop_task", lambda *a, **k: pipe_calls.append(1))
    res = {"ok": True, "status": "solved", "mode": "M1", "elapsed_sec": 2.0, "trace_id": "mz-t2",
           "path": [{"action": {"kind": "freefall", "text": "打开记事本"}, "ok": True},
                    {"action": {"kind": "freefall", "text": "在记事本里输入你好"}, "ok": True}]}
    cli = FakeClient(res)
    monkeypatch.setattr(mb, "get_client", lambda app: cli)
    d = jdmain.Desk.__new__(jdmain.Desk)
    d.cfg, d.voice, d.bar, d.hist = _cfg(tmp_path), False, None, []
    d._buf = np.zeros(0, dtype=np.float32)
    d.start_f, d.sil, d.until = None, 0, 0.0
    d.actor, d.actor_role = "贾建国", "owner"
    d.brain, d.logs, d.speeches = FakeBrain(), [], []
    d.log = lambda s: d.logs.append(str(s))
    d._reply_out = lambda msg: d.speeches.append(msg)
    d._state = d._sub = d._speak = lambda *a: None

    d._command("打开记事本并输入你好")
    assert d.brain.calls == []
    assert marks and marks[0] == ("sk-itest", True), marks
    plan = cli.calls[0][1].get("initial_plan") or []
    assert len(plan) == 2, f"应传两步熟路计划：{plan}"
    assert plan[0]["text"] == "打开记事本" and plan[1]["text"] == "在记事本里输入你好", plan


def test_guest_desktop_blocked_by_real_mcp_without_fallback(tmp_path, monkeypatch):
    """[positive] 非主人桌面指令真过 MCP 引擎被 policy 拦截，不进大脑、不走流水线兜底"""
    home = tmp_path / "mhome"
    cli = _mc().McpClient(root=str(MAZE_ROOT), home=str(home), startup_timeout=10.0)
    d = _desk(monkeypatch, _cfg(tmp_path, pipeline_fallback=True), cli, role="guest")
    try:
        d._command("打开记事本")
    finally:
        cli.close()
    assert d.brain.calls == [] and d._pipe_calls == []
    traces = [json.loads(p.read_text(encoding="utf-8")) for p in (home / "traces").glob("mz-*.json")]
    assert traces and all(t.get("ok") is False and t.get("status") != "solved" for t in traces), traces
    assert d.speeches and ("权限" in d.speeches[-1] or "主人" in d.speeches[-1]), d.speeches


def test_maze_failure_cannot_be_reported_as_success(tmp_path, monkeypatch):
    """[negative] 迷宫返回 not_found 时严禁播报做成，且不能悄悄落进 brain.chat 从头再做一遍"""
    cli = FakeClient({"ok": False, "status": "not_found", "attempts": 3, "llm_calls": 1,
                      "path": [], "error": "全失败", "trace_id": "mz-fail"})
    d = _desk(monkeypatch, _cfg(tmp_path, pipeline_fallback=False), cli)
    d._command("打开记事本")
    assert d.brain.calls == []
    assert d.speeches and "没做成" in d.speeches[-1], d.speeches
    assert "做好" not in d.speeches[-1] and "搞定" not in d.speeches[-1]


def test_policy_denied_never_falls_back_to_pipeline(tmp_path, monkeypatch):
    """[negative] 权限或不可逆拒绝绝不触发七帽流水线兜底升级"""
    cli = FakeClient({"ok": False, "status": "denied", "blocked": None, "attempts": 0,
                      "error": "不可逆或策略禁止", "path": [], "trace_id": "mz-den"})
    d = _desk(monkeypatch, _cfg(tmp_path, pipeline_fallback=True), cli)
    handled = _mb().run_entry(d, "关掉记事本")
    assert handled is True
    assert d._pipe_calls == [], f"拒绝场景竟调用了流水线：{d._pipe_calls}"


def test_dead_mcp_server_raises_bounded_and_bridge_degrades(tmp_path):
    """[negative] MCP 服务端起不来时有界超时报 McpClientError，close 幂等"""
    mc = _mc()
    bad_root = tmp_path / "empty_root"
    bad_root.mkdir()
    cli = mc.McpClient(root=str(bad_root), home=str(tmp_path / "h"), startup_timeout=2.5)
    t0 = time.time()
    with pytest.raises(mc.McpClientError):
        cli.call_tool("maze_status", {}, timeout=4.0)
    assert time.time() - t0 < 12.0
    cli.close()
    cli.close()


def test_secret_api_key_never_written_to_trace_or_audit(tmp_path):
    """[negative] 传给 maze_run 的 api_key 严禁出现在任何 trace / 审计 / map 文件里"""
    home = tmp_path / "mhome"
    secret = "SK-SECRET-DO-NOT-LOG-987654"
    cli = _mc().McpClient(root=str(MAZE_ROOT), home=str(home), startup_timeout=10.0)
    try:
        cli.call_tool("maze_run", {
            "task": "密钥落盘检查", "use_llm": True,
            "initial_plan": [{"kind": "shell", "command": "exit 3"}],
            "budget": {"max_llm_calls": 1, "max_seconds": 15},
            "llm_config": {"base_url": "http://127.0.0.1:9", "api_key": secret},
        }, timeout=30)
    finally:
        cli.close()
    files = [p for p in home.rglob("*") if p.is_file()]
    assert files
    for p in files:
        assert secret not in p.read_text(encoding="utf-8", errors="replace"), f"密钥泄漏到 {p}"


def test_brain_repeated_identical_failure_circuit_break(tmp_path, monkeypatch):
    """[negative] 大脑车道同一工具同一参数连续失败 2 次即熔断，不许原地打转打满轮数"""
    cfg = config.load()
    monkeypatch.setattr(brain.Brain, "_load_dialog", lambda self, *a, **k: [])
    monkeypatch.setattr(brain.Brain, "_load_facts", lambda self, *a, **k: {})
    monkeypatch.setattr(brain.Brain, "_memory_block", lambda self, *a, **k: "")
    monkeypatch.setattr(brain.Brain, "_note_focus", lambda self, *a, **k: None)
    n = {"c": 0}
    def _fail(name, args):
        n["c"] += 1
        return {"ok": False, "error": "权限拒绝-测试桩"}
    monkeypatch.setattr(brain.tools, "call", _fail)

    class Looper(brain.Brain):
        def _post(self, messages, use_tools=True, force_tool=None):
            return {"choices": [{"message": {"content": "", "tool_calls": [
                {"id": f"c{n['c']}", "type": "function",
                 "function": {"name": "control_desktop", "arguments": '{"text": "打开X"}'}}]}}]}

    b = Looper(cfg)
    b.history = []
    reply, trace = b.chat("打开X")
    assert n["c"] == 2 and len(trace) == 2, f"应在第 2 次相同失败即停：n={n['c']} trace={len(trace)}"
    assert "没成功" in reply or "停" in reply, reply


def test_desktop_busy_mutex_returns_busy_and_no_brain_retry(tmp_path, monkeypatch):
    """[negative] 另一个进程持有桌面互斥锁时，迷宫返回 desktop_busy，贾建国如实播报且不重做"""
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    h = k32.CreateMutexW(None, False, r"Local\MazeSolverDesktopLock")
    assert h and k32.WaitForSingleObject(h, 500) in (0, 0x80)
    try:
        cli = _mc().McpClient(root=str(MAZE_ROOT), home=str(tmp_path / "mhome"), startup_timeout=10.0)
        d = _desk(monkeypatch, _cfg(tmp_path), cli)
        try:
            d._command("打开记事本")
        finally:
            cli.close()
    finally:
        k32.ReleaseMutex(h)
        k32.CloseHandle(h)
    assert d.brain.calls == [] and d._pipe_calls == []
    assert d.speeches and ("还在跑" in d.speeches[-1] or "忙" in d.speeches[-1]), d.speeches