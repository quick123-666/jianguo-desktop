"""验收：动手链路的三个止血点。

1) Freefall 那条「扫 inbox 失败」不再冒充执行错误
2) launch 只算「已发起」，单独标出来，不当成「窗口已出现」
3) 一整轮对话有总时限，不许无限等
"""
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from jd import brain, config, tools  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {extra}" if extra else ""))
    if not cond:
        FAIL.append(name)


# ---- 1&2. 真机跑一次开关，检查字段口径 ----
# 先把计算器关掉：已经开着的窗口只会被「聚焦」，不会再有 launch，测不到 confirm
tools.control_desktop("关闭计算器")
r1 = tools.control_desktop("打开计算器")
ok("打开计算器成功", bool(r1.get("ok")), f"耗时={r1.get('sec')}s")
ok("扫描报错没被当成失败", not (r1.get("error") or "").strip(), f"error={r1.get('error')!r}")
ok("忽略报错有留痕", bool(r1.get("note")), str(r1.get("note"))[:30])
ok("launch 不冒充确认", r1.get("confirm") == "started-not-confirmed",
   f"confirm={r1.get('confirm')}")

r2 = tools.control_desktop("关闭计算器")
ok("关闭计算器成功", bool(r2.get("ok")), f"耗时={r2.get('sec')}s")
ok("关闭也干净", not (r2.get("error") or "").strip(), f"error={r2.get('error')!r}")

# ---- 3. 总时限 ----
class Slow(brain.Brain):
    def __init__(self):
        super().__init__(config.load())
        self.history = []
        self.rounds = 0

    def _post(self, messages, use_tools=True, force_tool=None):
        self.rounds += 1
        time.sleep(0.25)
        return {"choices": [{"message": {"content": "", "tool_calls": [
            {"id": f"c{self.rounds}", "type": "function",
             "function": {"name": "system_status", "arguments": "{}"}}]}}]}


import jd.brain as _br  # noqa: E402
_real = _br.tools.call
_br.tools.call = lambda name, args: {"ok": True, "sec": 0.01}
old_budget = brain.BUDGET
brain.BUDGET = 0.3
s = Slow()
t0 = time.time()
reply, trace = s.chat("打开记事本")
brain.BUDGET = old_budget
_br.tools.call = _real
used = time.time() - t0
ok("超总时限会停手", "拖太久" in reply or "停下来" in reply, f"答复={reply[:30]}")
ok("没有跑满四轮", s.rounds < 4, f"轮数={s.rounds}")
ok("实际耗时受控", used < 2.0, f"{used:.2f}s")

print("\n结果:", "全部通过" if not FAIL else f"{len(FAIL)} 项失败 -> {FAIL}")
raise SystemExit(0 if not FAIL else 1)
