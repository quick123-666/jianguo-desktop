"""卡式长期记忆：一张卡一条结论，落成 Markdown（人能读、能手改），进程内建 2-gram 倒排（机器能检索）。

口径照搬 D:\\PowerShell 7 那套 memory（2026-12-29 移植），四个零件一一对应：

| 现有方案                        | 这里                                   |
|---------------------------------|----------------------------------------|
| cards/**/*.md + frontmatter      | ~/.jardesk/memory/cards/YYYY-MM/*.md   |
| search-memory.ps1 的 FinalScore  | cover*10 + fires*3 + use*2（见 score） |
| fires-on-lexicon.json 动作类     | 同口径的动作类表，内置在 FIRE_CLASSES  |
| _hits.jsonl 命中记账             | ~/.jardesk/memory/_hits.jsonl         |
| use_score 90 天半衰              | eff_use() 现算，不写回卡面            |

两条刻意的差别：卡数在千张以内，索引直接建在内存里（启动扫一遍盘，几十毫秒），
不引 FTS5 也不引向量——FTS5 的 trigram 对中文两字词（"记忆""日程"）查不出来，
还不如 2-gram 重叠分稳；向量要 bge-m3，本机没有，为一个语音助手多拉 500MB 不值。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from pathlib import Path

from jd import config

MEM = config.plan("memory")
CARDS = MEM / "cards"
HITS = MEM / "_hits.jsonl"

# 一个记忆系统，两种可见范围：shared 大家都能用；private 只有 owner 那个账号能用。
# 没写 scope 的老卡一律按 shared 处理，升级不丢原有记忆。
SCOPE_SHARED = "shared"
SCOPE_PRIVATE = "private"
SCOPES = (SCOPE_SHARED, SCOPE_PRIVATE)


def current_viewer() -> str:
    """当前账号名：由语音认人写入 tools.ACTOR。没注册/没认出时为空串。"""
    try:
        from jd import tools

        return str((tools.actor() or {}).get("name") or "").strip()
    except Exception:  # noqa: BLE001
        return ""

# 动作类归一表：同一类里的写法算同一个键，命中其一即命中该类（照 fires-on-lexicon 口径）
FIRE_CLASSES: dict[str, list[str]] = {
    "打开": ["打开", "启动", "打开软件", "开一下", "运行", "launch", "open"],
    "关闭": ["关闭", "关掉", "退出", "结束", "关一下", "close", "quit"],
    "输入": ["输入", "打字", "填", "写上", "键入", "type", "输入框"],
    "计算": ["计算", "算一下", "算算", "等于", "乘", "加", "减", "除", "calc", "求值"],
    "查找": ["查找", "搜索", "搜", "找一下", "查一下", "检索", "search"],
    "整理": ["整理", "清理", "归拢", "排序", "收拾"],
    "创建": ["创建", "新建", "建个", "做一个", "生成文件", "写个文件"],
    "截图": ["截图", "截屏", "屏幕快照", "screenshot"],
    "日程": ["日程", "提醒", "几点", "闹钟", "安排", "schedule"],
    "记忆": ["记住", "记一下", "我叫", "我喜欢", "我习惯", "以后都", "忘掉", "memory"],
    "系统": ["系统状态", "内存", "cpu", "电量", "资源占用"],
}

_STOP = set("的 了 是 我 你 他 它 在 有 和 与 就 也 都 很 个 这 那 要 说 把 被 给 让 上 下 里 中".split())
_GRAM = 2  # 字级二元组：中文不切词也能比相似度

# 同义组：纯字面比对救不了「该叫我什么」对「被叫建国」这种改写，
# 用这张小表把同一个意思的几种说法打通（对应现有方案里卡面 keywords/aliases 的作用）。
SYN: list[list[str]] = [
    ["名字", "姓名", "称呼", "叫我", "叫做", "叫什么", "外号", "怎么叫"],
    ["住", "住在", "住址", "地址", "家在", "家乡", "城市", "哪里"],
    ["喜欢", "爱好", "偏好", "讨厌", "不喜欢", "爱玩"],
    ["习惯", "老是", "总是", "一贯", "通常", "平时"],
    ["工作", "职业", "做什么", "干什么", "行业", "上班"],
    ["电脑", "机器", "设备", "本机", "这台", "配置"],
    ["提醒", "日程", "闹钟", "安排", "几点"],
    ["打开", "启动", "运行", "开一下"],
    ["记住", "记一下", "存一下", "别忘了"],
]


def _bigrams(s: str) -> set[str]:
    s = s.lower()
    if len(s) == 1:
        return {s}
    return {s[i:i + _GRAM] for i in range(len(s) - _GRAM + 1)}


def _syn_grams(text: str) -> set[str]:
    """命中任一组的词，就把整组说法都折成同一批 2-gram，让两边能对上。"""
    t = (text or "").lower()
    out: set[str] = set()
    for grp in SYN:
        if any(w in t for w in grp):
            for w in grp:
                out |= _bigrams(w)
    return out


def _grams(text: str) -> set[str]:
    """字级 2-gram；先去掉标点和没信息量的单字，再把连续中文/字母数字分别切出来，最后补同义组。"""
    t = re.sub(r"[^\w\u4e00-\u9fff]+", " ", (text or "").lower())
    out: set[str] = set()
    for run in t.split():
        run = "".join(ch for ch in run if ch not in _STOP)
        if len(run) == 1:
            out.add(run)
        for i in range(len(run) - _GRAM + 1):
            out.add(run[i:i + _GRAM])
    return out | _syn_grams(text)


def fire_class(text: str) -> set[str]:
    """这句话命中了哪些动作类。"""
    t = (text or "").lower()
    return {name for name, words in FIRE_CLASSES.items() if any(w in t for w in words)}


# ---------------------------------------------------------------- 卡面读写
def _fm_parse(text: str) -> tuple[dict, str]:
    """手写 frontmatter 解析（不装 PyYAML）：key: value / key: [a, b] / key: 数字。"""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    head, body = text[3:end], text[end + 4:]
    fm: dict = {}
    for line in head.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if v.startswith("[") and v.endswith("]"):
            fm[k] = [x.strip().strip("'\"") for x in v[1:-1].split(",") if x.strip()]
        elif re.fullmatch(r"-?\d+(\.\d+)?", v):
            fm[k] = float(v) if "." in v else int(v)
        else:
            fm[k] = v.strip("'\"")
    return fm, body


def _fm_dump(fm: dict) -> str:
    lines = ["---"]
    for k, v in fm.items():
        if isinstance(v, list):
            lines.append(f"{k}: [{', '.join(str(x) for x in v)}]")
        else:
            lines.append(f"{k}: {v}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def _slug(title: str) -> str:
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "-", title).strip("-")
    return (s[:28] or "card")


def _digest(body: str, n: int = 120) -> str:
    """从卡面正文里捞最有用的一句。

    卡面是「## 一句话 / 标题 / ## 要点 / - 第一条…」这个固定形状，
    原来直接取 splitlines()[0] 会取到「## 一句话」这个标题本身，等于没内容。
    """
    lines = [ln.strip() for ln in (body or "").splitlines()]
    for ln in lines:
        if ln.startswith("- ") and len(ln) > 2:
            return ln[2:n + 2]
    for i, ln in enumerate(lines):
        if ln.startswith("## 一句话") and i + 1 < len(lines) and lines[i + 1]:
            return lines[i + 1][:n]
    return next((ln for ln in lines if ln and not ln.startswith("##")), "")[:n]


def _card_path(created: str, title: str) -> Path:
    d = CARDS / created[:7]
    d.mkdir(parents=True, exist_ok=True)
    base = d / f"{created[:10]}-{_slug(title)}.md"
    p, n = base, 2
    while p.exists():
        p = base.with_name(f"{base.stem}-{n}{base.suffix}")
        n += 1
    return p


# ---------------------------------------------------------------- 卡库（内存索引）
class Card:
    __slots__ = ("id", "kind", "topic", "title", "body", "keywords", "fires", "status",
                 "scope", "owner",
                 "use_score", "use_hits", "use_last", "created", "path", "grams", "extra")

    def __init__(self, fm: dict, body: str, path: Path):
        self.path = path
        self.id = str(fm.get("card_id") or path.stem)
        self.kind = str(fm.get("kind") or "fact")
        self.topic = str(fm.get("topic") or "事实")
        self.title = str(fm.get("title") or path.stem)
        self.body = body.strip()
        self.keywords = fm.get("keywords") or []
        self.fires = fm.get("fires_on") or []
        if isinstance(self.fires, str):
            self.fires = [self.fires]
        self.status = str(fm.get("status") or "生效")
        raw_scope = str(fm.get("scope") or SCOPE_SHARED).strip().lower()
        self.scope = raw_scope if raw_scope in SCOPES else SCOPE_SHARED
        self.owner = str(fm.get("owner") or fm.get("speaker") or "").strip()
        if self.scope == SCOPE_PRIVATE and not self.owner:
            self.scope = SCOPE_SHARED
        self.use_score = float(fm.get("use_score") or 0)
        self.use_hits = int(fm.get("use_hits") or 0)
        self.use_last = str(fm.get("use_last_hit") or fm.get("created") or "")
        self.created = str(fm.get("created") or time.strftime("%Y-%m-%d"))
        self.extra = {k: v for k, v in fm.items() if k not in {
            "card_id", "kind", "topic", "title", "keywords", "fires_on", "status",
            "scope", "owner", "speaker",
            "use_score", "use_hits", "use_last_hit", "created", "updated", "type"}}
        self.grams = _grams(" ".join([self.title, " ".join(map(str, self.keywords)), self.body]))

    def visible_to(self, viewer: str) -> bool:
        """共享卡谁都能看；私人卡只给 owner 那个账号看（owner 指账号名，不是权限角色）。"""
        if self.scope != SCOPE_PRIVATE:
            return True
        return bool(viewer) and self.owner == viewer

    @property
    def pinned(self) -> bool:
        """身份类事实（叫什么、住哪、铁律这种）在 frontmatter 里标 pin: true。

        这类内容不该跟普通卡抢检索位——用户问「今天天气」时，姓名照样得在，
        否则模型答着答着就把人叫回「先生」了。
        """
        v = (self.extra or {}).get("pin")
        return str(v).strip().lower() in ("true", "1", "yes", "on", "是", "y")


class Mem:
    def __init__(self) -> None:
        self.cards: list[Card] = []
        self.by_id: dict[str, Card] = {}
        self.post: dict[str, set[str]] = {}
        self.loaded_at = 0.0
        MEM.mkdir(parents=True, exist_ok=True)
        CARDS.mkdir(parents=True, exist_ok=True)
        self.reload()

    # -- 装载 ---------------------------------------------------------
    def reload(self) -> int:
        self.cards, self.by_id, self.post = [], {}, {}
        for p in sorted(CARDS.rglob("*.md")):
            try:
                fm, body = _fm_parse(p.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                continue
            if not fm:
                continue
            c = Card(fm, body, p)
            self.cards.append(c)
            self.by_id[c.id] = c
            for g in c.grams:
                self.post.setdefault(g, set()).add(c.id)
        self.loaded_at = time.time()
        return len(self.cards)

    def _next_id(self, kind: str) -> str:
        pre = {"fact": "f", "skill": "s", "episode": "e", "discipline": "d"}.get(kind, "c")
        n = 1
        while f"{pre}{n}" in self.by_id:
            n += 1
        return f"{pre}{n}"

    # -- 打分 ---------------------------------------------------------
    @staticmethod
    def eff_use(c: Card) -> float:
        """use_score 按 90 天半衰折算成「现在还热不热」。"""
        if c.use_score <= 0:
            return 0.0
        try:
            t = time.mktime(time.strptime(c.use_last, "%Y-%m-%d %H:%M")) if len(c.use_last) > 10 \
                else time.mktime(time.strptime(c.use_last, "%Y-%m-%d"))
        except Exception:
            return c.use_score
        days = max(0.0, (time.time() - t) / 86400)
        return c.use_score * math.pow(0.5, days / 90.0)

    def score(self, c: Card, qg: set[str], qfire: set[str], qkind: str = "") -> float:
        if not qg:
            return 0.0
        inter = len(qg & c.grams)
        cover = inter / len(qg)
        fires = len(qfire & set(c.fires)) if c.fires else 0
        if not fires and qfire:
            # 卡上没写 fires_on 时，用标题+正文反推动作类，避免老卡全靠关键词
            fires = len(qfire & fire_class(c.title + " " + c.body))
        boost = min(15.0, self.eff_use(c)) * 5.0 / 15.0     # 归一：满 15 分给 5
        s = cover * 10.0 + fires * 3.0 + boost
        if qkind and c.kind == qkind:
            s += 2.0
        if c.status in ("失效", "stale", "作废"):
            s *= 0.2
        return round(s, 3)

    # -- 检索 ---------------------------------------------------------
    def search(self, text: str, k: int = 5, topic: str = "", kind: str = "",
               min_cover: float = 0.22, record: bool = True, via: str = "agent",
               viewer: str | None = None) -> list[dict]:
        who = current_viewer() if viewer is None else viewer
        qg = _grams(text)
        qfire = fire_class(text)
        if not qg and not qfire:
            return []
        rows = []
        for c in self.cards:
            if not c.visible_to(who):
                continue
            if topic and c.topic != topic:
                continue
            if kind and c.kind != kind:
                continue
            s = self.score(c, qg, qfire, kind)
            cover = len(qg & c.grams) / len(qg) if qg else 0.0
            if s <= 0 or (cover < min_cover and s < 3.0):
                continue
            rows.append({"id": c.id, "score": s, "cover": round(cover, 2), "kind": c.kind,
                         "topic": c.topic, "title": c.title, "body": c.body[:400],
                         "status": c.status, "use": round(self.eff_use(c), 2),
                         "fires": c.fires, "path": str(c.path), "extra": c.extra})
        rows.sort(key=lambda r: (-r["score"], -r["use"]))
        rows = rows[:k]
        if record and rows:
            self._hit([r["id"] for r in rows], text, via)
        return rows

    def _hit(self, ids: list[str], q: str, via: str) -> None:
        rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
               "cards": ids, "qh": hashlib.sha1(q.encode("utf-8")).hexdigest()[:12], "via": via}
        try:
            with HITS.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass
        for i in ids:
            c = self.by_id.get(i)
            if c:
                c.use_score += 1.0
                c.use_hits += 1
                c.use_last = rec["ts"]

    # -- 写入 ---------------------------------------------------------
    def put(self, kind: str, text: str, title: str = "", topic: str = "事实",
            keywords: list[str] | None = None, fires_on: list[str] | None = None,
            status: str = "生效", extra: dict | None = None, dedup: float = 0.85,
            scope: str = SCOPE_SHARED, owner: str = "") -> dict:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "空内容不建卡"}
        scope = scope if scope in SCOPES else SCOPE_SHARED
        owner = (owner or "").strip()
        if scope == SCOPE_PRIVATE and not owner:
            scope = SCOPE_SHARED            # 没账号可挂的私人记忆等于共享，不建无主私卡
        title = (title or text.splitlines()[0])[:40]
        g = _grams(title + " " + text)
        # 去重：同 kind、同账号域且字面高度重合，就只刷新旧卡；不能跨账号合并
        for c in self.cards:
            if c.kind != kind or c.scope != scope or c.owner != owner:
                continue
            if len(g & c.grams) / max(1, len(g)) >= dedup:
                c.use_score += 1.0
                c.use_hits += 1
                c.use_last = time.strftime("%Y-%m-%d %H:%M:%S")
                if extra:
                    # 重复说同一件事时，把后来补的标记（尤其 pin）并进旧卡，别丢
                    c.extra = {**(c.extra or {}), **extra}
                    c.grams = _grams(" ".join([c.title, " ".join(map(str, c.keywords)), c.body]))
                self._write(c)
                return {"ok": True, "id": c.id, "deduped": True, "path": str(c.path)}
        now = time.strftime("%Y-%m-%d")
        fm = {
            "type": "memory", "status": status, "created": now, "updated": now,
            "title": title, "project": "jianguo-desktop",
            "topic": topic, "kind": kind, "card_id": self._next_id(kind),
            "scope": scope, "owner": owner,
            "keywords": keywords or [], "fires_on": fires_on or [],
            "use_score": 0, "use_hits": 0, "use_last_hit": "",
        }
        fm.update(extra or {})
        p = _card_path(now, title)
        body = "\n## 一句话\n" + title + "\n\n## 要点\n" + "\n".join(f"- {ln}" for ln in text.splitlines() if ln.strip()) + "\n"
        c = Card(fm, body, p)
        p.write_text(_fm_dump(fm) + body, encoding="utf-8")
        self.cards.append(c)
        self.by_id[c.id] = c
        for gg in c.grams:
            self.post.setdefault(gg, set()).add(c.id)
        return {"ok": True, "id": c.id, "path": str(p)}

    def _write(self, c: Card) -> None:
        """把改动写回卡面（use_score 等计数只在卡面更新，不每次重建索引）。"""
        try:
            fm, _ = _fm_parse(c.path.read_text(encoding="utf-8", errors="ignore"))
            fm.update({"status": c.status, "use_score": round(c.use_score, 2), "use_hits": c.use_hits,
                       "use_last_hit": c.use_last, "updated": time.strftime("%Y-%m-%d")})
            fm.update(c.extra or {})
            head = _fm_dump(fm)
            body = c.path.read_text(encoding="utf-8", errors="ignore")
            _, body = _fm_parse(body)
            c.path.write_text(head + body, encoding="utf-8")
        except Exception:
            pass

    def set_status(self, card_id: str, status: str, note: str = "") -> bool:
        c = self.by_id.get(card_id)
        if not c:
            return False
        c.status = status
        if note:
            c.extra = dict(c.extra or {})
            c.extra["note"] = note
        self._write(c)
        return True

    # -- 删除 ---------------------------------------------------------
    def forget(self, text: str, min_cover: float = 0.35, lead: float = 0.1,
               viewer: str | None = None) -> dict:
        """真删除一条记忆（用户说「忘掉我的生日」时用）。

        不动手删只标失效等于没忘：卡还在检索池里，下次照样被捞出来。
        判定用 2-gram 覆盖度找最像的一张，并要求它比第二名明显像（领先 lead），
        否则说明这句话对得上好几张卡，宁可说「有歧义」也不瞎删。
        """
        who = current_viewer() if viewer is None else viewer
        qg = _grams(text)
        if not qg:
            return {"ok": False, "reason": "这句话里没有能比对的内容"}
        scored: list[tuple[float, Card]] = []
        for c in self.cards:
            if not c.visible_to(who):
                continue
            cover = len(qg & c.grams) / len(qg)
            if cover > 0:
                scored.append((cover, c))
        scored.sort(key=lambda x: -x[0])
        if not scored or scored[0][0] < min_cover:
            top = scored[0][0] if scored else 0.0
            return {"ok": False,
                    "reason": f"没找到够像的卡（最高覆盖 {round(top, 2)}，门槛 {min_cover}）"}
        best_cover, best = scored[0]
        if len(scored) > 1 and best_cover - scored[1][0] < lead:
            return {"ok": False, "ambiguous": True,
                    "reason": f"有 {sum(1 for s, _ in scored if s >= min_cover)} 张卡都像"
                              f"（最高 {round(best_cover, 2)}，次高 {round(scored[1][0], 2)}），不瞎删"}
        try:
            best.path.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": f"删文件失败：{exc}", "id": best.id, "title": best.title}
        self.cards = [c for c in self.cards if c.id != best.id]
        self.by_id.pop(best.id, None)
        for g in best.grams:
            ids = self.post.get(g)
            if ids:
                ids.discard(best.id)
                if not ids:
                    self.post.pop(g, None)
        return {"ok": True, "id": best.id, "title": best.title,
                "cover": round(best_cover, 2), "path": str(best.path)}

    # -- 给大模型看的摘要 ---------------------------------------------
    def pinned_block(self, k: int = 3, via: str = "pin", viewer: str | None = None) -> str:
        """pin 卡的常驻段：每次对话都进 system，不参与检索竞争；私卡只对本人常驻。"""
        who = current_viewer() if viewer is None else viewer
        pins = [c for c in self.cards
                if c.pinned and c.visible_to(who) and c.status not in ("失效", "作废")]
        if not pins:
            return ""
        pins.sort(key=lambda c: (-self.eff_use(c), c.id))
        pins = pins[:k]
        self._hit([c.id for c in pins], "pin", via)
        out = ["身份与铁律（每次都适用，优先于下面所有内容）："]
        out += [f"- {c.title}｜{_digest(c.body)}" for c in pins]
        return "\n".join(out)

    def brief(self, text: str, k: int = 5, via: str = "agent",
              viewer: str | None = None) -> str:
        who = current_viewer() if viewer is None else viewer
        parts: list[str] = []
        pin = self.pinned_block(viewer=who)
        if pin:
            parts.append(pin)
        rows = self.search(text, k=k, record=True, via=via, viewer=who)
        if rows:
            out = ["相关旧事（按相关度取，不按时间取；冲突时以这条会话里用户新说的为准）："]
            for r in rows:
                tag = {"skill": "技能", "discipline": "纪律", "episode": "做过"}.get(r["kind"], "事实")
                out.append(f"- [{tag}/{r['topic']}] {r['title']}｜{_digest(r['body'])}")
            parts.append("\n".join(out))
        return "\n".join(parts)

    def stats(self) -> dict:
        kinds: dict[str, int] = {}
        for c in self.cards:
            kinds[c.kind] = kinds.get(c.kind, 0) + 1
        last = 0
        if HITS.exists():
            last = len(HITS.read_text(encoding="utf-8", errors="ignore").splitlines())
        return {"cards": len(self.cards), "kinds": kinds, "hits": last, "dir": str(CARDS)}


_single: Mem | None = None


def mem() -> Mem:
    """进程内单例：卡不多，扫一次盘就够，别每次检索都读文件。"""
    global _single
    if _single is None:
        _single = Mem()
    return _single
