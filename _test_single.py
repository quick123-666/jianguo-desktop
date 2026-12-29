"""验收单实例锁：两个贾建国不能同时在听；第二个必须自己退出（exit 3）。

两段都测：
  1) 锁本身——两个子进程抢同一把锁，第二个拿不到；
  2) 真实链路——`python -m jd.main` 起两个，第二个写日志并 exit 3。
"""
import subprocess
import sys
import time
from pathlib import Path

PROJ = Path(__file__).resolve().parent
PY = sys.executable
fails = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        fails.append(name)


# ---- 1. 锁本身 ---------------------------------------------------------
LOCKER = r"""
import sys, time
sys.path.insert(0, r"%s")
from jd import single
s = single.Single("selftest-lock")
ok, why = s.acquire()
print("GOT" if ok else "BLOCKED", why, flush=True)
if ok:
    time.sleep(3)
    s.release()
""" % str(PROJ)

print("[1] 两个进程抢同一把锁")
a = subprocess.Popen([PY, "-c", LOCKER], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(1.2)
b = subprocess.run([PY, "-c", LOCKER], capture_output=True, text=True, timeout=30)
out_a = a.communicate(timeout=30)[0]
check("先来的拿到锁", out_a.startswith("GOT"), out_a.strip().splitlines()[0] if out_a.strip() else "")
check("后到的被挡住", b.stdout.startswith("BLOCKED"), b.stdout.strip().splitlines()[0] if b.stdout.strip() else "")
check("被挡的那个没报错崩", b.returncode == 0, f"rc={b.returncode}")

# ---- 2. 真实链路 -------------------------------------------------------
print("\n[2] 真实起两个 jd.main")
p1 = subprocess.Popen([PY, "-m", "jd.main", "--no-bar"], cwd=str(PROJ),
                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(20)                                    # 等它加载模型、拿锁、开麦
alive = p1.poll() is None
check("第一个起来了并在跑", alive, "" if alive else f"已退出 rc={p1.returncode}")
p2 = subprocess.run([PY, "-m", "jd.main", "--no-bar"], cwd=str(PROJ),
                    capture_output=True, text=True, timeout=90)
check("第二个退出码是 3", p2.returncode == 3, f"rc={p2.returncode}")
check("第二个说清了为什么", "已经有一个贾建国在跑" in p2.stdout, p2.stdout.strip().splitlines()[0] if p2.stdout.strip() else "")
try:
    p1.terminate()
    p1.wait(timeout=10)
except Exception:
    p1.kill()
time.sleep(1.5)

# ---- 3. 锁随进程退出释放 ------------------------------------------------
print("\n[3] 进程退出后锁自动放掉")
c = subprocess.run([PY, "-c", LOCKER], capture_output=True, text=True, timeout=30)
check("杀掉第一个后能重新拿到", c.stdout.startswith("GOT"), c.stdout.strip().splitlines()[0] if c.stdout.strip() else "")

print("\n" + ("全部通过" if not fails else f"没过的：{fails}"))
raise SystemExit(0 if not fails else 1)
