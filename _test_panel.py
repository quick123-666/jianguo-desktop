"""验收「认人」面板（多人版）：能不能点开、成员列表对不对、每个按钮送出去的是什么。

不碰麦克风：只起一个状态条（Bar），用队列投状态、用 event_generate 模拟点按钮。
"""
import os
import queue
import sys
import time

from jd.bar import Bar

fails = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        fails.append(name)


def in_tk(fn, timeout=3.0):
    """把读控件的活丢回 Tk 线程执行——Tk 不是线程安全的，跨线程读会炸。"""
    box = queue.Queue()

    def run():
        try:
            box.put((True, fn()))
        except Exception as exc:  # noqa: BLE001
            box.put((False, f"{type(exc).__name__}: {exc}"))

    bar.root.after(0, run)
    return box.get(timeout=timeout)


def drain():
    got = []
    while True:
        try:
            got.append(bar.actions.get_nowait())
        except queue.Empty:
            return got


MEMBERS = [
    {"name": "建国", "role": "owner", "segments": 4, "threshold": 0.72, "verified": True,
     "at": "2026-12-29 15:30", "verified_at": "2026-12-29 15:31", "last_seen": "2026-12-29 15:40", "seen": 3},
    {"name": "小芳", "role": "member", "segments": 3, "threshold": 0.65, "verified": False,
     "at": "2026-12-29 15:35", "verified_at": "", "last_seen": "", "seen": 0},
]

bar = Bar().start()
time.sleep(2.0)
check("状态条起来了", bar.root is not None, "")
check("认人按钮存在", bar._voice_btn.cget("text") == "认人", bar._voice_btn.cget("text"))

print("\n[1] 没点「认人」时投状态，不许自己弹窗")
bar.voiceinfo({"state": "ok", "members": MEMBERS, "cands": 0, "who": "", "pending": ""})
time.sleep(0.5)
check("没弹窗", in_tk(lambda: bar._vw is not None)[1] is False, "")

print("\n[2] 点「认人」→ 主循环应当收到一条 voice 指令")
in_tk(lambda: bar._click_voice())
time.sleep(0.3)
check("收到 voice 指令", ("voice", "") in drain(), "")

print("\n[3] 一个人都没有时")
bar.voiceinfo({"state": "empty", "members": [], "cands": 2, "who": "", "pending": ""})
time.sleep(0.6)
ok, (exists, text) = in_tk(lambda: (bar._vw is not None, bar._vw_status.cget("text")))
check("面板出现", exists is True, "")
check("文案是「还没认人」", "还没认人" in text, text)
ok, n = in_tk(lambda: len(bar._vw_list.winfo_children()))
check("列表是空的", n == 0, f"{n} 行")
ok, note = in_tk(lambda: bar._vw_empty.cget("text"))
check("提示里写了候选段数", "候选样本 2 段" in note, note.replace("\n", " | ")[:60])

print("\n[4] 两个人时：列表两行，状态报人数")
bar.voiceinfo({"state": "pending", "members": MEMBERS, "cands": 0, "who": "建国", "pending": "小芳"})
time.sleep(0.6)
ok, (text, rows) = in_tk(lambda: (bar._vw_status.cget("text"), len(bar._vw_list.winfo_children())))
check("列表两行", rows == 2, f"{rows} 行")
check("文案报人数且点出谁没确认", ("2 个人" in text and "小芳" in text), text)

ok, labels = in_tk(lambda: [w.cget("text") for w in bar._vw_list.winfo_children()[1].winfo_children()])
check("第二行写了小芳和她的身份", any("小芳" in str(t) for t in labels), str(labels))
check("待确认的人标了待确认", any("待确认" in str(t) for t in labels), str(labels))
check("主人那行给了「改成成员」", any("改成成员" in str(t) for t in
                                 [w.cget("text") for w in bar._vw_list.winfo_children()[0].winfo_children()]),
      "")

print("\n[5] 录制态倒计时")
bar.voiceinfo({"state": "enrolling", "members": MEMBERS, "cands": 0, "who": "",
               "pending": "", "left": 9, "enroll_name": "老李"})
time.sleep(0.6)
ok, text = in_tk(lambda: bar._vw_status.cget("text"))
check("显示「正在录「老李」…还剩 9 秒」", ("正在录" in text and "老李" in text and "9" in text), text)

print("\n[6] 名字输入框 + 录这个名字")
in_tk(lambda: bar._vw_name.insert(0, "老李"))
in_tk(lambda: bar._vw_enroll.event_generate("<Button-1>"))
time.sleep(0.3)
got = [v for k, v in drain() if k == "voice_action"]
check("录这个名字 → enroll|老李", got == ["enroll|老李"], str(got))

print("\n[7] 三个底部按钮各发一条")
for attr, want in (("_vw_activate", "activate|"), ("_vw_refresh", "refresh|"), ("_vw_forget", "forget_all|")):
    in_tk(lambda a=attr: getattr(bar, a).event_generate("<Button-1>"))
    time.sleep(0.25)
got = [v for k, v in drain() if k == "voice_action"]
check("用攒的样本注册 → activate|", "activate|" in got, str(got))
check("刷新 → refresh|", "refresh|" in got, str(got))
check("全部清空 → forget_all|", "forget_all|" in got, str(got))

print("\n[8] 行里的「删」和「改成主人」")
row = in_tk(lambda: bar._vw_list.winfo_children()[1])
btns = in_tk(lambda: [(w.cget("text"), w) for w in bar._vw_list.winfo_children()[1].winfo_children()
                      if w.cget("text") in ("删", "改成成员", "改成主人")])[1]
for text, w in btns:
    in_tk(lambda w=w: w.event_generate("<Button-1>"))
    time.sleep(0.25)
got = [v for k, v in drain() if k == "voice_action"]
check("删 → remove|小芳", "remove|小芳" in got, str(got))
check("改角色 → role|小芳|owner", "role|小芳|owner" in got, str(got))

print("\n[9] 关掉面板不再自动弹")
in_tk(lambda: bar._close_voice_win())
time.sleep(0.3)
bar.voiceinfo({"state": "ok", "members": MEMBERS, "cands": 0, "who": "", "pending": ""})
time.sleep(0.5)
check("关掉后不再弹窗", in_tk(lambda: bar._vw is not None)[1] is False, "")

bar.close()
time.sleep(1.0)
print("\n" + ("全部通过" if not fails else f"没过的 {len(fails)} 项：{fails}"))
sys.stdout.flush()
# 解释器正常收尾时会把跨线程注册的 Tk async handler 当成本线程的来释放，报 Tcl_AsyncDelete。
# 那是测试脚本退出路径的问题（产品走 root.destroy()，日志里从未出现），结果已算完，直接硬退。
os._exit(0 if not fails else 1)
