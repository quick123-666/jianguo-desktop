"""地球此刻：六张实时卡（航班、头顶卫星、地震、台风、新闻热点、下次火箭发射）。

全部走公开数据源，不需要 key；每个源独立超时，坏一张不影响其他五张。
本机实测：USGS / OpenSky / CelesTrak / thespacedevs / open-meteo 直连可用；
GDACS 走证书不校验（本机信任库缺根证书）；新闻用中新网与新浪国际 RSS（境外 RSS 全超时）。
"""
from __future__ import annotations

import csv
import io
import json
import math
import ssl
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

from jd import config

UA = {"User-Agent": "Mozilla/5.0 JarvisDesk/0.1"}
CTX = ssl._create_unverified_context()
CACHE_TTL = 180
TIMEOUT = 8


def _get(url: str, timeout: int = TIMEOUT, insecure: bool = False) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    kw = {"timeout": timeout}
    if insecure:
        kw["context"] = CTX
    with urllib.request.urlopen(req, **kw) as r:
        return r.read()


def _text(raw: bytes) -> str:
    for enc in ("utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def _json(url: str, timeout: int = TIMEOUT, insecure: bool = False):
    return json.loads(_text(_get(url, timeout, insecure)))


# ---------------------------------------------------------------- 地震
def quakes() -> dict:
    d = _json("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson")
    rows = []
    for f in d.get("features", []):
        p = f.get("properties") or {}
        c = (f.get("geometry") or {}).get("coordinates") or []
        mag = p.get("mag")
        if mag is None or len(c) < 2:
            continue
        rows.append({"mag": round(float(mag), 1), "place": p.get("place") or "",
                     "lon": c[0], "lat": c[1], "time": p.get("time")})
    rows.sort(key=lambda r: -r["mag"])
    return {"title": "地震", "unit": "震级", "points": rows[:8], "total": len(rows)}


# ---------------------------------------------------------------- 台风
def storms() -> dict:
    d = _json("https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
              "?eventlist=TC&alertlevel=green;orange;red", insecure=True)
    rows = []
    for f in d.get("features", []):
        p = f.get("properties") or {}
        g = f.get("geometry") or {}
        c = g.get("coordinates") or []
        rows.append({"name": p.get("eventname") or p.get("name") or "台风",
                     "alert": (p.get("alertlevel") or "").upper(),
                     "lon": c[-2] if len(c) >= 2 else None,
                     "lat": c[-1] if len(c) >= 2 else None,
                     "time": p.get("todate") or p.get("fromdate")})
    return {"title": "台风", "unit": "预警级", "points": rows[:8], "total": len(rows)}


def _cached(key: str, build, ttl: int = 900):
    """慢卡专用：自有缓存 + 一次重试 + 失败退回旧值。

    CelesTrak 与 thespacedevs 偶发超时（单独调用是秒级），不能因为一次抖动就让卡空掉。
    """
    path = config.APP / "cache" / f"{key}.json"
    if path.exists() and time.time() - path.stat().st_mtime < ttl:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    last: dict | None = None
    for _ in range(2):
        try:
            last = build()
            break
        except Exception:
            time.sleep(1.5)
            last = None
    if last is None:
        if path.exists():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
                old["stale"] = True
                return old
            except Exception:
                pass
        raise TimeoutError(f"{key} 取数失败且无旧缓存")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(last, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return last


# ---------------------------------------------------------------- 火箭
def launches() -> dict:
    def build() -> dict:
        d = _json("https://ll.thespacedevs.com/2.2.0/launch/upcoming/?limit=5&mode=detailed", timeout=45)
        rows = []
        for r in d.get("results", []):
            pad = r.get("pad") or {}
            loc = pad.get("location") or {}
            rows.append({"name": r.get("name") or "", "net": r.get("net") or "",
                         "pad": pad.get("name") or "", "site": loc.get("name") or "",
                         "lat": pad.get("latitude"), "lon": pad.get("longitude")})
            if len(rows) >= 6:
                break
        return {"title": "下次火箭发射", "unit": "倒计时", "points": rows, "total": len(rows)}

    return _cached("launches", build)


# ---------------------------------------------------------------- 航班
def flights() -> dict:
    bbox = "lamin=18&lomin=73&lamax=53&lomax=135"
    d = _json(f"https://opensky-network.org/api/states/all?{bbox}")
    rows = []
    for s in (d.get("states") or []):
        if len(s) < 11 or s[5] is None or s[6] is None:
            continue
        rows.append({"cs": (s[1] or "").strip() or s[0], "lon": s[5], "lat": s[6],
                     "alt": s[7] or 0, "vel": s[9] or 0, "country": s[2] or ""})
    rows.sort(key=lambda r: -r["alt"])
    return {"title": "航班", "unit": "架次", "points": rows[:400], "total": len(rows)}


# ---------------------------------------------------------------- 卫星
def _gmst_deg(jd: float, fr: float) -> float:
    """格林尼治恒星时（度）：把 TEME 坐标转成地面经纬度必须的一步。"""
    t = (jd - 2451545.0 + fr) / 36525.0
    sec = 67310.54841 + (876600 * 3600 + 8640184.812866) * t + 0.093104 * t * t - 6.2e-6 * t ** 3
    return (sec / 240.0) % 360.0


def satellites() -> dict:
    from sgp4.api import Satrec, jday

    def build() -> dict:
        # 必须请求 TLE 两行格式：默认的 csv 只给轨道根数，没有 TLE_LINE1/2 列
        raw = _text(_get("https://celestrak.org/NORAD/elements/gp.php?GROUP=stations&FORMAT=tle", timeout=20))
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        rows = []
        jd, fr = jday(*time.gmtime()[:6])
        theta = _gmst_deg(jd, fr)
        for i in range(0, len(lines) - 2, 3):
            name = lines[i].lstrip("0 ").strip()
            l1, l2 = lines[i + 1], lines[i + 2]
            if not (l1.startswith("1 ") and l2.startswith("2 ")):
                continue
            try:
                sat = Satrec.twoline2rv(l1, l2)
                err, pos, _v = sat.sgp4(jd, fr)
                if err != 0:
                    continue
                x, y, z = pos
                lon = (math.degrees(math.atan2(y, x)) - theta + 540.0) % 360.0 - 180.0
                lat = math.degrees(math.atan2(z, math.hypot(x, y)))
                rows.append({"name": name, "lat": lat, "lon": lon,
                             "alt": round(math.hypot(math.hypot(x, y), z) - 6371)})
            except Exception:
                continue
            if len(rows) >= 12:
                break
        return {"title": "头顶卫星", "unit": "在轨", "points": rows, "total": len(rows)}

    return _cached("satellites", build, ttl=300)   # 卫星位置要新鲜，5 分钟一刷


# ---------------------------------------------------------------- 新闻
FEEDS = [("中新网", "https://www.chinanews.com.cn/rss/scroll-news.xml"),
         ("新浪国际", "https://rss.sina.com.cn/news/world/focus15.xml"),
         ("人民网", "http://www.people.com.cn/rss/politics.xml")]


def news() -> dict:
    rows = []
    for name, url in FEEDS:
        try:
            root = ET.fromstring(_text(_get(url)))
        except Exception:
            continue
        for item in root.iter("item"):
            t = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if t:
                rows.append({"title": t, "link": link, "source": name})
            if len(rows) >= 10:
                break
        if len(rows) >= 10:
            break
    return {"title": "新闻热点", "unit": "条", "points": rows[:8], "total": len(rows)}


# ---------------------------------------------------------------- 汇总
CARDS = [("flights", flights), ("satellites", satellites), ("quakes", quakes),
         ("storms", storms), ("news", news), ("launches", launches)]

# 分批取数：四张快卡先并发，两张慢卡再并发一轮。
# 六张一起并发时实测 CelesTrak 与 thespacedevs 会被挤到超时（单独跑都是秒级）。
FAST_KEYS = ["flights", "quakes", "storms", "news"]
SLOW_KEYS = ["satellites", "launches"]


def snapshot(force: bool = False) -> dict:
    cache = config.APP / "cache" / "geo.json"
    if not force and cache.exists() and time.time() - cache.stat().st_mtime < CACHE_TTL:
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except Exception:
            pass
    out: dict = {"at": time.strftime("%Y-%m-%d %H:%M"), "cards": {}}
    table = dict(CARDS)

    def one(key):
        try:
            return key, table[key]()
        except Exception as exc:  # noqa: BLE001
            return key, {"title": table[key].__name__, "points": [], "total": 0,
                         "error": f"{type(exc).__name__}: {str(exc)[:80]}"}

    for batch in (FAST_KEYS, SLOW_KEYS):
        with ThreadPoolExecutor(max_workers=len(batch)) as pool:
            for key, data in pool.map(one, batch):
                out["cards"][key] = data
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return out


if __name__ == "__main__":
    snap = snapshot(force=True)
    for k, v in snap["cards"].items():
        err = v.get("error")
        print(f"{v.get('title')}({k}): 共 {v.get('total')} 条" + (f"  错误: {err}" if err else ""))
        for p in v.get("points", [])[:3]:
            print("   ", json.dumps(p, ensure_ascii=False)[:160])
