"""大脑：OpenAI 兼容的 function calling 循环，默认接智谱 glm-4-flash（本机已有 key）。

模型只负责「说什么」和「调哪个工具」，真正执行在 jd/tools.py。
记忆分两层：会话上下文（最近 8 轮，落 dialog.jsonl 跨重启续上）+ 长期事实（facts.json，直接注入 system）。
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

from jd import config, tools

MAX_ROUNDS = 8
BUDGET = 900               # 一整轮对话的总时限（秒）；多步走七帽流水线，要给足时间
LOCK_WAIT = 150            # 等锁上限：另一轮还在跑时，最多等这么久再回话
DIALOG = config.plan("memory") / "dialog.jsonl"
DIALOG_KEEP = 500          # 文件最多留 500 轮，超了截断
LEARN = re.compile(r"(记住|我叫|我的名字|我住在|我家在|我喜欢|我不喜欢|以后都|别再|不要叫|我习惯)")
# 用户这句话是要动手，不是要聊天。命中就必须有 tool 调用，否则算空承诺。
ACTION = re.compile(r"(打开|启动|关闭|关掉|退出|切到|切换到|点开|点击|点一下|输入|打字|按下|按一下|搜索|滚动|拖|最小化|最大化|安装|卸载)")

SYSTEM = """你是贾建国，住在用户这台 Windows 电脑里的语音助手。规则：
1. 回答用中文口语，1-3 句，短、直、不含表情符号和 Markdown。
2. 要操作桌面必须调用工具，不许声称自己做了：
   - 单个动作（打开程序、点击、输入、按键、滚动、关窗）走 control_desktop；
   - 两步以上、带「然后/接着/再/并/搜索/核对」、或跨应用的活，一律走 desktop_task（七帽流水线：分步计划+逐步执行+核对）。
   不要因为步骤多就拒绝，先调工具；工具返回 ok=false 再说哪一步没成。
   这一轮如果没有调用任何工具，就不许说「已经打开了」「正在打开」这类话，只能问清楚或者直接说没做到。
3. 记日程调用 add_schedule，when 用 YYYY-MM-DD HH:MM，你自己按当前时间换算。
4. 工具返回 ok=false、unverified=true 或报错时，直接说哪一步没成，不要粉饰，也不要说「已经打开了」。
   用户说的应用名要原样传给工具，不要自行换成更常见的应用：说「豆包浏览器」就传「打开豆包浏览器」，不能改成「打开浏览器」。
   用户只说了应用名（没带「打开」）也按打开该应用处理。
5. 你被语音播报，所以别念路径、括号、编号。
6. 用户说过的事实可以直接用，别重复问；不确定就说不确定。
7. 用户说「忘掉…」「别记着了」时调用 forget，不要只用一句「好的我忘了」搪塞。
8. 上面如果有「正在办的事」，接着往下办；办完了直接说办完，别再问一遍要办什么。
9. 记忆是一个系统、按账号分清：共享记忆所有人都能用，私人记忆只有本人能用，不要把别人的私事说给当前说话人。
   调用 remember 时：个人偏好、姓名、习惯、私事传 scope="private"；公共约定、规则、大家都该知道的事传 scope="shared"。
当前说话人：{speaker}
当前时间：{now}
{memory}"""


class Brain:
    def __init__(self, cfg: dict):
        llm = cfg.get("llm") or {}
        self.base = (llm.get("base_url") or "").rstrip("/")
        self.model = llm.get("model") or "glm-4-flash"
        self.key = llm.get("api_key") or os.environ.get(llm.get("key_env") or "ZHIPU_API_KEY", "")
        self.history: list[dict] = self._load_dialog()
        self.facts: list[str] = self._load_facts()
        self.last_error = ""
        self.learned: str | None = None
        self._schema_override: list[dict] | None = None

    # -- 记忆：跨重启 --------------------------------------------------
    def _load_dialog(self, speaker: str = "", role: str = "owner") -> list[dict]:
        """对话记录按说话人隔离；没标 s 的老记录只给主人和未启用声纹时看。"""
        try:
            lines = DIALOG.read_text(encoding="utf-8").splitlines()[-DIALOG_KEEP:]
        except Exception:
            return []
        out: list[dict] = []
        for ln in lines:
            try:
                d = json.loads(ln)
                rec_s = str(d.get("s") or "")
                if rec_s and rec_s != speaker:
                    continue
                if not rec_s and speaker and role != "owner":
                    continue
                out += [{"role": "user", "content": d["u"]}, {"role": "assistant", "content": d["a"]}]
            except Exception:
                continue
        return out[-16:]

    def _load_facts(self, n: int = 12) -> list[str]:
        try:
            data = tools.recall()
            return [i["fact"] for i in (data.get("items") or [])][-n:]
        except Exception:
            return []

    def _memory_block(self, text: str = "", speaker: str | None = None) -> str:
        """三级取：先放在办的事（中期断点，按账号隔离），再按这句话检索相关旧事（共享+本人私卡），最后补事实兜底。"""
        who = (tools.actor().get("name") or "") if speaker is None else speaker
        parts: list[str] = []
        try:
            from jd import focus

            seg = focus.get(speaker=who)
            if seg:
                parts.append(seg)
        except Exception:
            pass
        if text:
            try:
                from jd import mem as memmod

                brief = memmod.mem().brief(text, k=5, viewer=who)
                if brief:
                    parts.append(brief)
            except Exception:
                pass
        if self.facts:
            parts.append("已知事实（用户曾说过的，优先遵守）：\n"
                         + "\n".join(f"- {f}" for f in self.facts[-6:]))
        try:
            from jd import abilities

            ah = abilities.hint()      # 装了额外能力才占预算，没装就是空串
            if ah:
                parts.append(ah)
        except Exception:
            pass
        return "\n".join(parts) if parts else "已知事实：暂无"

    def _note_focus(self, text: str, trace: list[dict], ok: bool, speaker: str = "") -> None:
        """真动过手就记进中期断点层：在办什么、走到哪一步。按说话人隔离。"""
        if not trace:
            return
        try:
            from jd import focus

            focus.set_task(text, speaker=speaker)
            path = "→".join(str(t.get("tool", "")) for t in trace)
            focus.note_step(f"{path}｜{'成功' if ok else '失败'}", speaker=speaker)
            if ok and not any(t.get("error") for t in trace):
                # 一步到位办完的（开个计算器这种），不留悬空任务，免得下次开机又问一遍
                focus.set_todo("", speaker=speaker)
        except Exception:
            pass

    def _save_turn(self, user: str, reply: str, speaker: str = "") -> None:
        try:
            DIALOG.parent.mkdir(parents=True, exist_ok=True)
            with DIALOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M"), "s": speaker,
                                    "u": user, "a": reply}, ensure_ascii=False) + "\n")
            lines = DIALOG.read_text(encoding="utf-8").splitlines()
            if len(lines) > DIALOG_KEEP:
                DIALOG.write_text("\n".join(lines[-DIALOG_KEEP:]) + "\n", encoding="utf-8")
        except Exception:
            pass

    def _auto_learn(self, text: str) -> str | None:
        """用户话里带「记住/我叫/我喜欢…」就落成长期事实，这是自学习的最小闭环。"""
        if len(text) < 5 or not LEARN.search(text):
            return None
        try:
            tools.remember(fact=text)
            self.facts = self._load_facts()
            self.learned = text
            return text
        except Exception:
            return None

    def _learn_skill(self, text: str, trace: list[dict]) -> None:
        """这一轮真动过手、且每步都成功，就交给技能层：同类攒够两次自动出技能卡。"""
        if not trace:
            return
        try:
            from jd import skills

            steps = [{"tool": t.get("tool"), "args": t.get("args") or {}} for t in trace]
            skills.learn(text, steps, all(bool(t.get("ok")) for t in trace))
        except Exception:
            pass

    # -- HTTP ---------------------------------------------------------
    def _post(self, messages: list[dict], use_tools: bool = True, force_tool: str | None = None) -> dict:
        body = {"model": self.model, "messages": messages, "temperature": 0.3, "max_tokens": 800}
        if use_tools:
            # 子集由 chat 循环经 _schema_override 下发；留空时给全量。
            body["tools"] = getattr(self, "_schema_override", None) or tools.schemas()
            body["tool_choice"] = ({"type": "function", "function": {"name": force_tool}}
                                   if force_tool else "auto")
        req = urllib.request.Request(
            f"{self.base}/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=45) as r:
            return json.loads(r.read().decode("utf-8"))

    # -- 对话 ---------------------------------------------------------
    def chat(self, text: str, speaker: str | None = None, role: str | None = None) -> tuple[str, list[dict]]:
        """返回 (要播报的答复, 本轮工具调用记录)。记忆按当前说话人分清共享/私人。"""
        if not self.key:
            return "我还没有接上大模型，先在配置里填一个 API Key。", []
        self.learned = None
        act = tools.actor()
        who = (act.get("name") or "") if speaker is None else (speaker or "")
        role_now = (act.get("role") or "owner") if role is None else (role or "member")
        who_label = (f"{who}（{'主人' if role_now == 'owner' else '成员'}）" if who
                     else "未识别（没启用声纹，或没认出说话人）")
        self.history = self._load_dialog(who, role_now)
        self.facts = self._load_facts()
        sys_msg = {"role": "system", "content": SYSTEM.format(
            now=time.strftime("%Y-%m-%d %H:%M %A"), speaker=who_label,
            memory=self._memory_block(text, speaker=who))}
        messages = [sys_msg, *self.history[-8:], {"role": "user", "content": text}]
        cats = tools.classify(text)
        trace: list[dict] = []
        force_next: str | None = None
        nudged = False
        fail_key, fail_streak = None, 0
        t0 = time.time()
        for _ in range(MAX_ROUNDS):
            if time.time() - t0 > BUDGET:      # 总时限：不许让用户干等着
                self.last_error = "budget"
                self._note_focus(text, trace, False, speaker=who)
                return "这步拖太久了，我先停下来。你说具体点，或者我重试一次。", trace
            # 首轮按意图只给相关工具子集；已经动过手后放开全量，避免二轮缺工具。
            schema = tools.schemas_for(cats) if not trace else tools.schemas()
            candidates = [t.get("function", {}).get("name") for t in schema]
            self._schema_override = schema
            try:
                data = self._post(messages, force_tool=force_next)
            except urllib.error.HTTPError as exc:
                self.last_error = f"HTTP {exc.code}"
                return {401: "模型说密钥不对，检查一下 API Key。", 429: "模型那边限流了，等下再问。",
                        402: "模型账户余额不够了。"}.get(exc.code, f"模型报错了：HTTP {exc.code}"), trace
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"{type(exc).__name__}: {exc}"
                return "我暂时连不上模型，稍后再试。", trace

            msg = (data.get("choices") or [{}])[0].get("message") or {}
            calls = msg.get("tool_calls") or []
            if not calls:
                reply = (msg.get("content") or "").strip()
                # 空承诺拦截：让做事却一个工具都没调 → 先提醒一遍，还不调就强制它调
                if ACTION.search(text) and not trace:
                    want = "desktop_task" if "desktop_multi" in cats else "control_desktop"
                    if not nudged:
                        nudged = True
                        messages.append({"role": "system", "content":
                                         f"你刚才只回了一句话，没有调用任何工具。用户是在让"
                                         f"你动手做事，现在必须调用 {want} 去做，不许只用文字答应。"})
                        continue
                    if not force_next:
                        force_next = want
                        messages.append({"role": "system", "content":
                                         f"再强调一次：直接调用 {want} 执行用户的指令。"})
                        continue
                if ACTION.search(text) and not trace:
                    reply = f"这一步我没真做成，只是嘴上说了：{reply} 你再让我做一次，我重试。"
                self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
                self.history = self.history[-16:]
                self._save_turn(text, reply, speaker=who)
                self._auto_learn(text)
                self._learn_skill(text, trace)
                self._note_focus(text, trace, all(bool(t.get("ok")) for t in trace), speaker=who)
                tools.log_routing({"text": text, "route": cats, "candidates": candidates,
                                   "chosen": None, "ok": not (ACTION.search(text) and not trace),
                                   "nudged": nudged, "forced": bool(force_next)})
                return reply or "嗯，我在。", trace

            messages.append(msg)
            for tc in calls:
                name = (tc.get("function") or {}).get("name", "")
                raw_args = (tc.get("function") or {}).get("arguments") or "{}"
                try:
                    args = json.loads(raw_args)
                except Exception:
                    args = {}
                result = tools.call(name, args)
                trace.append({"tool": name, "args": args, "ok": bool(result.get("ok")),
                              "sec": result.get("sec"), "error": result.get("error"),
                              "route": cats, "candidates": candidates,
                              "upgraded": result.get("upgraded_from")})
                tools.log_routing({"text": text, "route": cats, "candidates": candidates,
                                   "chosen": name, "ok": bool(result.get("ok")),
                                   "sec": result.get("sec"), "upgraded": result.get("upgraded_from"),
                                   "nudged": nudged, "forced": bool(force_next),
                                   "error": result.get("error")})
                messages.append({"role": "tool", "tool_call_id": tc.get("id", ""),
                                 "content": json.dumps(result, ensure_ascii=False)[:2000]})
                # 重复失败熔断：同一工具同一参数连续失败 2 次立即停手，不原地打转打满轮数
                ck = (name, json.dumps(args, ensure_ascii=False, sort_keys=True))
                if not result.get("ok"):
                    fail_streak = fail_streak + 1 if fail_key == ck else 1
                    fail_key = ck
                    if fail_streak >= 2:
                        err_txt = str(result.get("error") or "执行失败")[:60]
                        self.last_error = "repeat_fail"
                        self._note_focus(text, trace, False, speaker=who)
                        return (f"我用同一种方法连续试了两次都没成功（{err_txt}），已经停下来不再硬试了，"
                                "你换个说法或者让我换个方式再试。"), trace
                else:
                    fail_key, fail_streak = None, 0
        self._note_focus(text, trace, False, speaker=who)
        return "这一步有点绕，我先停一下，你说具体点。", trace
