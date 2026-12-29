"""单记忆系统 · 账号作用域验收：共享/私人可见性、对话/断点/日程隔离。全在临时目录跑。"""
import json
import pathlib
import tempfile

from jd import brain as B
from jd import focus as F
from jd import mem as M
from jd import tools as T

TMP = pathlib.Path(tempfile.mkdtemp(prefix="jd-scope-test-"))
M.MEM = TMP / "memory"
M.CARDS = M.MEM / "cards"
M.HITS = M.MEM / "_hits.jsonl"
M._single = M.Mem()
B.DIALOG = M.MEM / "dialog.jsonl"
F.FOCUS = M.MEM / "focus.json"
T._sched_file = lambda: M.MEM / "schedule.json"

fails = []


def ok(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        fails.append(name)


m = M.mem()

print("-> 1 私人记忆默认归属当前账号")
T.set_actor("建国", "owner")
r1 = T.remember("我喜欢喝乌龙茶")
ok("主人默认写私人卡", r1.get("scope") == "private" and r1.get("owner") == "建国", str(r1))
T.set_actor("小芳", "member")
r2 = T.remember("小芳的车牌是川A12345")
ok("成员默认写私人卡", r2.get("scope") == "private" and r2.get("owner") == "小芳", str(r2))
ok("成员看不到主人的私卡", not any("乌龙茶" in x["fact"] for x in T.recall("乌龙茶")["items"]))
T.set_actor("建国", "owner")
ok("主人能召回自己的私卡", any("乌龙茶" in x["fact"] for x in T.recall("乌龙茶")["items"]))
T.set_actor("小芳", "member")
ok("成员能召回自己的私卡", any("车牌" in x["fact"] for x in T.recall("车牌")["items"]))

T.set_actor("建国", "owner")
ok("主人看不到成员的私卡", not any("车牌" in x["fact"] for x in T.recall("车牌")["items"]))

print("-> 2 共享记忆两边都能看")
T.set_actor("小芳", "member")
r3 = T.remember("所有人周五晚上九点开例会", scope="shared")
ok("显式 shared 落盘", r3.get("scope") == "shared" and r3.get("owner") == "", str(r3))
r3b = T.remember("大家都要记住：周日下午备份")
ok("带「大家」默认共享", r3b.get("scope") == "shared", str(r3b))
T.set_actor("建国", "owner")
ok("主人能看到成员写的共享卡", any("例会" in x["fact"] for x in T.recall("例会")["items"]))
T.set_actor("小芳", "member")
ok("成员能看到主人也能看到共享卡", any("备份" in x["fact"] for x in T.recall("备份")["items"]))

print("-> 3 同文不同人不去重合并")
before = len(m.cards)
T.set_actor("建国", "owner")
a = T.remember("我习惯早睡早起")
T.set_actor("小芳", "member")
bb = T.remember("我习惯早睡早起")
ok("两条私人卡各自存在", len(m.cards) == before + 2 and a.get("id") != bb.get("id"), f"{before}->{len(m.cards)}")
ok("各人只看到自己那张", len(T.recall("早睡早起")["items"]) == 1)
T.set_actor("建国", "owner")
ok("主人也只看到自己那张", len(T.recall("早睡早起")["items"]) == 1)

print("-> 4 删除也按可见性")
T.set_actor("小芳", "member")
f_other = T.forget("我喜欢喝乌龙茶")
ok("成员删不到主人的私卡", not f_other.get("ok"), str(f_other))
T.set_actor("建国", "owner")
ok("主人删自己的私卡成功", bool(T.forget("我喜欢喝乌龙茶").get("ok")))

print("-> 5 没认出的声音/未启用声纹")
T.set_actor("", "owner")
r4 = T.remember("没声纹时记住的事")
ok("无账号默认共享", r4.get("scope") == "shared", str(r4))
ok("未识别时看不到任何人的私卡", not any("车牌" in x["fact"] or "早睡" in x["fact"] for x in T.recall("")["items"]))

print("-> 6 对话记录按账号隔离")
b = B.Brain.__new__(B.Brain)
b.key = "test"
b.history, b.facts, b.last_error, b.learned = [], [], "", None
b._save_turn("主人的秘密", "只给主人看", speaker="建国")
b._save_turn("小芳的心事", "只给小芳看", speaker="小芳")
ho = b._load_dialog("建国", "owner")
hm = b._load_dialog("小芳", "member")
ok("主人历史含主人不含成员", any("主人的秘密" in x["content"] for x in ho) and not any("小芳的心事" in x["content"] for x in ho))
ok("成员历史含成员不含主人", any("小芳的心事" in x["content"] for x in hm) and not any("主人的秘密" in x["content"] for x in hm))

print("-> 7 中期断点按账号分开存")
F.set_task("整理主人的报表", speaker="建国")
F.set_task("写小芳的作业", speaker="小芳")
ok("主人断点还在", "报表" in F.get("建国"), F.get("建国"))
ok("成员断点也在", "作业" in F.get("小芳"), F.get("小芳"))
ok("互不串", "作业" not in F.get("建国") and "报表" not in F.get("小芳"))

print("-> 8 大脑注入当前说话人与可见记忆")
m.put(kind="fact", text="建国喜欢乌龙茶", scope="private", owner="建国")
m.put(kind="fact", text="公司规定十点关灯", scope="shared", owner="")
captured = []


def fake_post(messages, use_tools=True, force_tool=None):
    captured.append(messages)
    return {"choices": [{"message": {"role": "assistant", "content": "好的"}}]}


b._post = fake_post
T.set_actor("小芳", "member")
b.chat("今天有什么安排", speaker="小芳", role="member")
sys1 = captured[-1][0]["content"]
ok("system 写了当前说话人", "当前说话人：小芳（成员）" in sys1)
ok("成员看不到主人私卡", "建国喜欢乌龙茶" not in sys1)
ok("共享卡进 system", "十点关灯" in sys1)
T.set_actor("建国", "owner")
b.chat("今天有什么安排", speaker="建国", role="owner")
sys2 = captured[-1][0]["content"]
ok("主人 system 有自己私卡", "建国喜欢乌龙茶" in sys2)

print("-> 9 日程按账号过滤")
T.set_actor("建国", "owner")
T.add_schedule("2026-12-30 09:00", "主人开会")
ok("主人看得到自己的日程", any(x["what"] == "主人开会" for x in T.list_schedule()["items"]))
T.set_actor("小芳", "member")
ok("成员看不到主人的日程", not any(x["what"] == "主人开会" for x in T.list_schedule()["items"]))

print("\n结果:", "全部通过" if not fails else f"失败 {len(fails)} 项：{fails}")
raise SystemExit(0 if not fails else 1)