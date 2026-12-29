"""真实路径下的端到端验收：记忆卡落地、注入块能带出旧事、技能真回放且不进大模型。"""
import time

from jd import config, main as MM, mem as M, skills as S, tools

fails = []


def ok(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  ({detail})" if detail else ""))
    if not cond:
        fails.append(name)


m = M.mem()
print(f"真实记忆目录：{M.CARDS}（现有 {len(m.cards)} 张卡）")

# 1 事实卡：写完能被另一句问法召回
r = tools.remember(fact="我叫建国，别叫我先生，也别叫贾维斯了。")
ok("tools.remember 落到卡库", r.get("ok") and r.get("id"), str(r)[:120])
hit = tools.recall(query="该叫我什么名字")
ok("换一种问法也能召回（同名组打通）",
   hit.get("items") and "建国" in hit["items"][0]["fact"], str(hit.get("items"))[:120])

# 2 注入块：大脑拼 system 时带得出来
from jd.brain import Brain

b = Brain(config.load())
blk = b._memory_block("该叫我什么名字")
ok("大脑注入块里出现了这条事实", "建国" in blk, blk[:100].replace("\n", " / "))

# 3 技能：真实目录攒两次成功 → 出技能卡
steps = [{"tool": "control_desktop", "args": {"text": "打开计算器"}}]
S.learn("打开计算器", steps, True, 1.3)
g = S.learn("打开计算器", steps, True, 1.4)
ok("真实目录里生成了技能卡", bool(g.get("learned")), str(g)[:120])

# 4 主循环的技能闸：命中就回放，不进 brain.chat
class Dummy:
    voice = False

    def log(self, *a):
        print("   [log]", *a)

    def _state(self, *a):
        pass

    def hint(self, *a):
        pass

    def _sub(self, *a):
        pass

    def _speak(self, *a):
        pass


used = MM.Desk._try_skill(Dummy(), "打开一下计算器")
ok("_try_skill 真命中并执行成功", used, "未命中或回放失败")
time.sleep(1.0)
close = tools.call("control_desktop", {"text": "关掉计算器"})
ok("回放开的窗口能关掉（确实动过手）", close.get("ok"), str(close)[:100])

st = S.stats()
print(f"  技能统计：{st}")
ok("技能层有可用的 active 卡", st["skills"] >= 1, str(st))

print(f"\n结果: {'全部通过' if not fails else f'{len(fails)} 项失败 -> {fails}'}")
raise SystemExit(0 if not fails else 1)
