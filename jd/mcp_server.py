"""把贾建国的手和记忆暴露成 MCP 服务（stdio + JSON-RPC 2.0）。

任何支持 MCP 的宿主（Claude Desktop、Cursor、DeepSeek Harness、你自己写的 agent）只要在配置里
写一行 `python -m jd.mcp_server`，就能拿它当工具用：真在用户桌面上动手、查它的记忆、读它的学习单。

协议只实现必需的四个方法：initialize / tools/list / tools/call / ping；
通知类消息（initialized、cancelled）没有 id，按协议不回包。

一条铁律：**这个文件绝不能往 stdout 打任何日志**——stdout 是协议信道，打一行普通文字就把连接弄坏了。
所以启动时先把 stdout 换成 stderr，真正的协议输出走保存下来的私有句柄。
"""
from __future__ import annotations

import json
import sys
import traceback

from jd import abilities, config, focus, mem as memmod, tools

_OUT = None          # 真正的协议输出句柄


TOOLS = [
    {"name": "jianguo_status",
     "description": "贾建国的现状：工具数、记忆卡数、技能、已装能力、在办的事、最近的执行史。",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "jianguo_desktop",
     "description": "在用户这台 Windows 电脑上真的动手做单个动作：打开程序、点击、输入文字、按键、滚动、关窗。"
                    "返回 ok=false 就是没做成，不许当成做成了。多步任务会自动转给七帽流水线。",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string", "description": "一句桌面指令，例如「打开记事本」"},
         "dry_run": {"type": "boolean", "description": "true 只演练不动桌面"}},
         "required": ["text"]}},
    {"name": "jianguo_desktop_task",
     "description": "多步桌面任务：先分步计划，再逐步执行并核对（七帽流水线）。"
                    "带「然后/接着/再/并/搜索/核对」或跨应用时用这个。",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string", "description": "完整多步任务，例如「打开浏览器，搜索今天天气，然后核对结果」"},
         "dry_run": {"type": "boolean", "description": "true 只演练不动桌面"}},
         "required": ["text"]}},
    {"name": "jianguo_memory_search",
     "description": "按相关度检索贾建国的卡式长期记忆（结论、事实、技能、纪律）。",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string"}, "k": {"type": "integer", "description": "取几条，默认 5"}},
         "required": ["query"]}},
    {"name": "jianguo_memory_write",
     "description": "往贾建国的长期记忆里写一条事实卡。pin=true 表示身份类铁律（每次都注入）。",
     "inputSchema": {"type": "object", "properties": {
         "fact": {"type": "string"}, "title": {"type": "string"},
         "pin": {"type": "boolean"}}, "required": ["fact"]}},
    {"name": "jianguo_forget",
     "description": "真删掉一条记忆（连卡文件一起删）。",
     "inputSchema": {"type": "object", "properties": {"fact": {"type": "string"}}, "required": ["fact"]}},
    {"name": "jianguo_focus",
     "description": "读或写在办的事（中期断点层）：action=get 读，set 要 task，step 记进度，clear 清空。",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["get", "set", "step", "clear"]},
         "task": {"type": "string"}, "step": {"type": "string"}}, "required": ["action"]}},
    {"name": "jianguo_schedule",
     "description": "日程：action=list 列没到期的，action=add 需要 when(YYYY-MM-DD HH:MM) 与 what。",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["list", "add"]},
         "when": {"type": "string"}, "what": {"type": "string"}}, "required": ["action"]}},
    {"name": "jianguo_abilities",
     "description": "贾建国的文件夹式能力：action=list 列已装与试用，test 跑自测，promote 转正，"
                    "remove 撤掉，rollback 回滚，learning 看学习单。",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["list", "test", "promote", "remove", "rollback", "learning"]},
         "name": {"type": "string", "description": "能力文件夹名"}}, "required": ["action"]}},
]


def call(name: str, a: dict) -> dict:
    a = a or {}
    if name == "jianguo_status":
        m = memmod.mem()
        return {"ok": True, "tools": len(tools.REGISTRY), "abilities": len(abilities.listing()["installed"]),
                "memory": m.stats(), "skills": __import__("jd.skills", fromlist=["stats"]).stats(),
                "focus": focus.stats(), "learning": len(abilities.learning())}
    if name == "jianguo_desktop":
        return tools.call("control_desktop", {"text": a.get("text", ""), "dry_run": bool(a.get("dry_run"))})
    if name == "jianguo_desktop_task":
        return tools.call("desktop_task", {"text": a.get("text", ""), "dry_run": bool(a.get("dry_run"))})
    if name == "jianguo_memory_search":
        rows = memmod.mem().search(a.get("query", ""), k=int(a.get("k") or 5))
        return {"ok": True, "items": [{k: r[k] for k in ("id", "score", "kind", "title", "body")} for r in rows]}
    if name == "jianguo_memory_write":
        extra = {"pin": True} if a.get("pin") else None
        got = memmod.mem().put(kind="fact", text=a.get("fact", ""), title=a.get("title", ""), extra=extra)
        return {"ok": bool(got.get("ok")), **got}
    if name == "jianguo_forget":
        return _forget(a.get("fact", ""))
    if name == "jianguo_focus":
        act = a.get("action")
        if act == "get":
            return {"ok": True, "text": focus.get(), **focus.stats()}
        if act == "set":
            return focus.set_task(a.get("task", ""), keep_if_fresh=False)
        if act == "step":
            return focus.note_step(a.get("step", ""))
        if act == "clear":
            return focus.clear()
        return {"ok": False, "error": f"不认识的 action：{act}"}
    if name == "jianguo_schedule":
        if a.get("action") == "list":
            return tools.call("list_schedule", {})
        return tools.call("add_schedule", {"when": a.get("when", ""), "what": a.get("what", "")})
    if name == "jianguo_abilities":
        act = a.get("action")
        if act == "list":
            return {"ok": True, **abilities.listing(), "learning": abilities.learning()}
        if act == "test":
            return abilities.test(a.get("name", ""), "trial")
        if act == "promote":
            return abilities.promote(a.get("name", ""))
        if act == "remove":
            return abilities.remove(a.get("name", ""))
        if act == "rollback":
            return abilities.rollback(a.get("name", ""))
        if act == "learning":
            return {"ok": True, "items": abilities.learning()}
        return {"ok": False, "error": f"不认识的 action：{act}"}
    return {"ok": False, "error": f"unknown tool {name}"}


def _forget(fact: str) -> dict:
    r = memmod.mem().forget(fact)
    return {"ok": bool(r.get("ok")), "forgot": r.get("title"), "reason": r.get("reason")}


def send(obj: dict) -> None:
    _OUT.write(json.dumps(obj, ensure_ascii=False) + "\n")
    _OUT.flush()


def handle(msg: dict) -> dict | None:
    mid, method, p = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None                       # 通知，不回包
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": p.get("protocolVersion") or "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "jianguo", "version": "1.0"}}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        try:
            res = call(p.get("name", ""), p.get("arguments") or {})
            bad = isinstance(res, dict) and res.get("ok") is False
        except Exception:
            res, bad = {"ok": False, "error": traceback.format_exc()[-1200:]}, True
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}], "isError": bad}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method in ("resources/list",):
        return {"jsonrpc": "2.0", "id": mid, "result": {"resources": []}}
    if method in ("prompts/list",):
        return {"jsonrpc": "2.0", "id": mid, "result": {"prompts": []}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"没有这个方法：{method}"}}


def main() -> int:
    global _OUT
    _OUT = sys.stdout                     # 存下真正的协议信道
    sys.stdout = sys.stderr               # 之后任何 print 都去 stderr，别弄坏协议
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        out = handle(msg)
        if out is not None:
            send(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
