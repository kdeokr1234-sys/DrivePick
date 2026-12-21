"""DrivePick POI: Python port of the team's parking.js, poi.js and live.cjs."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import threading
import time
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

KST = timezone(timedelta(hours=9))
DATA = Path(__file__).resolve().parent / "poi_data"
PREFS = {"water", "forest", "straight", "curve", "leisure", "quiet", "culture"}
CATEGORIES = {"cafe", "culture", "nature", "view", "parking"}
WATER = re.compile(r"강변|수변|호수|폭포|한강|두물머리|물의정원|팔당|강공원|나루|강길")
FOREST = re.compile(r"숲|산림|수목|휴양림|생태|자연|산성|둘레길")
SEOUL_URL = "https://parking.seoul.go.kr/search/parking/list.do"


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def rounded(x):
    # Math.round for nonnegative distance/length values.
    return math.floor(x + 0.5)


def read_json(filename):
    return json.loads((DATA / filename).read_text(encoding="utf-8"))


def valid_pair(p):
    return (isinstance(p, list) and len(p) == 2 and all(number(x) for x in p)
            and 124 <= p[0] <= 132 and 33 <= p[1] <= 39)


def validate(opts):
    if not isinstance(opts, dict):
        raise ValueError("요청은 JSON 객체여야 합니다.")
    route = opts.get("route")
    if not isinstance(route, list) or not 2 <= len(route) <= 10000 or not all(valid_pair(p) for p in route):
        raise ValueError("경로는 경도, 위도 순서의 한국 좌표 2~10000개가 필요합니다.")
    prefs = opts.get("preferences", [])
    if (not isinstance(prefs, list) or len(prefs) > 3
            or any(type(p) is not str or p not in PREFS for p in prefs)
            or len(set(prefs)) != len(prefs)):
        raise ValueError("취향은 서로 다른 지원 옵션 최대 3개여야 합니다.")
    radius = opts.get("radius_m", 500)
    limit = opts.get("limit", 5)
    categories = opts.get("categories", ["cafe", "culture", "nature", "view"])
    if (type(limit) is not int or not 1 <= limit <= 10 or not number(radius) or not 50 <= radius <= 2000
            or not isinstance(categories, list)
            or any(type(c) is not str or c not in CATEGORIES for c in categories)):
        raise ValueError("반경 50~2000m, 결과 1~10개 및 올바른 분류가 필요합니다.")
    return route, prefs, radius, limit, set(categories)


class RouteGeometry:
    def __init__(self, route, radius):
        self.ox, self.oy = route[0]
        self.k = 111320 * math.cos(math.radians(self.oy))
        self.radius = radius
        self.total = 0.0
        self.grid = {}
        line = [self.project(p) for p in route]
        for (x, y), (u, v) in zip(line, line[1:]):
            dx, dy = u - x, v - y
            length = math.hypot(dx, dy)
            if not length:
                continue
            if length > 5000 or self.total + length > 600000:
                raise ValueError("실제 도로의 상세 좌표를 사용해 주세요. 구간 최대 5km, 전체 최대 600km입니다.")
            segment = (x, y, dx, dy, length, self.total)
            self.total += length
            for a in range(self.cell(min(x, u) - radius), self.cell(max(x, u) + radius) + 1):
                for b in range(self.cell(min(y, v) - radius), self.cell(max(y, v) + radius) + 1):
                    self.grid.setdefault((a, b), []).append(segment)
        if not self.total:
            raise ValueError("길이가 0인 경로입니다.")

    @staticmethod
    def cell(value):
        return math.floor(value / 1000)

    def project(self, p):
        return (p[0] - self.ox) * self.k, (p[1] - self.oy) * 111000

    def nearest(self, p):
        x, y = self.project((p["lon"], p["lat"]))
        nearby = self.grid.get((self.cell(x), self.cell(y)))
        if not nearby:
            return None
        best, at = math.inf, 0.0
        for sx, sy, dx, dy, length, start in nearby:
            a, b = x - sx, y - sy
            t = max(0.0, min(1.0, (a * dx + b * dy) / (length * length)))
            dist_sq = (a - t * dx)**2 + (b - t * dy)**2
            if dist_sq < best:
                best, at = dist_sq, start + t * length
        dist = math.sqrt(best)
        return (dist, at) if dist <= self.radius else None


def affinity_score(p, prefs, dist, radius):
    name, c = p["name"], p["category"]
    water, forest = bool(WATER.search(name)), bool(FOREST.search(name))
    value = {
        "water": 1 if water else .45 if c == "view" else 0,
        "forest": 1 if forest else .58 if c == "nature" else 0,
        "leisure": 1 if c == "culture" else .82 if c == "cafe" else .1,
        "quiet": .85 if c == "nature" else .6 if c == "view" else 0,
        "straight": .85 if c == "view" else .4 if c == "cafe" else 0,
        "curve": 1 if c == "view" else .75 if forest else .35 if c == "cafe" else 0,
        # v2 compatibility: 나들이 is a distinct preference, not an alias of leisure.
        "culture": 1 if c == "culture" else 0,
    }
    affinity = sum(value[f] for f in prefs) / len(prefs) if prefs else 0
    return (affinity * .48 + .26 * (1 - dist / radius)
            + .12 * (1 - min(1, p["road_m"] / 300))
            + (0 if c == "cafe" else .12) + (.08 if water or forest else 0))


def search(places, geo, prefs, limit, categories):
    pool = []
    for p in places:
        if p["category"] not in categories:
            continue
        near = geo.nearest(p)
        if near is not None:
            dist, at = near
            pool.append((p, dist, at, affinity_score(p, prefs, dist, geo.radius)))
    chosen, names, counts = [], set(), {}
    spacing = min(1800, geo.total / (limit * 1.8))
    for gap in (spacing, min(spacing, 250)):
        while len(chosen) < limit:
            win, best = None, -math.inf
            for item in pool:
                p, dist, at, score = item
                if p["name"] in names or any(
                    abs(q[2] - at) < gap or
                    math.hypot((q[0]["lon"] - p["lon"]) * geo.k,
                               (q[0]["lat"] - p["lat"]) * 111000) < 150
                    for q in chosen
                ):
                    continue
                bonus = min(1, min(abs(q[2] - at) for q in chosen) * limit / geo.total) if chosen else 0
                adj = score + bonus * .15 - counts.get(p["category"], 0) * .13
                if adj > best:
                    best, win = adj, item
            if win is None:
                break
            chosen.append(win)
            p = win[0]
            names.add(p["name"])
            counts[p["category"]] = counts.get(p["category"], 0) + 1
    result = []
    for p, dist, at, _ in sorted(chosen, key=lambda q: q[2]):
        name = quote(p["name"], safe="~!*'()-._")
        result.append(dict(p, distance_from_route_m=rounded(dist), along_route_m=rounded(at),
                           parking=None, vehicle_access=None,
                           map_url=f"https://map.kakao.com/link/map/{name},{p['lat']},{p['lon']}"))
    return result, len(pool)


class POIService:
    def __init__(self):
        self.places = read_json("places_plus.json")
        self.lots = read_json("parking.json")
        self.forecast = read_json("forecast.json")
        self.points = []
        for lot in self.lots:
            if "거주자우선" in lot["name"]:
                continue
            fields = {k: v for k, v in lot.items() if k != "points"}
            for lon, lat in lot["points"]:
                self.points.append(dict(fields, lon=lon, lat=lat, category="parking",
                                        kind="공영주차장", road_m=0, poi_id=lot["id"]))
        self.eligible = {p["id"]: p for p in self.lots if p["area"] == "서울" and p["id"] in self.forecast}
        self.cache = {}
        self.locks = {id: threading.Lock() for id in self.eligible}

    def recommend(self, opts, now=None):
        route, prefs, radius, limit, cats = validate(opts)
        geo = RouteGeometry(route, radius)
        places, count = search(self.places, geo, prefs, limit, cats)
        parking, _ = search(self.points, geo, [], 5, {"parking"})
        dt = datetime.now(KST) if now is None else now.astimezone(KST)
        slot = dt.weekday() * 24 + dt.hour

        def decorate(p):
            slots = self.forecast.get(p["id"]) if p["area"] == "서울" else None
            values = slots[slot] if slots and slot < len(slots) else None
            if values:
                return dict(p, forecast={"hour_kst": dt.hour, "low": values[0],
                                         "estimated_free": values[1], "high": values[2],
                                         "samples": values[3], "live": False})
            return p

        for p in places:
            candidates = []
            for q in self.points:
                if q["area"] == "서울" and p["area"] != "서울권":
                    continue
                dist = rounded(math.hypot((q["lon"] - p["lon"]) * 88000, (q["lat"] - p["lat"]) * 111000))
                if dist <= 500:
                    candidates.append(dict(q, straight_m=dist))
            seen, nearby = set(), []
            for q in sorted(candidates, key=lambda q: q["straight_m"]):
                if q["id"] not in seen:
                    seen.add(q["id"])
                    nearby.append(decorate(q))
                    if len(nearby) == 2:
                        break
            p["nearby_parking"] = nearby
        return {"route_m": rounded(geo.total), "candidate_count": count, "places": places,
                "parking_on_route": [decorate(p) for p in parking]}

    @staticmethod
    def _read_seoul(lot):
        body = urlencode({"Keyword": lot["name"], "Gu": "", "Dong": "", "index": "1"}).encode()
        req = Request(SEOUL_URL, data=body, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": "DrivePick/1.0",
        })
        with urlopen(req, timeout=7) as res:
            raw = res.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("서울시 응답 크기 초과")
        payload = json.loads(raw)
        row = next((p for p in payload["res_value"]["parking_list"]
                    if str(p["parking_code"]) == lot["id"][3:]), None)
        if not row:
            raise ValueError("대상 주차장 없음")
        cap, used, stamp = str(row["capacity"]), str(row["cur_parking"]), str(row["cur_parking_time"])
        if not (re.fullmatch(r"[0-9]+", cap) and re.fullmatch(r"[0-9]+", used) and int(cap) > 0
                and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", stamp)):
            raise ValueError("서울시 자료 미제공")
        dt = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
        if dt > datetime.now(KST):
            raise ValueError("갱신 시각 확인 필요")
        return {"id": lot["id"], "updated_at": dt.isoformat(), "available": max(0, int(cap) - int(used))}

    def live(self, id):
        if id not in self.eligible:
            return None
        # Per-ID lock, same-ID concurrent calls share one request, 60s cache.
        with self.locks[id]:
            cached = self.cache.get(id)
            if cached is None or cached[0] <= time.monotonic():
                try:
                    value = self._read_seoul(self.eligible[id])
                except Exception:
                    value = {"id": id, "updated_at": None, "available": None}
                cached = (time.monotonic() + 60, value)
                self.cache[id] = cached
            value = cached[1]
        if not value["updated_at"]:
            return dict(value, status="unavailable")
        age = (datetime.now(KST) - datetime.fromisoformat(value["updated_at"])).total_seconds()
        if age > 900:
            return dict(value, available=None, status="stale")
        if age < 0:
            return dict(value, available=None, status="unavailable")
        return dict(value, status="current")


# Cache one instance per FastAPI process; POI data loading is lazy and isolated.
_service_lock = threading.Lock()

@lru_cache(maxsize=1)
def _get_service():
    return POIService()


def get_service():
    with _service_lock:
        return _get_service()
