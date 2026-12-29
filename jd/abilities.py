"""文件夹式能力：一个文件夹一个能力，可以带代码、可以自测、可以试用/转正/回滚。

和 `jd/skills.py` 的分工（两套同名不同物，别混）：
- `skills.py`        **自动长出来的动作序列**：同一类指令成功两次 → 步骤卡 → 命中零 token 回放。它只会重复已经会的事。
- `abilities.py`（本文件） **有人写或让大脑造出来的新工具**：带 `TOOLS` + `run()`，装进大脑就能当新工具调；带 `test.json` 能自测；三档目录能试用、转正、回滚。

三档目录（照 GDDXX-Jarvis 那套的形态，路径换成本机的）：

    ~/.jardesk/memory/abilities/<name>/          已装好，语音层每轮都会加载
    ~/.jardesk/memory/abilities-trial/<name>/    试用中，等用户点头才转正
    ~/.jardesk/memory/abilities-archive/         被替换或撤掉的旧版本，留给回滚

每个夹子里：

    SKILL.md    frontmatter 里写 name 与 description（没有 tool.py 时它就是一份「菜谱」）
    tool.py     可选。必须提供 TOOLS（OpenAI 格式的工具定义）与 run(name, args) -> dict
    test.json   可选。[{"tool": "...", "args": {...}, "expect": {"ok": true}}]

「学不会就记账」：用户要的东西没有任何工具能做时，`note_cannot_do()` 把它写进
`learning.json`（state: new），我或大脑后面照这张单子造新能力，用户点头才算转正。
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import time
import traceback
from pathlib import Path

from jd import mem as memmod

BASE = memmod.MEM
LIVE = BASE / "abilities"
TRIAL = BASE / "abilities-trial"
ARCHIVE = BASE / "abilities-archive"
LEARN = BASE / "learning.json"

# 核心工具名：造出来的能力不许占用，否则会把主链路顶掉
RESERVED = {
    "control_desktop", "desktop_task", "desktop_logs", "add_schedule", "list_schedule", "remember", "recall",
    "forget", "system_status", "now", "note_cannot_do", "manage_abilities",
}
_loaded: dict[str, tuple[float, object]] = {}


# ---------------------------------------------------------------- 读文件夹
def _front(text: str) -> dict:
    """只认最朴素的 key: value frontmatter（不引 PyYAML）。"""
    out: dict = {}
    if not text.startswith("---"):
        return out
    end = text.find("\n---", 3)
    if end < 0:
        return out
    for line in text[3:end].splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        out[k.strip()] = v.strip().strip("'\"")
    return out


def _folders(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted(p for p in root.iterdir()
                  if p.is_dir() and (p / "SKILL.md").exists() and not p.name.startswith("."))


def info(folder: Path) -> dict:
    meta = _front((folder / "SKILL.md").read_text(encoding="utf-8", errors="replace"))
    stamps = [f.stat().st_mtime for f in folder.iterdir() if f.is_file()]
    return {"name": meta.get("name") or folder.name, "folder": folder.name,
            "description": (meta.get("description") or "")[:300],
            "code": (folder / "tool.py").exists(), "tests": (folder / "test.json").exists(),
            "changed": time.strftime("%Y-%m-%d %H:%M", time.localtime(max(stamps) if stamps else 0))}


def listing() -> dict:
    return {"installed": [info(f) for f in _folders(LIVE)],
            "trial": [info(f) for f in _folders(TRIAL)]}


def _module(folder: Path):
    """按 mtime 动态重载 tool.py：改完代码不用重启进程。"""
    path = folder / "tool.py"
    if not path.exists():
        return None
    mt = path.stat().st_mtime
    hit = _loaded.get(str(path))
    if hit and hit[0] == mt:
        return hit[1]
    name = f"jd_ability_{folder.parent.name}_{folder.name}".replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    _loaded[str(path)] = (mt, mod)
    return mod


# ---------------------------------------------------------------- 装进大脑
def tools() -> tuple[list[dict], dict]:
    """已装能力里的工具定义 + 可调用表。某个能力写坏了只跳过它，不影响其它。"""
    defs: list[dict] = []
    run: dict = {}
    for folder in _folders(LIVE):
        try:
            mod = _module(folder)
            if not mod:
                continue
            for t in getattr(mod, "TOOLS", []) or []:
                n = (t.get("function") or {}).get("name")
                if not n or n in RESERVED or n in run:
                    continue
                defs.append(t)
                run[n] = (lambda m, nm: lambda **a: m.run(nm, a))(mod, n)
        except Exception as exc:  # noqa: BLE001
            print(f"[ability] {folder.name} 跳过：{type(exc).__name__}: {exc}", flush=True)
    return defs, run


def call(name: str, args: dict) -> dict | None:
    """能力工具的统一入口；不是能力工具就返回 None，让上层回退到核心注册表。"""
    _defs, run = tools()
    fn = run.get(name)
    if fn is None:
        return None
    try:
        got = fn(**(args or {}))
        return got if isinstance(got, dict) else {"ok": True, "result": got}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def guides() -> str:
    """没代码的能力是「菜谱」：把描述拼进提示词，让大脑照着做。"""
    out = []
    for folder in _folders(LIVE):
        if not (folder / "tool.py").exists():
            i = info(folder)
            out.append(f"- {i['name']}：{i['description']}")
    return "\n".join(out[:20])


def hint() -> str:
    """拼进 system 的能力提示；没装任何能力时返回空串，别占预算。"""
    g = guides()
    return ("已装的额外能力（可直接当工具用；没有对应工具就先说做不到，并记进学习单）：\n" + g) if g else ""


# ---------------------------------------------------------------- 自测
def test(name: str, where: str = "trial") -> dict:
    root = TRIAL if where == "trial" else LIVE
    folder = root / name
    if not (folder / "SKILL.md").exists():
        return {"ok": False, "error": f"{where} 里没有「{name}」", "available": [f.name for f in _folders(root)]}
    if not (folder / "tool.py").exists():
        return {"ok": True, "note": "没代码的菜谱型能力，没什么可跑", "skill": info(folder)}
    try:
        _loaded.pop(str(folder / "tool.py"), None)
        mod = _module(folder)
    except Exception:
        return {"ok": False, "error": "tool.py 载入失败", "trace": traceback.format_exc()[-1500:]}
    names = {(t.get("function") or {}).get("name") for t in (getattr(mod, "TOOLS", []) or [])}
    clash = sorted(n for n in names if n in RESERVED)
    if clash:
        return {"ok": False, "error": f"工具名跟核心重名：{clash}"}
    try:
        cases = json.loads((folder / "test.json").read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"test.json 缺了或读不了：{exc}"}
    if not isinstance(cases, list) or not cases:
        return {"ok": False, "error": "test.json 要是非空数组"}
    results, passed = [], 0
    for c in cases[:40]:
        t0 = time.time()
        try:
            got = mod.run(c.get("tool"), c.get("args") or {})
            want = c.get("expect") or {}
            good = isinstance(got, dict) and all(got.get(k) == v for k, v in want.items())
            ms = round((time.time() - t0) * 1000)
            good = good and ms < 5000
            results.append({"tool": c.get("tool"), "ok": good, "ms": ms,
                            "got": json.dumps(got, ensure_ascii=False)[:300]})
        except Exception as exc:  # noqa: BLE001
            results.append({"tool": c.get("tool"), "ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]})
            good = False
        passed += int(good)
    return {"ok": bool(results) and passed == len(results), "passed": passed, "total": len(results),
            "results": results}


# ---------------------------------------------------------------- 转正 / 撤掉 / 回滚
def promote(name: str) -> dict:
    """用户点头了：先跑自测，过了才把试用版搬进正式目录，旧版本归档留回滚。"""
    if (LIVE / name).exists() and not (TRIAL / name).exists():
        return {"ok": True, "installed": name, "note": "已经在正式目录里"}
    src = TRIAL / name
    if not (src / "SKILL.md").exists():
        return {"ok": False, "error": f"试用目录里没有「{name}」"}
    t = test(name, "trial")
    if not t.get("ok"):
        return {"ok": False, "error": "自测没过，不许转正", "test": t}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    dst = LIVE / name
    if dst.exists():
        shutil.move(str(dst), str(ARCHIVE / f"{name}@{stamp}"))
    LIVE.mkdir(parents=True, exist_ok=True)
    tmp = LIVE / f".{name}.installing"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(src, tmp, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    tmp.rename(dst)
    shutil.move(str(src), str(ARCHIVE / f"{name}@{stamp}-trial"))
    _loaded.pop(str(dst / "tool.py"), None)
    done_learning(name)
    return {"ok": True, "installed": name, "test": {"passed": t["passed"], "total": t["total"]}}


def remove(name: str) -> dict:
    src = LIVE / name
    if not src.exists():
        return {"ok": False, "error": f"没装「{name}」"}
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(ARCHIVE / f"{name}@{time.strftime('%Y%m%d-%H%M%S')}-removed"))
    _loaded.pop(str(src / "tool.py"), None)
    return {"ok": True, "removed": name}


def rollback(name: str) -> dict:
    """把上一个版本换回来（当前版本先归档，别丢）。"""
    olds = sorted(p for p in ARCHIVE.glob(f"{name}@*") if not p.name.endswith("-trial"))
    olds = [p for p in olds if "-removed" not in p.name and "-rolled-back" not in p.name]
    if not olds:
        return {"ok": False, "error": f"「{name}」没有更早的版本"}
    prev = olds[-1]
    if (LIVE / name).exists():
        shutil.move(str(LIVE / name), str(ARCHIVE / f"{name}@{time.strftime('%Y%m%d-%H%M%S')}-rolled-back"))
    shutil.move(str(prev), str(LIVE / name))
    _loaded.pop(str(LIVE / name / "tool.py"), None)
    return {"ok": True, "restored": prev.name}


# ---------------------------------------------------------------- 学习单
def _learn_load() -> list:
    try:
        return json.loads(LEARN.read_text(encoding="utf-8"))
    except Exception:
        return []


def _learn_save(items: list) -> None:
    LEARN.parent.mkdir(parents=True, exist_ok=True)
    LEARN.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def note_cannot_do(what: str = "", asked: str = "", **_):
    """做不到的事记一笔，攒着让人（或大脑）照单子造能力。"""
    what = (what or "").strip()
    if not what:
        return {"ok": False, "error": "要写清楚做不到的是什么"}
    items = _learn_load()
    for it in items:
        if it.get("what", "").lower() == what.lower() and it.get("state") in ("new", "approved"):
            it["times"] = int(it.get("times", 1)) + 1
            it["last"] = time.strftime("%Y-%m-%d %H:%M")
            _learn_save(items)
            return {"ok": True, "note": f"学习单上已有这条（被要了 {it['times']} 次）", "id": it["id"]}
    items.append({"id": f"L{int(time.time())}", "what": what, "asked": (asked or "")[:300],
                  "state": "new", "times": 1,
                  "first": time.strftime("%Y-%m-%d %H:%M"), "last": time.strftime("%Y-%m-%d %H:%M")})
    _learn_save(items)
    return {"ok": True, "note": "已记进学习单", "id": items[-1]["id"]}


def learning(state: str | None = None) -> list:
    items = _learn_load()
    return [i for i in items if state is None or i.get("state") == state]


def set_learning(ident: str, state: str) -> dict:
    items = _learn_load()
    for it in items:
        if it.get("id") == ident or it.get("what") == ident:
            it["state"] = state
            it["changed"] = time.strftime("%Y-%m-%d %H:%M")
            _learn_save(items)
            return {"ok": True, "item": it}
    return {"ok": False, "error": "学习单上没有这条"}


def done_learning(skill: str) -> None:
    items = _learn_load()
    hit = False
    for it in items:
        if it.get("skill") == skill and it.get("state") in ("approved", "building"):
            it["state"] = "learned"
            hit = True
    if hit:
        _learn_save(items)


def forget_learning(ident: str) -> dict:
    items = [i for i in _learn_load() if i.get("id") != ident and i.get("what") != ident]
    _learn_save(items)
    return {"ok": True, "left": len(items)}


# ---------------------------------------------------------------- 新造一个能力（给大脑/人用）
def scaffold(name: str, description: str, tool_name: str = "", where: str = "trial") -> dict:
    """按模板开一个试用能力空壳，之后往 SKILL.md / tool.py / test.json 里填。

    为什么要这一步：能力是文件夹，靠手敲三个文件容易漏；
    开好壳之后 `test()` 会立刻告诉你缺什么。
    """
    name = (name or "").strip().replace(" ", "-")
    if not name:
        return {"ok": False, "error": "能力名不能空"}
    tool_name = (tool_name or name).replace("-", "_")
    if tool_name in RESERVED:
        return {"ok": False, "error": f"「{tool_name}」是核心工具名，不能占"}
    root = TRIAL if where == "trial" else LIVE
    folder = root / name
    if folder.exists():
        return {"ok": False, "error": f"{where} 里已经有「{name}」"}
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description or name}\n---\n\n"
        f"# {description or name}\n\n写下这个能力干什么、什么时候该用。\n", encoding="utf-8")
    (folder / "tool.py").write_text(
        '"""能力实现：TOOLS 是给大模型看的工具定义，run() 是真正干活的地方。"""\n'
        "def _impl(**a):\n"
        '    return {"ok": True, "echo": a}\n\n\n'
        "TOOLS = [{\"type\": \"function\", \"function\": {\n"
        f"    \"name\": \"{tool_name}\",\n"
        f"    \"description\": \"{(description or name)[:80]}\",\n"
        "    \"parameters\": {\"type\": \"object\", \"properties\": {}}}}]\n\n\n"
        "def run(name, args):\n"
        f"    if name == \"{tool_name}\":\n"
        "        return _impl(**(args or {}))\n"
        '    return {"ok": False, "error": f"unknown tool {name}"}\n', encoding="utf-8")
    (folder / "test.json").write_text(
        json.dumps([{"tool": tool_name, "args": {"ping": 1}, "expect": {"ok": True}}],
                   ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "folder": str(folder), "where": where,
            "next": "填 tool.py 的 _impl 与 test.json 的 expect，然后 test()"}
