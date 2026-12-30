"""语义唤醒兜底：声学 KWS 之外，仍用识别文本判定唤醒词。

严格唤醒模式（wake_required=true）在 standby 先走 jd/kws_wake.py 的声学 KWS；
这里的字面 + 拼音容错保留，作为 KWS 关闭/未命中时的兜底：
1. 字面命中：「贾建国」「嗨贾建国」「建国」，以及旧名「贾维斯」系列（保留兼容）；
2. 拼音容错：识别常把人名写错（合成音把「嗨，贾维斯」识别成「脚为死」），
   所以在 3–6 个字的滑窗上比拼音编辑距离，比值 ≤ 0.34 也算唤醒。
默认是免唤醒模式（说内容就直接执行），唤醒词只是可选的前缀。
"""
from __future__ import annotations

import re

from pypinyin import lazy_pinyin

WAKE_WORDS = ["嗨贾建国", "嘿贾建国", "贾建国", "建国", "嗨，贾建国", "嘿，贾建国",
              "嗨贾维斯", "嘿贾维斯", "贾维斯", "hey jarvis", "hello jarvis", "jarvis"]
WAKE_PY = ["haijiajianguo", "heijiajianguo", "jiajianguo", "jianguo",
           "haijiaweisi", "heijiaweisi", "jiaweisi", "heyjarvis", "hellojarvis", "jarvis"]

_clean = re.compile(r"[\s，,。.!！?？、；;：:\"“”'']")
_keep = re.compile(r"[^0-9a-z\u4e00-\u9fff]")


def _norm(text: str) -> str:
    return _clean.sub("", (text or "").lower())


def _lev(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _pinyin(text: str) -> str:
    t = _keep.sub("", (text or "").lower())
    return "".join(lazy_pinyin(t))


def hit(text: str) -> tuple[bool, str]:
    """(是否唤醒, 唤醒词之后的命令)。"""
    raw = text or ""
    n = _norm(raw)
    if not n:
        return False, ""

    # 1) 字面
    for w in sorted(WAKE_WORDS, key=len, reverse=True):
        wn = _norm(w)
        if wn and wn in n:
            m = re.search(re.escape(w), raw, re.I)
            cmd = raw[m.end():] if m else n[n.index(wn) + len(wn):]
            return True, cmd.strip(" ，,。.!！?？")

    # 2) 拼音容错：滑窗 3–6 个汉字
    chars = "".join(re.findall(r"[\u4e00-\u9fff]", raw))
    for wlen in (6, 5, 4, 3):
        for i in range(0, max(0, len(chars) - wlen) + 1):
            seg = chars[i:i + wlen]
            py = _pinyin(seg)
            if not py:
                continue
            best = min(WAKE_PY, key=lambda w: _lev(py, w) / max(len(w), 1))
            ratio = _lev(py, best) / max(len(best), 1)
            limit = 0.34 if wlen >= 4 else 0.0     # 3 字窗只认精确拼音，压误触发
            if ratio <= limit:
                idx = raw.find(seg)
                cmd = raw[idx + len(seg):] if idx >= 0 else ""
                return True, cmd.strip(" ，,。.!！?？")
    return False, ""
