"""补充探测：国内可用的新闻 RSS、GDACS 跳过证书校验、sgp4 是否可用。"""
from __future__ import annotations

import ssl
import time
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 JarvisDesk/0.1"}

NEWS = {
    "中新网 RSS": "https://www.chinanews.com.cn/rss/scroll-news.xml",
    "新浪国际 RSS": "https://rss.sina.com.cn/news/world/focus15.xml",
    "人民网 RSS": "http://www.people.com.cn/rss/politics.xml",
    "澎湃 feedx": "https://feedx.net/rss/thepaper.xml",
    "联合早报": "https://www.zaobao.com.sg/rss.xml",
}

ctx = ssl._create_unverified_context()

for name, url in NEWS.items():
    t0 = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=6) as r:
            body = r.read(2000)
        print(f"OK   {name}: {len(body)}B {time.time()-t0:.1f}s head={body[:80]!r}")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL {name}: {type(exc).__name__}: {str(exc)[:70]}")

try:
    with urllib.request.urlopen(
        urllib.request.Request(
            "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH?eventlist=TC&alertlevel=green;orange;red",
            headers=UA), timeout=8, context=ctx) as r:
        body = r.read(3000)
    print(f"OK   GDACS(跳过证书): {r.status} {len(body)}B head={body[:100]!r}")
except Exception as exc:  # noqa: BLE001
    print(f"FAIL GDACS(跳过证书): {type(exc).__name__}: {str(exc)[:80]}")

try:
    from sgp4.api import Satrec, WGS72  # noqa: F401
    from sgp4.api import jday

    print("sgp4: 可用")
except Exception as exc:  # noqa: BLE001
    print(f"sgp4: {type(exc).__name__}: {exc}")
