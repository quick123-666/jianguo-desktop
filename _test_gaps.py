"""四个记忆缺口的验收：pin 旁路 / focus 断点层 / episodes 归档 / forget 删除。

判定口径：不看代码写得漂不漂亮，只看行为——
1. pin 卡在没有关键词重合时也被注入；
2. focus 存得下、读得出、能清空，而且进了 system 注入块；
3. episodes 超限会按月份归档，主文件不超上限；
4. forget 能把卡真删掉（文件没了、内存没了），删不到时老实说没删到。
"""
import json
import pathlib
import shutil
import tempfile

from jd import mem as M
from jd import skills as S

TMP = pathlib.Path(tempfile.mkdtemp(prefix="jd-gaps-"))
M.MEM = TMP
M.CARDS = TMP / "cards"
M.HITS = TMP / "_hits.jsonl"
S.SKILLS = TMP / "skills"
S.EPS = TMP / "episodes.jsonl"
S.ARCHIVE = TMP / "episodes"

fails = []


def ok(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  ({detail})" if detail else ""))
    if not cond:
        fails.append(name)


m = M.Mem()
M._single = m

# ---------------------------------------------------------------- 1 pin 旁路
print("-> 1 pin 旁路")
got = m.put(kind="fact", text="我叫建国，别叫我先生。", title="身份：叫建国",
            extra={"pin": True})
c = m.by_id.get(got.get("id", ""))
ok("建卡成功", bool(c), str(got)[:100])
ok("卡面写了 pin", c is not None and bool(str(c.extra.get("pin", "")) not in ("", "False", "None")),
   str(c.extra if c else ""))
# 故意用完全不相干的话，普通卡命中不了，pin 卡应该照样出现
blk = m.brief("今天天气怎么样", k=3)
ok("不相干的话也注入 pin 卡", "建国" in blk, blk[:120].replace("\n", " / "))

# ---------------------------------------------------------------- 2 focus 断点层
print("-> 2 focus 断点层")
try:
    from jd import focus as F

    F.FOCUS = TMP / "focus.json"
    F.set_task("给贾建国补记忆缺口")
    F.note_step("pin 旁路已验")
    seg = F.get()
    ok("focus 读得出中文段", isinstance(seg, str) and "记忆缺口" in seg, str(seg)[:120])
    data = json.loads((TMP / "focus.json").read_text(encoding="utf-8"))
    ok("落盘字段齐（task/step/todo/ts）", {"task", "step", "ts"} <= set(data), str(data))
    F.clear()
    ok("清空后返回空", F.get() == "", f"clear 后 get={F.get()!r}")
except Exception as exc:  # noqa: BLE001
    ok("focus 模块可用", False, f"{type(exc).__name__}: {exc}")

# ---------------------------------------------------------------- 3 episodes 归档
print("-> 3 episodes 归档")
S.EPS.parent.mkdir(parents=True, exist_ok=True)
with S.EPS.open("w", encoding="utf-8") as f:
    for i in range(1200):
        f.write(json.dumps({"ts": f"2026-{11 + i // 1000:02d}-{(i % 28) + 1:02d} 10:00:00",
                            "text": f"第{i}条", "steps": [{"tool": "now", "args": {}}],
                            "ok": True, "sec": 0.1}, ensure_ascii=False) + "\n")
before = len(S.EPS.read_text(encoding="utf-8").splitlines())
archived = None
try:
    if hasattr(S, "archive_episodes"):
        archived = S.archive_episodes()
    elif hasattr(M, "archive_episodes"):
        archived = M.archive_episodes()
except Exception as exc:  # noqa: BLE001
    archived = {"ok": False, "error": str(exc)}
after = len(S.EPS.read_text(encoding="utf-8").splitlines())
files = list((TMP / "episodes").glob("*.jsonl")) if (TMP / "episodes").exists() else []
ok("有 archive_episodes 函数", archived is not None, str(archived)[:100])
ok("主文件被裁到 1000 行以内", after <= 1000, f"{before} → {after}")
ok("归档文件按月落地", bool(files) and sum(len(p.read_text(encoding='utf-8').splitlines()) for p in files) >= before - after,
   str([p.name for p in files]))

# ---------------------------------------------------------------- 4 forget 删除
print("-> 4 forget 删除")
g = m.put(kind="fact", text="我的生日是十二月二十五号，别记错。", title="生日")
target = g.get("id")
p = pathlib.Path(g.get("path", ""))
ok("先建一张待删的卡", p.exists(), str(p))
res = m.forget("忘掉我的生日，十二月二十五号那个")
ok("forget 认下这条", bool(res.get("ok")), str(res)[:120])
ok("卡文件真被删了", not p.exists(), f"path={p} 存在={p.exists()}")
ok("内存里也没了", target not in m.by_id, f"by_id 还有 {target}")
ok("倒排里也没了", all(target not in ids for ids in M._single.post.values()))
res2 = m.forget("这句话库里根本没有")
ok("删不到时老实返回失败", not res2.get("ok"), str(res2)[:100])

# ---------------------------------------------------------------- 5 接进 times
ok("tools 里有 forget 工具", "forget" in __import__("jd.tools", fromlist=["REGISTRY"]).REGISTRY)
ok("forget 也露给了大模型",
   "forget" in [s["function"]["name"] for s in __import__("jd.tools", fromlist=["SCHEMAS"]).SCHEMAS])

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n结果: {'全部通过' if not fails else f'{len(fails)} 项失败 -> {fails}'}")
raise SystemExit(0 if not fails else 1)
