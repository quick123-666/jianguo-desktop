"""多步链路的验收：单步走 dispatch，多步自动升级七帽流水线，技能回放与权限都接上。"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from jd import abilities, brain, config, skills, tools  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {extra}" if extra else ""))
    if not cond:
        FAIL.append(name)


print("-> 1 多步识别")
for text in ("打开浏览器并打开百度", "打开 QQ 再打开微信", "打开记事本，输入你好，然后核对正文"):
    ok(f"识别为多步：{text}", tools.looks_multi_step(text))
for text in ("打开计算器", "关闭计算器", "点击开始"):
    ok(f"识别为单步：{text}", not tools.looks_multi_step(text))

print("-> 2 入口路由")
calls = []


def fake_raw(args, timeout=120, env=None):
    calls.append({"args": list(args), "timeout": timeout, "env": dict(env or {})})
    if args and args[0] == "pipeline":
        state = {
            "task": "打开计算器，然后关闭计算器",
            "dir": "C:/tmp/pipeline-demo",
            "stage": "close",
            "ok": True,
            "exit": 0,
            "stages": {
                "triage": [{"decision": "seven", "why": "多动作（2 个动作动词）"}],
                "plan": [{"text": "1. 打开计算器\n2. 关闭计算器\n3. 核对结果"}],
                "build": [
                    {"step": "打开计算器", "ok": True, "channel": "instant-local",
                     "secs": 1.2, "output": "Launched 计算器", "error": None},
                    {"step": "关闭计算器", "ok": True, "channel": "instant-local",
                     "secs": 0.1, "output": "已关闭", "error": None},
                    {"step": "核对结果", "ok": True, "channel": "instant-local",
                     "secs": 0.1, "output": "确认", "error": None},
                ],
                "review": [{"verdict": "PASS"}],
                "close": [{"receipt": "C:/tmp/pipeline-demo/回执.md"}],
            },
        }
        return {"ok": True, "rc": 0, "output": "[日志]\n" + json.dumps(state, ensure_ascii=False),
                "error": None, "sec": 2.0}
    if args and args[0] == "dispatch" and "关闭" in " ".join(args):
        return {"ok": True, "rc": 0, "sec": 2.0,
                "output": '{"channel":"instant-chain","ok":true,"output":"[1/2] 打开\\n[2/2] 关闭"}',
                "error": None}
    return {"ok": True, "rc": 0, "output": "Launched 计算器", "error": None, "sec": 1.0}


real_raw = tools._ff_raw
tools._ff_raw = fake_raw
try:
    single = tools.control_desktop("打开计算器")
    ok("单步走 dispatch", calls[-1]["args"][0] == "dispatch" and single.get("route") == "dispatch")
    ok("单步不再 60 秒掐死", calls[-1]["timeout"] == 120, str(calls[-1]["timeout"]))

    chain = tools.control_desktop("打开计算器，然后关闭计算器")
    ok("短链先走 instant-chain 快路径", chain.get("route") == "dispatch-chain"
       and calls[-1]["args"][0] == "dispatch" and calls[-1]["timeout"] == 25, str(chain.get("route")))

    direct = tools.desktop_task("打开计算器，然后关闭计算器")
    ok("大脑直调 desktop_task 也先走快路径", direct.get("route") == "dispatch-chain",
       str(direct.get("route")))

    multi = tools.control_desktop("打开浏览器，搜索今天天气，然后核对结果")
    ok("带搜索/核对的多步直接升级流水线", multi.get("route") == "pipeline"
       and multi.get("upgraded_from") == "control_desktop", str(multi.get("route")))
    ok("流水线不把 TOOL 行带进计划", "--crew-tools" not in calls[-1]["args"], str(calls[-1]["args"]))
    ok("流水线关掉自带播报", calls[-1]["env"].get("FREEFALL_TTS") == "0", str(calls[-1]["env"]))
    ok("流水线预算 480 秒", calls[-1]["timeout"] == 480, str(calls[-1]["timeout"]))
    ok("多步结果带回执与每步结果",
       multi.get("ok") is True and multi.get("verdict") == "PASS"
       and multi.get("receipt", "").endswith("回执.md") and len(multi.get("steps") or []) == 3,
       str(multi.get("steps"))[:120])
finally:
    tools._ff_raw = real_raw

print("-> 3 权限与 schema")
ok("desktop_task 在特权集", "desktop_task" in tools.PRIVILEGED)
old = dict(tools.ACTOR)
tools.set_actor("访客", "member")
try:
    r1 = tools.call("control_desktop", {"text": "打开计算器"})
    r2 = tools.call("desktop_task", {"text": "打开计算器，然后关闭计算器"})
    ok("member 仍不能动桌面", r1.get("ok") is False and r2.get("ok") is False,
       str(r1.get("error")))
finally:
    tools.ACTOR.clear()
    tools.ACTOR.update(old)

names = [s["function"]["name"] for s in tools.SCHEMAS]
ok("schema 露给大脑", "desktop_task" in names)
ok("schema 有 desktop_task", "desktop_task" in tools.REGISTRY)
ok("能力名保留字已挡", "desktop_task" in abilities.RESERVED)
ok("大脑时限放宽", brain.MAX_ROUNDS >= 8 and brain.BUDGET >= 900,
   f"rounds={brain.MAX_ROUNDS} budget={brain.BUDGET}")
ok("系统提示点名 desktop_task", "desktop_task" in brain.SYSTEM)

print("-> 4 技能回放替换参数")
calls = []
old_call = tools.call
tools.call = lambda name, args: calls.append((name, dict(args))) or {"ok": True}
try:
    skills.run({"steps": [{"tool": "desktop_task", "args": {"text": "旧话"}}]}, "新话")
    ok("desktop_task 参数用本次原话替换", calls and calls[0][1].get("text") == "新话", str(calls))
finally:
    tools.call = old_call

src = (ROOT / "jd" / "main.py").read_text(encoding="utf-8")
ok("技能层 hint bug 已修", "self.hint(" not in src and "self.bar.hint(" in src)

print("\n结果:", "全部通过" if not FAIL else f"{len(FAIL)} 项失败 -> {FAIL}")
raise SystemExit(0 if not FAIL else 1)