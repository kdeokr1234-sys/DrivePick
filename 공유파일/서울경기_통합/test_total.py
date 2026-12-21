import os, sys, time, random
import numpy as np, pandas as pd, geopandas as gpd, networkx as nx
from shapely.geometry import Point, LineString
from pyproj import Transformer

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "test_route_result.gpkg")

# ---------- 경로 설정 (알고리즘 쪽에서 바꿔 볼 값) ----------
MAX_DETOUR = 0.30     # 거리 한도: 순수 최단 대비 +30%
MAX_TIME = 0.50       # 시간 한도: 순수 최단 대비 +50%
K_MAX = 50.0          # 선호 가중치 k 상한 (이분탐색 6번)
# 좁은 길 페널티 — 비용 = 길이 × (1 + k(1 − 점수) + 좁은 길 페널티)
#   2단계(narrow_lv 2, 폭 4m 미만·비포장) NW + REL·k,  1단계(4~6m) NW1 + REL·k·NW1/NW
#   check_gg_east.py 기본값은 NW 5, NW1 0.2, REL 0.2 — 그 값이면 k가 커질 때 (≈49) 선호 점수에 밀려 4m 미만 골목을 탐
#   여기 값(10, 0.5, 1.0)은 2026-12-06 시험용으로 세게 한 것: 1km 밖 4m 미만 0m, 거리 변화 거의 없음. 정할 값
NW, NW1, REL = 10.0, 0.5, 1.0
NEAR = 1000           # 출발·도착 이 거리(m) 안 교차로는 좁은 길 페널티 없음 (펜션·카페 진입로)
PRESETS = {"최단": None, "직선길": "straight", "수변길": "water", "숲길": "green", "카페길": "cafe"}
#   직선·수변·녹지는 두 지역 공통 점수 (단, 지역마다 백분위 범위·녹지 정의가 다름)
#   카페는 동부에만 있어서 서울 구간은 0점 → 사실상 동부 구간에서만 끌림. 0점인 곳에선 거리만 보게 됨
TRIP = [("건대입구역", 37.5404, 127.0692), ("다산 스페이스원", 37.6156, 127.1529)]
if len(sys.argv) == 5:
    la1, lo1, la2, lo2 = map(float, sys.argv[1:5])
    TRIP = [("출발", la1, lo1), ("반환점", la2, lo2)]
# 카카오맵 '거리우선' km — 같은 좌표로 조회 (map.kakao.com/link/by/car/이름,위도,경도/..., 2026-12-05)
#   여주역 → 강남역은 카카오가 이천을 지나는데 이천시는 데이터 범위 밖이라 우리는 고속도로로 돌아감 (+5%)
T_OD = [("서울역 → 가평역", 37.5547, 126.9707, 37.8147, 127.5107, 64.9), ("강남역 → 양평역", 37.4979, 127.0276, 37.4927, 127.4918, 48.7),
        ("잠실역 → 경기광주역", 37.5133, 127.1001, 37.3996, 127.2524, 21.5), ("청량리역 → 덕소역", 37.5803, 127.0469, 37.5869, 127.2089, 15.8),
        ("하남시청 → 서울역", 37.5393, 127.2148, 37.5547, 126.9707, 26.1), ("여주역 → 강남역", 37.2822, 127.6280, 37.4979, 127.0276, 65.5)]

# ---------- 1. 그래프 만들기 ----------
print("=== 1. 그래프 만들기 ===")
T0 = time.time()
seg = gpd.read_file(os.path.join(HERE, "total_segments.gpkg"),
                    columns=["id", "u", "v", "oneway", "highway", "junction", "length", "speed_est", "region", "road_name",
                             "road_w", "narrow_lv", "straight_s", "water_s", "green_s", "cafe_s"])
nod = gpd.read_file(os.path.join(HERE, "total_nodes.gpkg")).to_crs(5186)
rst = pd.read_csv(os.path.join(HERE, "total_restrictions.csv"))
print(f"  읽기 {time.time()-T0:.0f}초 / 조각 {len(seg):,} / 교차로 {len(nod):,} / 회전 제한 {len(rst):,}")

G = nx.DiGraph()
def add_short(u, v, a):
    """같은 두 교차로 사이에 조각이 여럿이면 짧은 것을 남김"""
    if G.has_edge(u, v) and G[u][v]["length"] <= a["length"]:
        return
    G.add_edge(u, v, **a)

f0 = lambda x: 0.0 if pd.isna(x) else float(x)
for i, r in enumerate(seg[["id", "u", "v", "oneway", "highway", "junction", "length", "speed_est", "region", "road_name",
                           "narrow_lv", "straight_s", "water_s", "green_s", "cafe_s"]].itertuples(index=False)):
    s_ = str(r.oneway).strip().lower(); rev = s_ == "-1"; one = s_ in ("yes", "true", "1") or rev
    if s_ in ("nan", "none", "", "<na>") and (str(r.highway) in ("motorway", "motorway_link", "trunk_link")
                                              or str(r.junction) in ("roundabout", "circular")):
        one = True                                  # 빈칸이어도 고속도로·램프·회전교차로는 일방통행
    a = dict(length=r.length, way=int(r.id), sec=r.length / (r.speed_est / 3.6), reg=r.region, seg=i,
             name=r.road_name if isinstance(r.road_name, str) else "",
             straight=f0(r.straight_s), water=f0(r.water_s), green=f0(r.green_s), cafe=f0(r.cafe_s),
             nlv=0 if pd.isna(r.narrow_lv) else int(r.narrow_lv))
    if rev:
        add_short(int(r.v), int(r.u), a)
    else:
        add_short(int(r.u), int(r.v), a)
        if not one:
            add_short(int(r.v), int(r.u), a)

# 회전 제한: via 교차로만 들어오는 방향별 가상 노드 ("t", 교차로, 들어온 노드)로 쪼갬
T_NO = {(f, v, t) for k, f, v, t, _ in rst.itertuples(index=False) if k.startswith("no_")}
T_ONLY = {}
for k, f, v, t, _ in rst.itertuples(index=False):
    if k.startswith("only_"):
        T_ONLY.setdefault((f, v), set()).add(t)
def turn_ok(wi, y, wo):
    return not ((wi, y, wo) in T_NO or ((wi, y) in T_ONLY and wo not in T_ONLY[(wi, y)]))
VIA = ({v for _, v, _ in T_NO} | {v for _, v in T_ONLY}) & set(G.nodes)
for y in VIA:
    ins, outs = list(G.in_edges(y, data=True)), list(G.out_edges(y, data=True))
    for x, _, di in ins:
        vy = ("t", y, x); G.add_edge(x, vy, **di)
        for _, z, do in outs:
            if turn_ok(di["way"], y, do["way"]):
                G.add_edge(vy, z, **do)
        G.remove_edge(x, y)
print(f"  노드 {G.number_of_nodes():,} / 엣지 {G.number_of_edges():,} / 회전 제한 교차로 {len(VIA):,} ({time.time()-T0:.0f}초)")

real = lambda n: n[1] if isinstance(n, tuple) else n
def violations(p):
    return sum(1 for x, y, z in zip(p, p[1:], p[2:]) if not turn_ok(G[x][y]["way"], real(y), G[y][z]["way"]))
def km_min(p):
    E = [G[x][y] for x, y in zip(p, p[1:])]
    return sum(e["length"] for e in E) / 1000, sum(e["sec"] for e in E) / 60

# ---------- 2. 연결 확인 ----------
print("\n=== 2. 연결 확인 ===")
T1 = time.time()
big = max(nx.strongly_connected_components(G), key=len)
reg = pd.concat([seg[["u", "region"]].rename(columns={"u": "n"}),
                 seg[["v", "region"]].rename(columns={"v": "n"})]).drop_duplicates("n").set_index("n")["region"]
outside = [n for n in G.nodes if not isinstance(n, tuple) and n not in big]
print(f"  강한 연결 {len(big)/G.number_of_nodes()*100:.1f}% — 큰 덩어리 밖 교차로 {len(outside):,}개 "
      f"{pd.Series(reg.reindex(outside).values).value_counts().to_dict()} (대부분 범위 경계에서 잘린 도로)")
S_ = [n for n in big if not isinstance(n, tuple) and reg.get(n) == "seoul"]
E_ = [n for n in big if not isinstance(n, tuple) and reg.get(n) == "gg_east"]
random.seed(1); n_ok = 0; N_PAIR = 100
for _ in range(N_PAIR):
    a, b = (random.choice(S_), random.choice(E_)) if random.random() < 0.5 else (random.choice(E_), random.choice(S_))
    try:
        nx.shortest_path(G, a, b, weight="length"); n_ok += 1
    except nx.NetworkXNoPath:
        pass
print(f"  무작위 서울 ↔ 동부 {N_PAIR}쌍 중 경로 있음 {n_ok}개 ({time.time()-T1:.0f}초)")
fails = [] if n_ok == N_PAIR else [f"무작위 쌍 {N_PAIR - n_ok}개 경로 없음"]

# 출발·도착은 큰 덩어리 안 가장 가까운 교차로에 붙임
tf = Transformer.from_crs(4326, 5186, always_xy=True)
cand = nod[nod["id"].isin({n for n in big if not isinstance(n, tuple)})].reset_index(drop=True)
def nearest(la, lo):
    x, y = tf.transform(lo, la)
    return int(cand.loc[cand.distance(Point(x, y)).idxmin(), "id"])

# ---------- 3. 서울 ↔ 동부 구간 거리 (카카오 거리우선과 비교) ----------
print("\n=== 3. 서울 ↔ 동부 6개 구간 (순수 최단) ===")
T1 = time.time()
for nm, la1, lo1, la2, lo2, kakao in T_OD:
    try:
        p = nx.shortest_path(G, nearest(la1, lo1), nearest(la2, lo2), weight="length")
    except nx.NetworkXNoPath:
        print(f"  ✗ {nm}: 경로 없음"); fails.append(nm); continue
    E = [G[x][y] for x, y in zip(p, p[1:])]
    sw = sum(1 for e1, e2 in zip(E, E[1:]) if e1["reg"] != e2["reg"])
    v = violations(p); km, mn = km_min(p)
    roads, last = [], None
    for e in E:
        if e["name"] and e["name"] != last:
            roads.append(e["name"]); last = e["name"]
    print(f"  {'✗' if v else '✓'} {nm:12s} {km:5.1f}km (카카오 {kakao:.1f}km, {(km/kakao-1)*100:+.0f}%) · {mn:3.0f}분 · "
          f"지역 바뀜 {sw}번 · 회전 위반 {v}건 · {' → '.join(roads[:6])}{' …' if len(roads) > 6 else ''}")
    if v:
        fails.append(nm)
print(f"  ({time.time()-T1:.0f}초) 우리가 1~2% 짧은 건 순수 최단이라 작은 길 지름길을 써서. 시간은 속도 추정값이라 참고만")

# ---------- 4. 왕복 경로 (프리셋별) ----------
print(f"\n=== 4. 왕복 경로: {TRIP[0][0]} → {TRIP[1][0]} → {TRIP[0][0]} ===")
T1 = time.time()
nxy = nod.set_index("id").geometry

def near_set(s, t):
    """출발·도착 NEAR m 안 교차로"""
    out = set()
    for n in (s, t):
        out |= set(nod.loc[nod.distance(nxy[n]) <= NEAR, "id"].astype(int))
    return out

def cost(key, k, near):
    def w(u, v, d):
        pen = k * (1 - d[key]) if key else 0.0
        if d["nlv"] and real(u) not in near:
            nw = NW if d["nlv"] == 2 else NW1
            pen += nw + REL * k * nw / NW
        return d["length"] * (1 + pen)
    return w

def route(s, t, key):
    """최단 = 페널티 없는 순수 최단. 그 외 = 거리·시간 한도 안에서 k를 가장 크게 (이분탐색)"""
    p_raw = nx.shortest_path(G, s, t, weight="length")
    if key is None:
        return p_raw, 0.0
    near = near_set(s, t)
    best, bk = nx.shortest_path(G, s, t, weight=cost(None, 0.0, near)), 0.0    # 한도 못 지키면 좁은 길만 피한 경로
    b_km, b_min = km_min(p_raw)
    lo, hi = 0.0, K_MAX
    for _ in range(6):
        k = (lo + hi) / 2
        p = nx.shortest_path(G, s, t, weight=cost(key, k, near))
        km, mn = km_min(p)
        if km / b_km - 1 <= MAX_DETOUR and mn / b_min - 1 <= MAX_TIME:
            best, bk, lo = p, k, k
        else:
            hi = k
    return best, bk

geom = seg.geometry.values
a0, b0 = nearest(TRIP[0][1], TRIP[0][2]), nearest(TRIP[1][1], TRIP[1][2])
rows, base = [], {}
for pre, key in PRESETS.items():
    for leg, s, t in (("가는 길", a0, b0), ("오는 길", b0, a0)):
        p, k = route(s, t, key)
        cum, mine = 0.0, []
        for st, (x, y) in enumerate(zip(p, p[1:])):
            e = G[x][y]; r = seg.iloc[e["seg"]]
            g = geom[e["seg"]]
            if int(r["u"]) != real(x):                    # 양방향 도로를 거꾸로 지날 때
                g = g.reverse()
            cum += e["length"]
            mine.append(dict(preset=pre, leg=leg, step=st, road_name=e["name"], highway=r["highway"], region=e["reg"],
                             narrow_lv=e["nlv"], road_w=r["road_w"], speed=r["speed_est"], straight_s=e["straight"],
                             water_s=e["water"], green_s=e["green"], cafe_s=e["cafe"],
                             length_m=round(e["length"], 1), cum_km=round(cum / 1000, 2), geometry=g))
        rows += mine
        L = np.array([m["length_m"] for m in mine]); tot = L.sum()
        km, mn = km_min(p)
        avg = {c: (np.array([m[c + "_s"] for m in mine]) * L).sum() / tot for c in ("straight", "water", "green", "cafe")}
        es = set((real(x), real(y)) for x, y in zip(p, p[1:]))
        if pre == "최단":
            base[leg] = (km, mn, es)
        bkm, bmin, bset = base[leg]
        roads, last = [], None
        for m in mine:
            if m["road_name"] and m["road_name"] != last:
                roads.append([m["road_name"], 0.0]); last = m["road_name"]
            if m["road_name"] and roads:
                roads[-1][1] += m["length_m"]
        v = violations(p)
        if v:
            fails.append(f"{pre} {leg} 회전 위반")
        print(f"  [{pre}] {leg}: {km:.1f}km ({(km/bkm-1)*100:+.0f}%) · 약 {mn:.0f}분 ({(mn/bmin-1)*100:+.0f}%) · k={k:.1f} · "
              f"직선 {avg['straight']:.2f} · 수변 {avg['water']:.2f} · 녹지 {avg['green']:.2f} · 카페 {avg['cafe']:.2f} · "
              f"최단과 {len(es & bset)/max(len(es), 1)*100:.0f}% 겹침 · 회전 위반 {v}건 · "
              f"좁은 길 2단계 {sum(m['length_m'] for m in mine if m['narrow_lv'] == 2):.0f}m · "
              f"1단계 {sum(m['length_m'] for m in mine if m['narrow_lv'] == 1):.0f}m")
        print("      " + " → ".join(f"{n}({l/1000:.1f})" for n, l in roads if l >= 500))

# ---------- 저장 ----------
R = gpd.GeoDataFrame(rows, geometry="geometry", crs=5186)
P = gpd.GeoDataFrame({"name": [TRIP[0][0], TRIP[1][0]], "role": ["출발·도착", "반환점"]},
                     geometry=gpd.points_from_xy([TRIP[0][2], TRIP[1][2]], [TRIP[0][1], TRIP[1][1]]), crs=4326).to_crs(5186)
sw, runs = [], []
for (pre, leg), g_ in R.groupby(["preset", "leg"], sort=False):
    g_ = g_.sort_values("step")
    prev, cur, coords, km0 = None, None, [], 0.0
    for r in g_.itertuples():
        if prev is not None and r.region != prev.region:                      # 서울 ↔ 동부 데이터가 바뀌는 곳
            sw.append(dict(preset=pre, leg=leg, change=f"{prev.region} → {r.region}", road=r.road_name or prev.road_name,
                           geometry=Point(r.geometry.coords[0])))
        if r.region != cur and coords:
            runs.append(dict(preset=pre, leg=leg, region=cur, km=round(km0 / 1000, 2), geometry=LineString(coords)))
            coords, km0 = [], 0.0
        cur = r.region
        c = list(r.geometry.coords)
        coords += c if not coords else c[1:]
        km0 += r.length_m; prev = r
    runs.append(dict(preset=pre, leg=leg, region=cur, km=round(km0 / 1000, 2), geometry=LineString(coords)))
if os.path.exists(OUT):
    os.remove(OUT)
gpd.GeoDataFrame(runs, geometry="geometry", crs=5186).to_file(OUT, layer="route_line", driver="GPKG")
R.to_file(OUT, layer="route", driver="GPKG")
P.to_file(OUT, layer="points", driver="GPKG")
gpd.GeoDataFrame(sw, geometry="geometry", crs=5186).to_file(OUT, layer="region_switch", driver="GPKG")
print(f"  저장: {OUT} (조각 {len(R):,}개, 지역 바뀌는 곳 {len(sw)}개) ({time.time()-T1:.0f}초)")

print(f"\n{'✗ ' + ', '.join(fails) if fails else '✓ 모두 통과'}  (전체 {time.time()-T0:.0f}초)")
