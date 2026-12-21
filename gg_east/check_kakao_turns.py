"""check_kakao_turns.py — 회전 패널티를 넣으면 카카오와 더 같아질지 미리 보기 (2026-12-07, 확인용)

추천 등급 배수(1.0/1.0/1.05/1.1/1.6/1.6, check_kakao_weights.py "큰길같음 s=0.1 b=0.6")로 찾은 우리 경로와
카카오 거리우선 경로(42개)의 '꺾는 횟수'를 같은 방법으로 셈.
  - 우리가 카카오보다 훨씬 많이 꺾는데 같은 길 비율이 낮은 경로 → 회전 패널티로 좋아질 가능성 큼
  - 꺾는 횟수가 비슷한데 다른 길 → 회전 패널티로는 안 바뀜 (나란한 큰길끼리 차이 등)
회전 세기: 선을 10m 간격으로 다시 찍고, 앞 30m·뒤 30m 방향 차이가 60° 넘는 곳(60m 안 겹침은 하나로)을 한 번으로 셈.
  60~150° = 좌·우회전, 150° 넘음 = 유턴. 고속도로 램프·산길 급커브도 같이 세지지만 두 선에 똑같이 적용.
본 코드·데이터는 안 바꿈. 결과 data/check_kakao_turns.csv
"""
import os, time
import numpy as np, pandas as pd, geopandas as gpd, networkx as nx
from shapely.geometry import Point, LineString
from shapely.ops import unary_union
from pyproj import Transformer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TD = os.path.join(BASE, "total_data")
KD = os.path.join(BASE, "gg_east", "data", "kakao_routes")
OUT = os.path.join(BASE, "gg_east", "data", "check_kakao_turns.csv")
TOL = 25
MULT = [1.0, 1.0, 1.05, 1.1, 1.6, 1.6]          # 추천 등급 배수
LEVEL = {"motorway": 0, "trunk": 0, "primary": 1, "secondary": 2, "tertiary": 3,
         "unclassified": 4, "residential": 4}
STEP, ARM, ANG, GAP = 10.0, 3, 60, 6          # 10m 간격, 앞뒤 30m, 60°, 60m 안 겹침 합침

ROUTES = {
    "R1": ("연신내역 → 수동 비룡계곡", (37.6190, 126.9210), (37.7290, 127.3330)),
    "R2": ("수동 비룡계곡 → 연신내역", (37.7290, 127.3330), (37.6190, 126.9210)),
    "R3": ("마곡나루역 → 하남 검단산 입구", (37.5667, 126.8272), (37.5280, 127.2240)),
    "R4": ("하남 검단산 입구 → 마곡나루역", (37.5280, 127.2240), (37.5667, 126.8272)),
    "R5": ("노원역 → 양평 용문사", (37.6551, 127.0617), (37.5430, 127.5850)),
    "R6": ("양평 용문사 → 노원역", (37.5430, 127.5850), (37.6551, 127.0617)),
    "R7": ("사당역 → 가평 용추계곡", (37.4766, 126.9816), (37.8650, 127.4600)),
    "R8": ("가평 용추계곡 → 사당역", (37.8650, 127.4600), (37.4766, 126.9816)),
    "R9": ("가평역 → 여주 신륵사", (37.8142, 127.5110), (37.2990, 127.6480)),
    "R10": ("여주 신륵사 → 가평역", (37.2990, 127.6480), (37.8142, 127.5110)),
    "R11": ("곤지암역 → 진접 광릉숲", (37.3514, 127.3460), (37.7480, 127.1700)),
    "R12": ("진접 광릉숲 → 곤지암역", (37.7480, 127.1700), (37.3514, 127.3460)),
}
GROUP = {k: "기존 12개" for k in ROUTES}
for r in pd.read_csv(os.path.join(KD, "routes_more.csv")).itertuples(index=False):
    ROUTES[r.key] = (f"{r._2} → {r.to}", (r.lat1, r.lon1), (r.lat2, r.lon2)); GROUP[r.key] = r.group

T0 = time.time()
seg = gpd.read_file(os.path.join(TD, "total_segments.gpkg"),
                    columns=["id", "u", "v", "oneway", "highway", "junction", "length", "is_expwy"])
nod = gpd.read_file(os.path.join(TD, "total_nodes.gpkg")).to_crs(5186)
rst = pd.read_csv(os.path.join(TD, "total_restrictions.csv"))
LV = seg["highway"].astype(str).str.replace("_link", "", regex=False).map(LEVEL).fillna(5).astype(int).to_numpy().copy()
LV[seg["is_expwy"].fillna(False).astype(bool).values] = 0
SEG_LEN = seg["length"].values
SEG_U = seg["u"].astype(int).values
COST = SEG_LEN * np.array(MULT)[LV]
G = nx.DiGraph()
def add_short(u, v, a):
    if G.has_edge(u, v) and G[u][v]["length"] <= a["length"]:
        return
    G.add_edge(u, v, **a)
for i, r in enumerate(seg[["id", "u", "v", "oneway", "highway", "junction", "length"]].itertuples(index=False)):
    s_ = str(r.oneway).strip().lower(); rev = s_ == "-1"; one = s_ in ("yes", "true", "1") or rev
    if s_ in ("nan", "none", "", "<na>") and (str(r.highway) in ("motorway", "motorway_link", "trunk_link")
                                              or str(r.junction) in ("roundabout", "circular")):
        one = True
    a = dict(length=r.length, c=COST[i], way=int(r.id), seg=i)
    if rev:
        add_short(int(r.v), int(r.u), a)
    else:
        add_short(int(r.u), int(r.v), a)
        if not one:
            add_short(int(r.v), int(r.u), a)
T_NO = {(f, v, t) for k, f, v, t, _ in rst.itertuples(index=False) if k.startswith("no_")}
T_ONLY = {}
for k, f, v, t, _ in rst.itertuples(index=False):
    if k.startswith("only_"):
        T_ONLY.setdefault((f, v), set()).add(t)
def turn_ok(wi, y, wo):
    return not ((wi, y, wo) in T_NO or ((wi, y) in T_ONLY and wo not in T_ONLY[(wi, y)]))
for y in ({v for _, v, _ in T_NO} | {v for _, v in T_ONLY}) & set(G.nodes):
    ins, outs = list(G.in_edges(y, data=True)), list(G.out_edges(y, data=True))
    for x, _, di in ins:
        vy = ("t", y, x); G.add_edge(x, vy, **di)
        for _, z, do in outs:
            if turn_ok(di["way"], y, do["way"]):
                G.add_edge(vy, z, **do)
        G.remove_edge(x, y)
real = lambda n: n[1] if isinstance(n, tuple) else n
big = max(nx.strongly_connected_components(G), key=len)
cand = nod[nod["id"].isin({n for n in big if not isinstance(n, tuple)})].reset_index(drop=True)
tf = Transformer.from_crs(4326, 5186, always_xy=True)
def nearest(la, lo):
    x, y = tf.transform(lo, la)
    return int(cand.loc[cand.distance(Point(x, y)).idxmin(), "id"])
geom = seg.geometry.values
print(f"그래프 ({time.time()-T0:.0f}초)", flush=True)

def kakao(key):
    nm, dist, names, enc = open(os.path.join(KD, f"{key}.txt"), encoding="utf-8").read().strip().split("#")
    v = [int(t, 36) for t in enc.split(",")]
    X, Y = tf.transform(np.cumsum(v[0::2]) / 1e5, np.cumsum(v[1::2]) / 1e5)
    return LineString(list(zip(X, Y)))

def ours(p):
    """경로 노드 순서대로 조각 선을 이어 붙임 (방향 맞춤)"""
    xy = []
    for x, y in zip(p, p[1:]):
        i = G[x][y]["seg"]; c = list(geom[i].coords)
        if SEG_U[i] != real(x):
            c = c[::-1]
        xy.extend(c if not xy else c[1:])
    return LineString(xy), [G[x][y]["seg"] for x, y in zip(p, p[1:])]

def turns(line):
    """꺾는 곳 (좌·우회전 수, 유턴 수)"""
    d = np.arange(0, line.length, STEP)
    P = np.array([line.interpolate(t).coords[0] for t in d])
    if len(P) < 2 * ARM + 2:
        return 0, 0
    a = P[ARM:-ARM] - P[:-2 * ARM]                       # 들어오는 방향 (30m)
    b = P[2 * ARM:] - P[ARM:-ARM]                        # 나가는 방향 (30m)
    h = np.degrees(np.arctan2(b[:, 1], b[:, 0]) - np.arctan2(a[:, 1], a[:, 0]))
    h = np.abs((h + 180) % 360 - 180)
    turn, uturn, i = 0, 0, 0
    while i < len(h):
        if h[i] > ANG:
            j = i
            while j < len(h) and (h[j] > ANG or (j + 1 < len(h) and h[j + 1] > ANG and j - i < GAP)):
                j += 1
            m = h[i:j + 1].max()
            if m > 150:
                uturn += 1
            else:
                turn += 1
            i = j + GAP
        else:
            i += 1
    return turn, uturn

rows = []
for key, (od, (la1, lo1), (la2, lo2)) in ROUTES.items():
    K = kakao(key)
    p = nx.shortest_path(G, nearest(la1, lo1), nearest(la2, lo2), weight="c")
    O, segs = ours(p)
    parts = [geom[i] for i in segs]
    a = sum(g.intersection(K.buffer(TOL)).length for g in parts) / SEG_LEN[segs].sum()
    b = K.intersection(unary_union(parts).buffer(TOL)).length / K.length
    to, uo = turns(O); tk, uk = turns(K)
    rows.append(dict(route=key, group=GROUP[key], od=od, same=round((a + b) * 50, 1),
                     ours_km=round(O.length / 1000, 1), kakao_km=round(K.length / 1000, 1),
                     ours_turns=to, kakao_turns=tk, ours_uturn=uo, kakao_uturn=uk,
                     extra_turns=to + uo - tk - uk))
    print(f"  {key:<4} {od:<22} 같은 길 {rows[-1]['same']:5.1f}%  꺾기 우리 {to}+유턴{uo} / 카카오 {tk}+유턴{uk}", flush=True)

R = pd.DataFrame(rows)
R.to_csv(OUT, index=False, encoding="utf-8-sig")
R["band"] = pd.cut(R.same, [0, 80, 95, 101], labels=["80% 미만", "80~95%", "95% 이상"], right=False)
print("\n=== 같은 길 비율 구간별: 꺾는 횟수 (경로당 평균) ===")
print(R.groupby("band", observed=True).agg(경로=("route", "size"), 같은길=("same", "mean"), 우리=("ours_turns", "mean"),
                                           카카오=("kakao_turns", "mean"), 우리유턴=("ours_uturn", "sum"),
                                           카카오유턴=("kakao_uturn", "sum"), 차이=("extra_turns", "mean")).round(1).to_string())
low = R[R.same < 80].sort_values("same")
print("\n=== 80% 미만 경로 ===")
print(low[["route", "group", "od", "same", "ours_km", "kakao_km", "ours_turns", "kakao_turns", "ours_uturn", "kakao_uturn"]].to_string(index=False))
more = (low.extra_turns >= 2).sum()
print(f"\n80% 미만 {len(low)}개 중 우리가 2번 이상 더 꺾는 경로: {more}개 · 비슷하거나 덜 꺾는 경로: {len(low) - more}개")
print(f"전체 42개: 우리 꺾기 {R.ours_turns.sum()}+유턴 {R.ours_uturn.sum()} / 카카오 {R.kakao_turns.sum()}+유턴 {R.kakao_uturn.sum()}")
print(f"\n({time.time()-T0:.0f}초) 저장: {OUT}")
