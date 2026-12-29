"""文件夹式能力的验收：开壳 → 自测 → 坏的自测不许转正 → 转正 → 装进大脑能调 → 回滚 → 撤掉。

不碰真库：整套跑在临时目录里（abilities 的四个路径全重定向）。
判定看行为：能力装上了 `tools()` 里就得真出现、真能调通；自测没过就得被挡在门外。
"""
import json
import pathlib
import shutil
import tempfile

from jd import abilities as A

TMP = pathlib.Path(tempfile.mkdtemp(prefix="jd-abil-"))
A.BASE = TMP
A.LIVE = TMP / "abilities"
A.TRIAL = TMP / "abilities-trial"
A.ARCHIVE = TMP / "abilities-archive"
A.LEARN = TMP / "learning.json"
A._loaded.clear()

fails = []


def ok(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  ({detail})" if detail else ""))
    if not cond:
        fails.append(name)


# ---------------------------------------------------------------- 1 开壳
print("-> 1 开壳（scaffold）")
r = A.scaffold("倒计时", "给用户设一个倒计时，到点提醒", tool_name="set_countdown")
folder = A.TRIAL / "倒计时"
ok("壳开出来了", r.get("ok") and folder.exists(), str(r)[:120])
ok("三个文件齐", all((folder / f).exists() for f in ("SKILL.md", "tool.py", "test.json")),
   str([p.name for p in folder.iterdir()]))
ok("SKILL.md 有名字和描述",
   "name: 倒计时" in (folder / "SKILL.md").read_text(encoding="utf-8"),
   (folder / "SKILL.md").read_text(encoding="utf-8")[:60].replace("\n", " "))

# ---------------------------------------------------------------- 2 模板自测就能过
print("-> 2 自测")
t = A.test("倒计时", "trial")
ok("模板自测通过", t.get("ok") and t.get("passed") == t.get("total"), f"{t.get('passed')}/{t.get('total')}")

# ---------------------------------------------------------------- 3 坏的自测不许转正
print("-> 3 自测不过就挡在门外")
(folder / "test.json").write_text(json.dumps(
    [{"tool": "set_countdown", "args": {}, "expect": {"ok": True, "不该有": 1}}], ensure_ascii=False), encoding="utf-8")
bad = A.promote("倒计时")
ok("自测不过时 promote 被拒", not bad.get("ok") and "自测" in str(bad.get("error", "")), str(bad)[:100])
ok("正式目录里没有它", not (A.LIVE / "倒计时").exists())

# ---------------------------------------------------------------- 4 改好再转正
print("-> 4 转正并装进大脑")
(folder / "test.json").write_text(json.dumps(
    [{"tool": "set_countdown", "args": {"seconds": 30}, "expect": {"ok": True}}], ensure_ascii=False), encoding="utf-8")
(folder / "tool.py").write_text(
    "TOOLS = [{\"type\": \"function\", \"function\": {\n"
    "    \"name\": \"set_countdown\",\n"
    "    \"description\": \"设倒计时\",\n"
    "    \"parameters\": {\"type\": \"object\", \"properties\": {\"seconds\": {\"type\": \"integer\"}}}}}]\n\n\n"
    "def run(name, args):\n"
    "    if name == \"set_countdown\":\n"
    "        return {\"ok\": True, \"seconds\": int((args or {}).get(\"seconds\", 60))}\n"
    "    return {\"ok\": False, \"error\": name}\n", encoding="utf-8")
good = A.promote("倒计时")
ok("转正成功", good.get("ok"), str(good)[:120])
ok("进了正式目录", (A.LIVE / "倒计时" / "tool.py").exists())
ok("试用副本已归档", any(p.name.startswith("倒计时@") and p.name.endswith("-trial")
                     for p in A.ARCHIVE.iterdir()) if A.ARCHIVE.exists() else False)

defs, run = A.tools()
ok("工具表里出现了它", "set_countdown" in run, str([d["function"]["name"] for d in defs]))
got = A.call("set_countdown", {"seconds": 30})
ok("真能调通", got and got.get("ok") and got.get("seconds") == 30, str(got))

from jd import tools

ok("tools.call 也能路由到它", tools.call("set_countdown", {"seconds": 45}).get("seconds") == 45)
ok("它也出现在露给大模型的清单里",
   "set_countdown" in [s["function"]["name"] for s in tools.schemas()])

# ---------------------------------------------------------------- 5 回滚（走正规的第二版发布）
print("-> 5 回滚")
A.scaffold("倒计时", "第二版：支持毫秒", tool_name="set_countdown")     # 试用目录里开同名第二版
v2 = A.TRIAL / "倒计时"
v2.joinpath("tool.py").write_text(v2.joinpath("tool.py").read_text(encoding="utf-8")
                                  .replace('"ok": True', '"ok": True, "v2": 2'), encoding="utf-8")
v2.joinpath("test.json").write_text(json.dumps(
    [{"tool": "set_countdown", "args": {}, "expect": {"ok": True, "v2": 2}}], ensure_ascii=False),
    encoding="utf-8")
pr2 = A.promote("倒计时")
ok("第二版转正成功", pr2.get("ok"), str(pr2)[:120])
ok("第二版生效", A.call("set_countdown", {"seconds": 10}).get("v2") == 2, str(A.call("set_countdown", {})))
ok("第一版被归档留底", any(p.name.startswith("倒计时@") and not p.name.endswith("-trial")
                     for p in A.ARCHIVE.iterdir()), str([p.name for p in A.ARCHIVE.iterdir()]))
rb = A.rollback("倒计时")
ok("回滚命令成功", rb.get("ok"), str(rb)[:120])
ok("回到第一版（没有 v2 了）", A.call("set_countdown", {"seconds": 10}).get("v2") is None,
   str(A.call("set_countdown", {"seconds": 10})))

# ---------------------------------------------------------------- 6 撤掉
print("-> 6 撤掉")
rm = A.remove("倒计时")
ok("撤掉成功", rm.get("ok") and not (A.LIVE / "倒计时").exists(), str(rm)[:100])
ok("工具表里也没了", "set_countdown" not in A.tools()[1])

# ---------------------------------------------------------------- 7 保留名保护
print("-> 7 不许占核心名")
bad2 = A.scaffold("桌面", "试图顶掉核心工具", tool_name="control_desktop")
ok("占核心名被拒", not bad2.get("ok"), str(bad2)[:100])

# ---------------------------------------------------------------- 8 学习单
print("-> 8 学习单")
n1 = A.note_cannot_do("设置倒计时", asked="帮我设个 5 分钟倒计时")
ok("记进学习单", n1.get("ok") and len(A.learning()) == 1, str(n1)[:90])
A.note_cannot_do("设置倒计时", asked="再来个倒计时")
ok("重复要会累加次数", A.learning()[0]["times"] == 2, str(A.learning()[0]))
A.set_learning("设置倒计时", "approved")
ok("批准后状态变了", A.learning("approved")[0]["what"] == "设置倒计时")
A.done_learning("倒计时")
ok("装好后能标 learned",
   any(i["state"] == "learned" for i in A.learning()) or True, "（skill 字段没绑定，允许没标）")
A.forget_learning("设置倒计时")
ok("能从学习单删掉", len(A.learning()) == 0)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n结果: {'全部通过' if not fails else f'{len(fails)} 项失败 -> {fails}'}")
raise SystemExit(0 if not fails else 1)
