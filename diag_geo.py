"""诊断卫星 CSV 表头与火箭接口的模式/耗时。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jd import geo  # noqa: E402

raw = geo._text(geo._get("https://celestrak.org/NORAD/elements/gp.php?GROUP=stations&FORMAT=csv"))
lines = raw.splitlines()
print("CSV 行数:", len(lines))
for ln in lines[:3]:
    print("  ", ln[:200])

for mode, limit, timeout in (("summary", 6, 15), ("detailed", 5, 40), ("summary", 10, 20)):
    t0 = time.time()
    try:
        d = geo._json(f"https://ll.thespacedevs.com/2.2.0/launch/upcoming/?limit={limit}&mode={mode}",
                      timeout=timeout)
        n = len(d.get("results", []))
        print(f"rocket {mode} limit={limit}: {n} 条, {time.time()-t0:.1f}s")
        if n:
            r = d["results"][0]
            print("   示例 keys:", sorted(r.keys())[:12])
            print("   name:", r.get("name"), "| net:", r.get("net"))
    except Exception as exc:  # noqa: BLE001
        print(f"rocket {mode} limit={limit}: FAIL {type(exc).__name__} {time.time()-t0:.1f}s")
