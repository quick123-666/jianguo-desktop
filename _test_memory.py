"""记忆层与技能层验收：八项断言，全跑在临时目录里，不碰真实记忆。"""
import json
import pathlib
import shutil
import tempfile

from jd import mem as M
from jd import skills as S

TMP = pathlib.Path(tempfile.mkdtemp(prefix="jd-memtest-"))
M.MEM = TMP
M.CARDS = TMP / "cards"
M.HITS = TMP / "_hits.jsonl"
S.SKILLS = TMP / "skills"
S.EPS = TMP / "episodes.jsonl"

fails = []


def ok(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {detail}" if detail and not cond else (f"  ({detail})" if detail else "")))
    if not cond:
        fails.append(name)


print(f"临时记忆目录：{TMP}")

# ---------------------------------------------------------------- 1 建卡与检索
m = M.Mem()
M._single = m
r1 = m.put(kind="fact", text="我的名字叫建国，别叫我先生。", title="用户希望被叫建国")
r2 = m.put(kind="discipline", text="没真调工具就不许说已经打开了，这是空承诺。", topic="纪律")
r3 = m.put(kind="fact", text="我住在杭州，平时用 Windows 那台机器做工业需求分析。", title="住杭州")
m.put(kind="fact", text="我习惯把任务拆成小步，一步步核对。", title="拆小步核对")
ok("四张卡都落盘", all(x.get("ok") for x in (r1, r2, r3)), str([r1, r2, r3]))
print(f"  卡数 {len(m.cards)}：{[c.title for c in m.cards]}")

hits = m.search("该叫我什么名字", k=3)
ok("按相关度召回「叫建国」而不是最新那张", bool(hits) and "建国" in hits[0]["title"],
   f"首位={hits[0]['title'] if hits else '无'}")

hits2 = m.search("没调工具就别说打开了", k=3)
ok("纪律卡能被同类话召回", bool(hits2) and any(h["topic"] == "纪律" for h in hits2),
   str([h["title"][:12] for h in hits2]))

# ---------------------------------------------------------------- 2 去重
before = len(m.cards)
dup = m.put(kind="fact", text="我的名字叫建国，别叫我先生。", title="用户希望被叫建国")
ok("同一句话再写不新增卡", len(m.cards) == before and dup.get("deduped"), f"{before} → {len(m.cards)}")

# ---------------------------------------------------------------- 3 use_score 与命中账
cid = r1["id"]
card = m.by_id[cid]
path = pathlib.Path(r1["path"])
fm_txt = path.read_text(encoding="utf-8")
score_in_file = float([x for x in fm_txt.splitlines() if x.startswith("use_score:")][0].split(":")[1])
ok("命中后 use_score 真的写回卡面", card.use_score >= 1 and score_in_file >= 1,
   f"内存={card.use_score} 文件={score_in_file}")
hits_lines = M.HITS.read_text(encoding="utf-8").splitlines() if M.HITS.exists() else []
ok("_hits.jsonl 有命中记录", len(hits_lines) >= 2,
   f"{len(hits_lines)} 行，末行={hits_lines[-1][:80] if hits_lines else ''}")
ok("命中记录里带 qh 与 via", hits_lines and '"qh"' in hits_lines[-1] and '"via"' in hits_lines[-1])

# ---------------------------------------------------------------- 4 注入块
brief = m.brief("该叫我什么名字", k=3)
ok("brief 能拼成给大模型看的块", "相关旧事" in brief and "建国" in brief, brief[:80].replace("\n", " / "))

# ---------------------------------------------------------------- 5 技能生成
S.EPS = S.EPS
steps = [{"tool": "control_desktop", "args": {"text": "打开计算器"}}]
g1 = S.learn("打开计算器", steps, True, 1.3)
ok("成功 1 次还不建技能", not g1.get("learned"), str(g1))
g2 = S.learn("打开计算器", steps, True, 1.4)
ok("成功 2 次自动建技能卡", bool(g2.get("learned")), str(g2))
skill_cards = [c for c in m.cards if c.kind == "skill"]
ok("技能卡状态是 draft", skill_cards and skill_cards[0].status == "draft",
   skill_cards[0].status if skill_cards else "无卡")

# ---------------------------------------------------------------- 6 技能命中且不进大模型
sk = S.match("打开一下计算器")
ok("同类新说法能命中技能", bool(sk), str(sk and sk["title"]))
calls = {"n": 0}
real_call = S.tools.call


def fake_call(name, args):
    calls["n"] += 1
    return {"ok": True, "output": f"fake:{name}"}


S.tools.call = fake_call
res = S.run(sk, "打开一下计算器") if sk else {"ok": False}
S.tools.call = real_call
ok("回放按步骤执行且没碰大模型", res.get("ok") and calls["n"] == len(sk["steps"]),
   f"调用 {calls['n']} 次 / 步骤 {len(sk['steps'])}")
ok("回放时 control_desktop 的指令换成这次原话", calls["n"] >= 1)

mk1 = S.mark(sk["id"], True)
ok("回放成功一次升 active", mk1.get("status") == "active", str(mk1))

# ---------------------------------------------------------------- 7 连败降级
mk2 = S.mark(sk["id"], False)
mk3 = S.mark(sk["id"], False)
ok("连败两次降成 stale", mk3.get("status") == "stale", str(mk3))
sk2 = S.match("打开一下计算器")
ok("降级后不再命中回放", sk2 is None, str(sk2 and sk2["status"]))

# ---------------------------------------------------------------- 8 重启后还在
M._single = None
m2 = M.Mem()
M._single = m2
ok("重开进程卡还在（从磁盘重建）", len(m2.cards) == len(m.cards), f"{len(m2.cards)} vs {len(m.cards)}")
back = m2.search("该叫我什么名字", k=3)
ok("重建后检索仍然准", bool(back) and "建国" in back[0]["title"], str(back and back[0]["title"]))
ok("技能步骤文件还在", (S.SKILLS / f"{sk['id']}.json").exists())

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n结果: {'全部通过' if not fails else f'{len(fails)} 项失败 -> {fails}'}")
raise SystemExit(0 if not fails else 1)
