"""验收：空承诺拦截 + 碎词不猜。

1) 万一大脑只回话不调工具，必须被纠正到真的调，或者老实承认没做成。
2) 只听清两三个字时追问，不凭猜测下指令。
全程不打桩真实桌面：_post 被替换成脚本化的假响应。
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from jd import brain, config, main as jdmain  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {extra}" if extra else ""))
    if not cond:
        FAIL.append(name)


cfg = config.load()

# ---- 1. 第一次只说话、第二次才调工具 -> 必须被纠正并真的调 ----
class Scripted(brain.Brain):
    def __init__(self):
        super().__init__(cfg)
        self.history = []
        self.rounds = 0
        self.choices = []

    def _post(self, messages, use_tools=True, force_tool=None):
        self.rounds += 1
        self.choices.append(force_tool)
        if self.rounds == 1:
            return {"choices": [{"message": {"content": "已经帮你打开了。"}}]}
        if self.rounds == 2:
            return {"choices": [{"message": {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "system_status", "arguments": "{}"}}]}}]}
        return {"choices": [{"message": {"content": "任务管理器已经打开了。"}}]}


b = Scripted()
b.tools_call = None
import jd.brain as _br  # noqa: E402
_real_call = _br.tools.call
_br.tools.call = lambda name, args: {"ok": True, "cpu": 1, "sec": 0.01}
reply, trace = b.chat("打开任务管理器")
_br.tools.call = _real_call

ok("第一轮只说不动被抓住", b.rounds >= 2, f"模型轮数={b.rounds}")
ok("第二轮真的调了工具", len(trace) == 1, f"trace={trace}")
ok("纠正后正常收尾", b.rounds == 3, f"轮数={b.rounds}")

# ---- 2. 多轮后仍只说不动 -> 老实承认，不许冒充完成 ----
class Stubborn(brain.Brain):
    def __init__(self):
        super().__init__(cfg)
        self.history = []
        self.rounds = 0

    def _post(self, messages, use_tools=True, force_tool=None):
        self.rounds += 1
        return {"choices": [{"message": {"content": "已经帮你打开了。"}}]}


s = Stubborn()
reply2, trace2 = s.chat("打开记事本")
ok("始终不调工具时装不了", len(trace2) == 0, f"trace={trace2}")
ok("答复里承认没真做成", "没真做成" in reply2, f"答复={reply2[:40]}")

# ---- 3. 聊天类指令不该被强行改成调工具 ----
class Chatter(brain.Brain):
    def __init__(self):
        super().__init__(cfg)
        self.history = []
        self.rounds = 0

    def _post(self, messages, use_tools=True, force_tool=None):
        self.rounds += 1
        return {"choices": [{"message": {"content": "现在十二点五十二分。"}}]}


c = Chatter()
reply3, trace3 = c.chat("现在几点")
ok("纯问话不触发强制取材", c.rounds == 1 and not trace3, f"轮数={c.rounds} 答复={reply3[:20]}")

# ---- 4. 碎词判定 ----
# 语气词（嗯/啊）由 is_filler 在更上游拦掉，不进 too_short；too_short 只判有实义的两三个字。
ok("语气词由 is_filler 拦", jdmain.is_filler("嗯。"))
cases = {"任务": True, "打开": True, "现在几点": False, "帮我打开计算器": False,
         "认我": True, "嗯。": False, "": False}
for t, want in cases.items():
    got = jdmain.too_short(t)
    ok(f"碎片判定 {t or '（空）'} -> {want}", got == want, f"实际={got}")

print("\n结果:", "全部通过" if not FAIL else f"{len(FAIL)} 项失败 -> {FAIL}")
raise SystemExit(0 if not FAIL else 1)
