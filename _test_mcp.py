"""MCP 服务的验收：真起一个子进程，按 JSON-RPC 2.0 说话，看它回什么。

必须验的四件：
1. initialize 回协议版本与能力；
2. tools/list 把该暴露的工具都列出来；
3. tools/call 能真跑（查 status、读 focus）；
4. stdout 里只有协议 JSON——一行杂字都不能有，否则宿主那边连接会坏。
"""
import json
import subprocess
import sys

PY = sys.executable
CMD = [PY, "-m", "jd.mcp_server"]

fails = []


def ok(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  ({detail})" if detail else ""))
    if not cond:
        fails.append(name)


p = subprocess.Popen(CMD, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                     text=True, encoding="utf-8", bufsize=1)

def ask(obj):
    p.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
    p.stdin.flush()
    line = p.stdout.readline()
    return line

print("-> 1 initialize")
raw = ask({"jsonrpc": "2.0", "id": 1, "method": "initialize",
           "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test"}}})
try:
    init = json.loads(raw)
except Exception as exc:  # noqa: BLE001
    init = {"bad": str(exc), "raw": raw[:200]}
ok("回了 JSON", "jsonrpc" in init, str(init)[:160])
ok("带协议版本", bool((init.get("result") or {}).get("protocolVersion")),
   str((init.get("result") or {}).get("protocolVersion")))
ok("声明了 tools 能力", "tools" in ((init.get("result") or {}).get("capabilities") or {}))

print("-> 2 通知不回包")
p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
p.stdin.flush()

print("-> 3 tools/list")
raw = ask({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
tl = json.loads(raw)
names = [t["name"] for t in (tl.get("result") or {}).get("tools") or []]
ok("工具清单非空", len(names) >= 5, str(names))
for must in ("jianguo_status", "jianguo_desktop", "jianguo_memory_search", "jianguo_abilities"):
    ok(f"暴露了 {must}", must in names)
ok("每个工具都带 inputSchema", all("inputSchema" in t for t in (tl.get("result") or {}).get("tools") or []))

print("-> 4 tools/call（真跑）")
raw = ask({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
           "params": {"name": "jianguo_status", "arguments": {}}})
st = json.loads(raw)
body = json.loads((st.get("result") or {}).get("content", [{}])[0].get("text", "{}"))
ok("status 调通", body.get("ok") is True, json.dumps(body, ensure_ascii=False)[:200])
ok("status 报出了工具数与记忆", isinstance(body.get("tools"), int) and isinstance(body.get("memory"), dict))

raw = ask({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
           "params": {"name": "jianguo_focus", "arguments": {"action": "get"}}})
fc = json.loads(raw)
fb = json.loads((fc.get("result") or {}).get("content", [{}])[0].get("text", "{}"))
ok("focus 调通", fb.get("ok") is True, json.dumps(fb, ensure_ascii=False)[:160])

raw = ask({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
           "params": {"name": "jianguo_memory_search", "arguments": {"query": "我叫什么", "k": 3}}})
ms = json.loads(raw)
mb = json.loads((ms.get("result") or {}).get("content", [{}])[0].get("text", "{}"))
ok("记忆检索调通", mb.get("ok") is True, f"命中 {len(mb.get('items') or [])} 条")

print("-> 5 未知方法")
raw = ask({"jsonrpc": "2.0", "id": 6, "method": "no/such"})
un = json.loads(raw)
ok("未知方法回 -32601", (un.get("error") or {}).get("code") == -32601, str(un)[:120])

p.stdin.close()
try:
    p.wait(timeout=10)
except Exception:
    p.kill()
err = p.stderr.read() or ""
ok("stderr 里没有异常堆栈", "Traceback" not in err, err.strip().splitlines()[-1][:120] if err.strip() else "干净")

print(f"\n结果: {'全部通过' if not fails else f'{len(fails)} 项失败 -> {fails}'}")
raise SystemExit(0 if not fails else 1)
