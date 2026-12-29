"""探测六卡数据源在本机网络下是否可达（每源 6 秒超时，只读 GET）。"""
from __future__ import annotations

import json
import time
import urllib.request

UA = {"User-Agent": "JarvisDesk/0.1"}

SOURCES = {
    "地震 USGS": "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson",
    "台风 GDACS": "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH?eventlist=TC&alertlevel=green;orange;red",
    "火箭 thespacedevs": "https://ll.thespacedevs.com/2.2.0/launch/upcoming/?limit=3&mode=summary",
    "航班 OpenSky": "https://opensky-network.org/api/states/all?lamin=20&lomin=100&lamax=45&lomax=130",
    "卫星 CelesTrak": "https://celestrak.org/NORAD/elements/gp.php?GROUP=stations&FORMAT=csv",
    "新闻 GDELT": "https://api.gdeltproject.org/api/v2/doc/doc?query=earthquake&mode=artlist&maxrecords=3&format=json&sort=datedesc",
    "新闻 BBC": "http://feeds.bbci.co.uk/news/world/rss.xml",
    "天气 open-meteo": "https://api.open-meteo.com/v1/forecast?latitude=32.44&longitude=105.84&current=temperature_2m",
    "地磁 SWPC": "https://services.swpc.noaa.gov/json/planetary_k_index_1m.json",
}

for name, url in SOURCES.items():
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=6) as r:
            body = r.read(4000)
        print(f"OK   {name}: HTTP {r.status}, {len(body)}B, {time.time()-t0:.1f}s, head={body[:60]!r}")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL {name}: {type(exc).__name__}: {str(exc)[:80]}, {time.time()-t0:.1f}s")

try:
    import sgp4  # noqa: F401

    print("sgp4: 已装")
except Exception:
    print("sgp4: 未装")
