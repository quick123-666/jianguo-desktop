"""地球此刻：一张 2D 世界图 + 六张实时卡。

独立窗口进程（GUI 不做全息/3D/手势，只有地图与卡）：
    pythonw.exe -m jd.earthwin          # 状态条点「地球」按钮也走这条

数据来自 jd.geo.snapshot()（六源各自超时，坏一张不影响其余五张）。
"""
from __future__ import annotations

import datetime as dt
import json
import queue
import threading
import time
import tkinter as tk
import urllib.request
from typing import Any

from jd import config, geo

W, H = 1200, 780
MX, MY, MW, MH = 20, 56, 1160, 580          # 地图区：2:1，正好等距圆柱
CARD_Y, CARD_W, CARD_H, GAP = 650, 187, 112, 7

BG, SEA, LAND, GRID, EQ = "#05080d", "#071521", "#123047", "#0c2030", "#173a52"
TXT, DIM, VAL = "#7fa6bd", "#4c6a7d", "#e8f4ff"
C_FLIGHT, C_SAT, C_QUAKE, C_STORM, C_ROCKET = "#ffd07a", "#6fe3ff", "#ff6b57", "#c08bff", "#ffffff"

F_TITLE = ("Microsoft YaHei UI", 20, "bold")
F_HEAD = ("Microsoft YaHei UI", 9)
F_VAL = ("Microsoft YaHei UI", 16, "bold")
F_LINE = ("Microsoft YaHei UI", 8)
F_TIP = ("Microsoft YaHei UI", 8)

LAND_URLS = [
    "https://cdn.jsdelivr.net/npm/world-atlas@2/land-110m.json",
    "https://unpkg.com/world-atlas@2/land-110m.json",
]


# ------------------------------------------------------------------ 陆地轮廓
def _topo_polys(topo: dict) -> list:
    tr = topo["transform"]
    kx, ky = tr["scale"]
    bx, by = tr["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * kx + bx, y * ky + by))
        arcs.append(pts)

    def ring(idx):
        pts: list = []
        for i in idx:
            a = arcs[i] if i >= 0 else arcs[~i][::-1]
            pts.extend(a if not pts else a[1:])
        return pts

    polys = []
    for g in topo["objects"]["land"]["geometries"]:
        if g.get("type") == "Polygon":
            polys.append([ring(r) for r in g["arcs"]])
        elif g.get("type") == "MultiPolygon":
            for p in g["arcs"]:
                polys.append([ring(r) for r in p])
    return polys


def load_land() -> list:
    """取一次低精度世界轮廓并缓存；失败就返回空（地图只剩网格，程序不崩）。"""
    cache = config.APP / "cache" / "land110m.json"
    if cache.exists():
        try:
            return _topo_polys(json.loads(cache.read_text(encoding="utf-8")))
        except Exception:
            pass
    for url in LAND_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 JarvisDesk/0.1"})
            raw = urllib.request.urlopen(req, timeout=12).read()
            topo = json.loads(raw)
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(raw.decode("utf-8"), encoding="utf-8")
            return _topo_polys(topo)
        except Exception:
            continue
    return []


# ------------------------------------------------------------------ 工具
def px(lon: float, lat: float) -> tuple[float, float]:
    return MX + (float(lon) + 180.0) / 360.0 * MW, MY + (90.0 - float(lat)) / 180.0 * MH


def cut(s: Any, n: int = 24) -> str:
    """按显示宽度截断：中文算 2 宽。"""
    s = str(s or "").replace("\n", " ")
    out, wide = "", 0
    for ch in s:
        wide += 2 if ord(ch) > 127 else 1
        if wide > n * 2:
            return out + "…"
        out += ch
    return out


def local_time(iso: str) -> str:
    try:
        d = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
        return d.strftime("%m-%d %H:%M")
    except Exception:
        return iso or "—"


def _summary(key: str, data: dict) -> tuple[str, list[str]]:
    """一张卡的（主值、三行摘要）。"""
    pts = data.get("points") or []
    total = data.get("total") or len(pts)
    if key == "flights":
        return f"{total:,} 架次", [f"{cut(p.get('cs'), 10)}  {int(p.get('alt') or 0):,}m" for p in pts[:3]]
    if key == "satellites":
        return f"{total} 颗", [f"{cut(p.get('name'), 14)}  {p.get('alt')}km" for p in pts[:3]]
    if key == "quakes":
        return f"{total} 次", [f"M{p.get('mag')}  {cut(p.get('place'), 18)}" for p in pts[:3]]
    if key == "storms":
        return f"{total} 个", [f"{cut(p.get('name'), 10)}  {p.get('alert') or '—'}" for p in pts[:3]]
    if key == "news":
        return f"{total} 条", [cut(p.get("title"), 26) for p in pts[:3]]
    if key == "launches":
        return (f"{total} 次", [f"{cut(p.get('name'), 14)}  {local_time(p.get('net'))}" for p in pts[:3]])
    return str(total), []


# ------------------------------------------------------------------ 窗口
class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.snap: dict | None = None
        self.busy = False
        self.last = 0.0
        self.land: list = []

        cv = tk.Canvas(root, width=W, height=H, bg=BG, highlightthickness=0)
        cv.pack(fill="both", expand=True)
        self.cv = cv

        cv.create_text(MX, 26, text="地球此刻", anchor="w", fill=VAL, font=F_TITLE)
        self.head = cv.create_text(W - MX, 26, text="取数中…", anchor="e", fill=TXT, font=F_HEAD)
        cv.create_text(MX, 48, text="六张实时卡：航班 · 头顶卫星 · 地震 · 台风 · 新闻 · 下次火箭", anchor="w", fill=DIM, font=F_LINE)
        cv.create_text(MX, H - 12, text="Esc 关闭 · F5 刷新 · 源：USGS / OpenSky / CelesTrak / GDACS / 中新网 / thespacedevs",
                       anchor="w", fill=DIM, font=F_TIP)

        self.draw_base()
        self.draw_cards_placeholder()

        root.bind("<Escape>", lambda _e: root.destroy())
        root.bind("<F5>", lambda _e: self.refresh(force=True))
        threading.Thread(target=self._land_worker, daemon=True).start()
        self.refresh()
        root.after(600, self.poll)

    # ---------------- 后台取数与轮廓
    def _land_worker(self) -> None:
        land = load_land()
        self.land = land
        self.root.after(0, self.draw_land)

    def refresh(self, force: bool = False) -> None:
        if self.busy:
            return
        self.busy = True
        self.last = time.time()
        self.cv.itemconfigure(self.head, text="取数中…", fill=TXT)
        threading.Thread(target=self._work, args=(force,), daemon=True).start()

    def _work(self, force: bool) -> None:
        try:
            snap = geo.snapshot(force=force)
        except Exception as exc:  # noqa: BLE001
            snap = {"at": time.strftime("%H:%M"), "cards": {}, "error": f"{type(exc).__name__}"}
        self.q.put(snap)

    def poll(self) -> None:
        try:
            snap = self.q.get_nowait()
        except queue.Empty:
            if not self.busy and time.time() - self.last > 180:
                self.refresh()
            self.root.after(1000, self.poll)
            return
        self.busy = False
        self.snap = snap
        self.render()
        self.root.after(1000, self.poll)

    # ---------------- 画面
    def draw_base(self) -> None:
        cv = self.cv
        cv.create_rectangle(MX, MY, MX + MW, MY + MH, fill=SEA, outline="#122a3a")
        for lon in range(-180, 181, 30):
            x = MX + (lon + 180) / 360 * MW
            cv.create_line(x, MY, x, MY + MH, fill=GRID, tags="grid")
        for lat in range(-90, 91, 30):
            y = MY + (90 - lat) / 180 * MH
            cv.create_line(MX, y, MX + MW, y, fill=(EQ if lat == 0 else GRID), tags="grid")
        cv.create_text(MX + MW / 2, MY + MH + 12, text="等距圆柱投影 · 2:1", fill=DIM, font=F_LINE)

    def draw_land(self) -> None:
        cv = self.cv
        cv.delete("land")
        for poly in self.land:
            for ring in poly:
                if len(ring) < 3:
                    continue
                flat: list[float] = []
                for lon, lat in ring:
                    x, y = px(lon, lat)
                    flat.extend((x, y))
                cv.create_polygon(flat, fill=LAND, outline="", tags="land")
        cv.tag_lower("land", "grid")   # 陆地压在网格上方
        cv.tag_raise("pts")

    def draw_cards_placeholder(self) -> None:
        cv = self.cv
        cv.delete("cards")
        for i in range(6):
            x = MX + i * (CARD_W + GAP)
            cv.create_rectangle(x, CARD_Y, x + CARD_W, CARD_Y + CARD_H, outline="#122a3a", tags="cards")
            cv.create_text(x + 12, CARD_Y + 22, text="取数中…", anchor="w", fill=DIM, font=F_HEAD, tags="cards")

    def render(self) -> None:
        snap = self.snap or {}
        cards = snap.get("cards") or {}
        cv = self.cv
        cv.delete("pts")
        cv.delete("cards")
        self.draw_points(cards)
        self.draw_cards(cards)
        err = snap.get("error")
        head = f"更新 {snap.get('at') or '—'}"
        if err:
            head += f" · 整体失败 {err}"
        cv.itemconfigure(self.head, text=head, fill=TXT)

    def draw_points(self, cards: dict) -> None:
        cv = self.cv
        # 航班：密集小点
        for p in (cards.get("flights") or {}).get("points") or []:
            try:
                x, y = px(p["lon"], p["lat"])
                cv.create_rectangle(x, y, x + 2, y + 2, fill=C_FLIGHT, outline="", tags="pts")
            except Exception:
                continue
        # 地震：半径按震级
        for p in (cards.get("quakes") or {}).get("points") or []:
            try:
                x, y = px(p["lon"], p["lat"])
                mag = float(p.get("mag") or 0)
                r = 3 + mag * 1.8
                cv.create_oval(x - r, y - r, x + r, y + r, outline=C_QUAKE, width=1, tags="pts")
                if mag >= 5.0:            # 只在强震上标数字，避免与台风名字压在一起
                    cv.create_text(x + r + 4, y, text=f"M{mag}", anchor="w",
                                   fill=C_QUAKE, font=F_LINE, tags="pts")
            except Exception:
                continue
        # 台风：圈 + 名字（只标橙/红预警，绿的不标，免得铺满太平洋）
        for p in (cards.get("storms") or {}).get("points") or []:
            try:
                x, y = px(p["lon"], p["lat"])
                cv.create_oval(x - 9, y - 9, x + 9, y + 9, outline=C_STORM, width=1, tags="pts")
                if (p.get("alert") or "").upper() in ("ORANGE", "RED"):
                    cv.create_text(x + 12, y - 8, text=cut(p.get("name"), 8), anchor="w",
                                   fill=C_STORM, font=F_LINE, tags="pts")
            except Exception:
                continue
        # 卫星：十字
        for p in (cards.get("satellites") or {}).get("points") or []:
            try:
                x, y = px(p["lon"], p["lat"])
                cv.create_line(x - 4, y, x + 4, y, fill=C_SAT, tags="pts")
                cv.create_line(x, y - 4, x, y + 4, fill=C_SAT, tags="pts")
                nm = str(p.get("name") or "")
                if "ISS" in nm or "TIANHE" in nm or "ZARYA" in nm:
                    cv.create_text(x + 6, y + 8, text=cut(nm, 10), anchor="w", fill=C_SAT, font=F_LINE, tags="pts")
            except Exception:
                continue
        # 火箭：白点 + 最近一次的台名
        ls = (cards.get("launches") or {}).get("points") or []
        for i, p in enumerate(ls):
            try:
                x, y = px(p["lon"], p["lat"])
            except Exception:
                continue
            cv.create_oval(x - 3, y - 3, x + 3, y + 3, fill=C_ROCKET, outline="", tags="pts")
            if i == 0:
                cv.create_text(x + 7, y - 7, text=cut(p.get("pad"), 14), anchor="w",
                               fill=C_ROCKET, font=F_LINE, tags="pts")
        cv.tag_raise("pts")

    def draw_cards(self, cards: dict) -> None:
        cv = self.cv
        order = ["flights", "satellites", "quakes", "storms", "news", "launches"]
        titles = {"flights": "航班", "satellites": "头顶卫星", "quakes": "地震",
                  "storms": "台风", "news": "新闻热点", "launches": "下次火箭发射"}
        for i, key in enumerate(order):
            x = MX + i * (CARD_W + GAP)
            data = cards.get(key) or {}
            cv.create_rectangle(x, CARD_Y, x + CARD_W, CARD_Y + CARD_H, outline="#122a3a", tags="cards")
            cv.create_text(x + 12, CARD_Y + 16, text=titles[key], anchor="w", fill=DIM, font=F_HEAD, tags="cards")
            if data.get("error"):
                cv.create_text(x + 12, CARD_Y + 44, text="无数据", anchor="w", fill="#8a4b45", font=F_HEAD, tags="cards")
                cv.create_text(x + 12, CARD_Y + 66, text=cut(data["error"], 25), anchor="w",
                               fill=DIM, font=F_LINE, tags="cards")
                continue
            val, lines = _summary(key, data)
            cv.create_text(x + 12, CARD_Y + 42, text=val, anchor="w", fill=VAL, font=F_VAL, tags="cards")
            for j, line in enumerate(lines[:3]):
                cv.create_text(x + 12, CARD_Y + 66 + j * 15, text=line, anchor="w", fill=TXT, font=F_LINE, tags="cards")


def main() -> None:
    root = tk.Tk()
    root.title("地球此刻 · 贾建国")
    root.configure(bg=BG)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"{W}x{H}+{max(0, (sw - W) // 2)}+{max(0, (sh - H) // 3)}")
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
