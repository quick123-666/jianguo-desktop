"""极简状态条：一条窄窗常驻屏底，显示「待命 / 在听 / 在想 / 在说」和最近一句字幕。

右侧控件：「认人」（声纹认证与管理面板）、「暂停」暂停/恢复聆听（落一个标志文件，跨进程可读）、
「📌」点亮才置顶。
Tk 在自己的线程里跑 mainloop，别的线程只用队列投递，避免跨线程碰控件。

声纹面板是「显示 + 发指令」：状态由主循环算好投进队列（`voiceinfo`），
按钮点下去只往 `actions` 里塞一条 ("voice_action", 名字)，真正的活在主循环里干。
"""
from __future__ import annotations

import ctypes
import pathlib
import queue
import threading
import tkinter as tk

BG = "#0b0f14"
FG = "#e6f3ff"
DIM = "#6f8ba6"
NAME_FG = "#9fd0ff"
PIN_ON = "#ffd479"        # 图钉点亮色：暖黄，一眼看出「这条现在是钉住的」
COLORS = {"待命": "#4a5b6b", "在听": "#3fd0ff", "在想": "#ffc857", "在说": "#5ce08a",
          "暂停": "#8a6b3a", "出错": "#ff6b6b"}
APP_NAME = "贾建国"
ENROLL_SCRIPT = (
    "这是我自己录的声音，以后听到这个声音就是我。\n"
    "平时我会交代事情，也会随便聊天说些日常。\n"
    "你不用管我念什么字，只要记住我的嗓音。"
)


class Bar:
    def __init__(self, width: int = 760, height: int = 62, bottom: int = 40):
        self.width, self.height, self.bottom = width, height, bottom
        self.q: queue.Queue = queue.Queue()
        self.actions: queue.Queue = queue.Queue()     # 主循环来取：("pause", "")
        self.closed = False                            # 点了标题栏的 ❌，主循环据此退出进程
        self.root = None
        self.pinned = self._load_pin()                 # 图钉状态：点亮才置顶，选择跨重启保留
        self._vw = None                                # 声纹面板（点了「认人」才建）
        self._vw_want = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    # -- 对外接口（任意线程） -----------------------------------------
    def start(self) -> "Bar":
        self._thread.start()
        return self

    def state(self, name: str) -> None:
        self.q.put(("state", name))

    def subtitle(self, text: str) -> None:
        self.q.put(("sub", text))

    def hint(self, text: str) -> None:
        self.q.put(("hint", text))

    def close(self) -> None:
        self.q.put(("close", ""))

    def voiceinfo(self, payload: dict) -> None:
        """把声纹当前状态交给 Tk 线程：没面板就开一个，已经开着就刷新。"""
        self.q.put(("voiceinfo", payload))

    # -- 图钉：点亮才置顶，选择记在 ~/.jardesk/pinned ------------------
    @staticmethod
    def _pin_file() -> pathlib.Path:
        return pathlib.Path.home() / ".jardesk" / "pinned"

    def _load_pin(self) -> bool:
        try:
            return self._pin_file().read_text(encoding="utf-8").strip() == "1"
        except Exception:
            return False

    def _toggle_pin(self) -> None:
        self.pinned = not self.pinned
        try:
            if self.root is not None:
                self.root.attributes("-topmost", self.pinned)
            self._pin_btn.configure(fg=PIN_ON if self.pinned else DIM)
            f = self._pin_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("1" if self.pinned else "0", encoding="utf-8")
        except Exception:
            pass

    # -- 声纹面板：只负责显示和发指令 ---------------------------------
    def _click_voice(self) -> None:
        self._vw_want = True                      # 点了才建面板；没点的时候推状态不该弹窗
        self.actions.put(("voice", ""))           # 主循环收到后把状态推回来，面板随之打开

    @staticmethod
    def _panel_btn(parent, text: str, cmd, compact: bool = False, side: str = "left") -> tk.Label:
        lb = tk.Label(parent, text=text, fg=DIM, bg="#141a21", cursor="hand2",
                      font=("Microsoft YaHei UI", 9 if compact else 11),
                      padx=5 if compact else 10, pady=1 if compact else 6)
        lb.pack(side=side, padx=(0, 6 if compact else 10))
        lb.bind("<Button-1>", lambda _e: cmd())
        lb.bind("<Enter>", lambda _e: lb.configure(bg="#20262e"))
        lb.bind("<Leave>", lambda _e: lb.configure(bg="#141a21"))
        return lb

    def _close_voice_win(self) -> None:
        """关掉面板：不再自动弹回来，等下一次点「认人」。"""
        self._vw_want = False
        try:
            if self._vw is not None:
                self._vw.destroy()
        except Exception:
            pass
        self._vw = None

    def _voice_window(self):
        """面板不存在就建一个；已经开着就返回现有的。

        版面（自上而下）：标题 → 大字状态 → 成员列表 → 「新成员名字」输入条 + 录 15 秒
        → 用攒的样本注册 / 刷新 / 全清。
        """
        try:
            if getattr(self, "_vw", None) is not None and self._vw.winfo_exists():
                return self._vw
        except Exception:
            pass
        w = tk.Toplevel(self.root)
        w.title("声纹 / 用户认证")
        w.configure(bg=BG)
        w.resizable(False, False)
        w.attributes("-topmost", True)
        w.protocol("WM_DELETE_WINDOW", self._close_voice_win)
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        w.geometry(f"480x620+{max(0, sw - 520)}+{max(0, sh - 880)}")
        self._dark_title(w)
        self._vw = w

        pad = tk.Frame(w, bg=BG)
        pad.pack(fill="both", expand=True, padx=20, pady=14)

        tk.Label(pad, text="声纹 / 用户认证", fg=NAME_FG, bg=BG,
                 font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w")
        self._vw_status = tk.Label(pad, text="读取中…", fg=FG, bg=BG,
                                   font=("Microsoft YaHei UI", 12), anchor="w", justify="left")
        self._vw_status.pack(anchor="w", pady=(8, 6))

        # 照着念的文稿：一打开面板就常驻可见，录音时整段高亮
        self._vw_script_title = tk.Label(
            pad, text="照着念这段（约 15 秒，认嗓音不认字）：", fg=DIM, bg=BG,
            anchor="w", justify="left", font=("Microsoft YaHei UI", 10))
        self._vw_script_title.pack(anchor="w", pady=(2, 4))
        script_box = tk.Frame(pad, bg="#141c26")
        script_box.pack(fill="x", pady=(0, 10))
        self._vw_script_box = script_box
        self._vw_script = tk.Label(
            script_box, text=ENROLL_SCRIPT, fg=FG, bg="#141c26", anchor="w",
            justify="left", wraplength=414, padx=10, pady=8,
            font=("Microsoft YaHei UI", 11))
        self._vw_script.pack(fill="x")

        # 成员列表（每行一个名字 + 段数/判定线/角色/状态 + 两个小按钮）
        self._vw_list = tk.Frame(pad, bg=BG)
        self._vw_list.pack(fill="x", pady=(0, 10))
        self._vw_empty = tk.Label(pad, text="", fg=DIM, bg=BG, anchor="w", justify="left",
                                  font=("Microsoft YaHei UI", 10))
        self._vw_empty.pack(anchor="w", pady=(0, 8))

        # 新增成员：先输名字，再点录
        row = tk.Frame(pad, bg=BG)
        row.pack(fill="x", pady=(2, 8))
        tk.Label(row, text="新成员名字", fg=DIM, bg=BG,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._vw_name = tk.Entry(row, width=10, bg="#141a21", fg=FG, insertbackground=FG,
                                 relief="flat", font=("Microsoft YaHei UI", 11))
        self._vw_name.pack(side="left", padx=(8, 10), ipady=3)
        self._vw_enroll = self._panel_btn(row, "录这个名字（15 秒）", self._click_enroll)

        b2 = tk.Frame(pad, bg=BG)
        b2.pack(fill="x", pady=(2, 0))
        self._vw_activate = self._panel_btn(
            b2, "用攒的样本注册", lambda: self.actions.put(("voice_action", "activate|")))
        self._vw_refresh = self._panel_btn(
            b2, "刷新", lambda: self.actions.put(("voice_action", "refresh|")))
        self._vw_forget = self._panel_btn(
            b2, "全部清空", lambda: self.actions.put(("voice_action", "forget_all|")))

        self._vw_sig = None
        return w

    def _click_enroll(self) -> None:
        """录谁的声音：名字从输入框来，空着就让它自己起名。"""
        try:
            name = self._vw_name.get().strip()
        except Exception:
            name = ""
        self.actions.put(("voice_action", f"enroll|{name}"))

    def _voice_row(self, parent, u: dict) -> None:
        """列表里的一行：名字、角色、段数、判定线、状态，右边两个操作。"""
        f = tk.Frame(parent, bg="#0f141a")
        f.pack(fill="x", pady=1)
        owner = u.get("role") == "owner"
        ok = u.get("verified")
        name = tk.Label(f, text=u.get("name", ""), fg=NAME_FG, bg="#0f141a",
                        font=("Microsoft YaHei UI", 11, "bold"))
        name.pack(side="left", padx=(8, 6), pady=4)
        role = "主人" if owner else "成员"
        state = "已确认" if ok else "待确认"
        info = f"{role} · {u.get('segments', 0)}段 · 线{u.get('threshold', '-')} · {state}"
        tk.Label(f, text=info, fg=(FG if ok else COLORS["在想"]), bg="#0f141a",
                 font=("Microsoft YaHei UI", 9)).pack(side="left")
        # 右边：改角色 / 删
        self._panel_btn(f, "删", lambda: self.actions.put(
            ("voice_action", f"remove|{u.get('name', '')}")), compact=True, side="right")
        self._panel_btn(f, ("改成成员" if owner else "改成主人"),
                        lambda: self.actions.put(
                            ("voice_action",
                             f"role|{u.get('name', '')}|{'member' if owner else 'owner'}")),
                        compact=True, side="right")

    def _update_voice(self, d: dict) -> None:
        if not self._vw_want:                     # 没点过「认人」就不弹窗，状态静默丢掉
            return
        if self._voice_window() is None:
            return
        sig = str(d)                              # 没变就不重建控件，免得列表一直闪
        if sig == getattr(self, "_vw_sig", None):
            return
        self._vw_sig = sig

        st = d.get("state", "empty")
        members = d.get("members") or []
        n = len(members)
        who = d.get("who") or ""
        pending = d.get("pending") or ""
        if st == "enrolling":
            wn = d.get("enroll_name") or "新成员"
            text, color = f"正在录「{wn}」…还剩 {d.get('left', 0)} 秒，连着说几句", COLORS["在听"]
        elif not n:
            text, color = "还没认人：现在谁说话我都听", DIM
        elif pending:
            text, color = f"认 {n} 个人 · 「{pending}」还没确认：让他随便说一句", COLORS["在想"]
        else:
            text, color = f"认 {n} 个人 · " + (f"刚才是「{who}」" if who else "在听"), COLORS["在说"]
        self._vw_status.configure(text=text, fg=color)
        # 文稿只在录音时露出来：平常不用念稿，留着它就是一块空白
        if st == "enrolling":
            self._vw_script_title.pack(anchor="w", pady=(2, 4), before=self._vw_list)
            self._vw_script_box.pack(fill="x", pady=(0, 10), before=self._vw_list)
            self._vw_script_title.configure(text="照着念下面这段（正在录音，请连着念）：", fg=COLORS["在听"])
            self._vw_script.configure(fg=COLORS["在听"])
        else:
            self._vw_script_title.pack_forget()
            self._vw_script_box.pack_forget()
        try:
            self._vw.geometry(f"480x{620 if st == 'enrolling' else 420}")
        except Exception:
            pass

        for child in self._vw_list.winfo_children():
            child.destroy()
        for u in members:
            self._voice_row(self._vw_list, u)

        notes = []
        if not n:
            notes.append(f"候选样本 {d.get('cands', 0)} 段——先自然说几句，攒够 3 段再说「认我」，")
            notes.append("或者在上面输个名字，点「录这个名字」")
        else:
            notes.append("口令：「我叫张三」注册新的人　「都有谁」报名册")
            notes.append("「忘掉张三的声音」删人")
        if d.get("stranger_chat"):
            notes.append("现在允许陌生人对话（能聊，但不能动手）")
        else:
            notes.append("不认的声音不回应；只有主人能操作桌面")
        self._vw_empty.configure(text="\n".join(notes))

        busy = st == "enrolling"
        self._vw_enroll.configure(fg=(DIM if busy else FG))
        self._vw_activate.configure(fg=(FG if (not busy and d.get("cands", 0) >= 3) else DIM))
        self._vw_forget.configure(fg=(FG if (not busy and (n or d.get("cands"))) else DIM))

    # -- Tk 线程 ------------------------------------------------------
    @staticmethod
    def _dark_title(root: tk.Tk) -> None:
        """让 Windows 标题栏跟着走深色，不然一条黑状态条顶着白标题栏很突兀。"""
        try:
            u32 = ctypes.windll.user32
            hwnd = u32.GetParent(root.winfo_id()) or root.winfo_id()
            dark = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        except Exception:
            pass

    def _on_close(self) -> None:
        """点标题栏的 ❌：不只是关窗，要让主循环把整个进程停掉。"""
        self.closed = True
        try:
            if self.root is not None:
                self.root.destroy()
        except Exception:
            pass

    def _run(self) -> None:
        root = tk.Tk()
        root.title(APP_NAME)
        self.root = root
        root.attributes("-topmost", self.pinned)   # 只有图钉点亮才置顶
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        x = max(0, sw - self.width - 24)          # 停靠右下角，尽量不压中间的聊天窗口
        root.geometry(f"{self.width}x{self.height}+{x}+{sh - self.height - 90}")
        root.update_idletasks()
        self._dark_title(root)
        # 标准标题栏会额外占高度：按实际差把窗口压到屏底
        cap = max(0, root.winfo_rooty() - root.winfo_y())
        root.geometry(f"{self.width}x{self.height}+{x}+{sh - self.height - cap - self.bottom}")

        frame = tk.Frame(root, bg=BG)
        frame.pack(fill="both", expand=True, padx=18, pady=10)

        right = tk.Frame(frame, bg=BG)
        right.pack(side="right", padx=(16, 0))

        def button(text: str, cmd) -> tk.Label:
            lb = tk.Label(right, text=text, fg=DIM, bg=BG, cursor="hand2",
                          font=("Microsoft YaHei UI", 12))
            lb.pack(side="right", padx=(16, 0))
            lb.bind("<Button-1>", lambda _e: cmd())
            lb.bind("<Enter>", lambda _e: lb.configure(fg=FG))
            lb.bind("<Leave>", lambda _e: lb.configure(fg=DIM))
            return lb

        # 图钉：点亮才保持最前；熄了就跟普通窗口一样，被挡住也正常
        self._pin_btn = tk.Label(right, text="📌", bg=BG, cursor="hand2",
                                 fg=(PIN_ON if self.pinned else DIM),
                                 font=("Segoe UI Emoji", 12))
        self._pin_btn.pack(side="right", padx=(0, 18))
        self._pin_btn.bind("<Button-1>", lambda _e: self._toggle_pin())
        self._pin_btn.bind("<Enter>", lambda _e: self._pin_btn.configure(bg="#20262e"))
        self._pin_btn.bind("<Leave>", lambda _e: self._pin_btn.configure(bg=BG))

        self._pause_btn = button("暂停", lambda: self.actions.put(("pause", "")))
        self._voice_btn = button("认人", lambda: self._click_voice())

        left = tk.Frame(frame, bg=BG)
        left.pack(side="left")
        tk.Label(left, text=APP_NAME, fg=NAME_FG, bg=BG,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(side="left", padx=(0, 14))
        self._dot = tk.Label(left, text="●", fg=COLORS["待命"], bg=BG, font=("Microsoft YaHei UI", 16))
        self._dot.pack(side="left", padx=(0, 8))
        self._label = tk.Label(left, text="待命", fg=FG, bg=BG, font=("Microsoft YaHei UI", 13))
        self._label.pack(side="left")

        self._sub = tk.Label(frame, text="直接说要干什么，我在听", fg=DIM, bg=BG,
                             font=("Microsoft YaHei UI", 12), anchor="w")
        self._sub.pack(side="left", fill="x", expand=True, padx=(18, 0))

        self._state = "待命"

        def pump() -> None:
            try:
                while True:
                    kind, val = self.q.get_nowait()
                    if kind == "close":
                        self.closed = True
                        root.destroy()
                        return
                    if kind == "state":
                        self._state = val or "待命"
                        self._dot.configure(fg=COLORS.get(self._state, DIM))
                        self._label.configure(text=self._state)
                        self._pause_btn.configure(text="继续" if self._state == "暂停" else "暂停")
                    elif kind == "sub":
                        self._sub.configure(text=(val or "")[:120], fg=FG)
                    elif kind == "hint":
                        self._sub.configure(text=(val or "")[:120], fg=DIM)
                    elif kind == "voiceinfo":
                        try:
                            self._update_voice(val or {})
                        except Exception:
                            pass
            except queue.Empty:
                pass
            root.after(80, pump)

        pump()
        root.mainloop()
