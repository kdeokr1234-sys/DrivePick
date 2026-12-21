"""check_kakao_route.py — 우리 순수 최단 경로가 카카오맵 '거리우선'과 세부 경로가 같은지 (2026-12-07, 확인용)

카카오 쪽: data/kakao_routes/R1~R12.txt — 카카오맵 웹 화면에서 '거리우선'을 고를 때 화면이 받은 경로 선을
  8m 간격 단순화해 저장한 것. 형식 = 이름#총거리m#도로이름:m|...#경도·위도 차이(1e-5도, 36진수) 번갈아
우리 쪽: total_data 그래프의 순수 최단 (check_alley_max.py '최단'과 같은 끝점·같은 그래프)
비교: 두 선이 TOL m 안에 함께 있는 길이 비율 (양쪽 기준 둘 다) + 서로 다른 구간(300m 이상)의 도로 이름
"""
import os, glob, time
import numpy as np, pandas as pd, geopandas as gpd, networkx as nx
from shapely.geometry import Point, LineString
from shapely.ops import linemerge, unary_union
from pyproj import Transformer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TD = os.path.join(BASE, "total_data")
KD = os.path.join(BASE, "gg_east", "data", "kakao_routes")
OUT = os.path.join(BASE, "gg_east", "data", "check_kakao_route.csv")
TOL = 25            # m — 같은 길로 보는 거리 (양방향 분리 도로 한쪽 차로 차이 정도)
MIN_DIFF = 300      # m — 이보다 짧은 차이는 교차로 처리 차이로 보고 목록에서 뺌
ROUTES = {  # 카카오 파일 번호 → (구간, 방향, 출발 좌표, 도착 좌표) — 카카오에 넣은 좌표와 같음
    "R1": ("연신내역 ↔ 수동 비룡계곡", "가는 길", (37.6190, 126.9210), (37.7290, 127.3330)),
    "R2": ("연신내역 ↔ 수동 비룡계곡", "오는 길", (37.7290, 127.3330), (37.6190, 126.9210)),
    "R3": ("마곡나루역 ↔ 하남 검단산 입구", "가는 길", (37.5667, 126.8272), (37.5280, 127.2240)),
    "R4": ("마곡나루역 ↔ 하남 검단산 입구", "오는 길", (37.5280, 127.2240), (37.5667, 126.8272)),
    "R5": ("노원역 ↔ 양평 용문사", "가는 길", (37.6551, 127.0617), (37.5430, 127.5850)),
    "R6": ("노원역 ↔ 양평 용문사", "오는 길", (37.5430, 127.5850), (37.6551, 127.0617)),
    "R7": ("사당역 ↔ 가평 용추계곡", "가는 길", (37.4766, 126.9816), (37.8650, 127.4600)),
    "R8": ("사당역 ↔ 가평 용추계곡", "오는 길", (37.8650, 127.4600), (37.4766, 126.9816)),
    "R9": ("가평역 ↔ 여주 신륵사", "가는 길", (37.8142, 127.5110), (37.2990, 127.6480)),
    "R10": ("가평역 ↔ 여주 신륵사", "오는 길", (37.2990, 127.6480), (37.8142, 127.5110)),
    "R11": ("곤지암역 ↔ 진접 광릉숲", "가는 길", (37.3514, 127.3460), (37.7480, 127.1700)),
    "R12": ("곤지암역 ↔ 진접 광릉숲", "오는 길", (37.7480, 127.1700), (37.3514, 127.3460)),
}

T0 = time.time()
seg = gpd.read_file(os.path.join(TD, "total_segments.gpkg"),
                    columns=["id", "u", "v", "oneway", "highway", "junction", "length", "road_name"])
nod = gpd.read_file(os.path.join(TD, "total_nodes.gpkg")).to_crs(5186)
rst = pd.read_csv(os.path.join(TD, "total_restrictions.csv"))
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
    a = dict(length=r.length, way=int(r.id), seg=i)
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
print(f"그래프 ({time.time()-T0:.0f}초)")

def kakao(path):
    nm, dist, names, enc = open(path, encoding="utf-8").read().strip().split("#")
    v = [int(t, 36) for t in enc.split(",")]
    xs, ys = np.cumsum(v[0::2]) / 1e5, np.cumsum(v[1::2]) / 1e5
    X, Y = tf.transform(xs, ys)
    return int(dist), names, LineString(list(zip(X, Y)))

def names_near(geom):
    """차이 구간 위 OSM 도로 이름 (길이 많은 순)"""
    s = seg[seg.intersects(geom.buffer(TOL))]
    s = s.assign(L=s.geometry.intersection(geom.buffer(TOL)).length).groupby(s["road_name"].fillna("(이름 없음)"))["L"].sum()
    return ", ".join(f"{n}" for n in s.sort_values(ascending=False).index[:3])

geom = seg.geometry.values
rows, diffs = [], []
for key, (od, leg, (la1, lo1), (la2, lo2)) in ROUTES.items():
    kd, knames, K = kakao(os.path.join(KD, f"{key}.txt"))
    p = nx.shortest_path(G, nearest(la1, lo1), nearest(la2, lo2), weight="length")
    parts = []
    for x, y in zip(p, p[1:]):
        e = G[x][y]; g = geom[e["seg"]]
        if int(seg.iloc[e["seg"]]["u"]) != real(x):
            g = g.reverse()
        parts.append((g, seg.iloc[e["seg"]]["road_name"]))
    O = linemerge(unary_union([g for g, _ in parts])) if len(parts) > 1 else parts[0][0]
    o_len = sum(g.length for g, _ in parts)
    Kb, Ob = K.buffer(TOL), O.buffer(TOL)
    ours_on_k = sum(g.intersection(Kb).length for g, _ in parts) / o_len
    k_on_ours = K.intersection(Ob).length / K.length
    rows.append(dict(od=od, leg=leg, kakao_km=round(kd / 1000, 1), ours_km=round(o_len / 1000, 1),
                     ours_on_kakao=round(ours_on_k * 100, 1), kakao_on_ours=round(k_on_ours * 100, 1)))
    # 서로 다른 구간: 우리만 지나간 곳 / 카카오만 지나간 곳 (MIN_DIFF 이상)
    for who, line, other_buf in (("우리만", O, Kb), ("카카오만", K, Ob)):
        d = line.difference(other_buf)
        for piece in getattr(d, "geoms", [d]):
            if piece.length >= MIN_DIFF:
                c = piece.interpolate(0.5, normalized=True)
                lo, la = Transformer.from_crs(5186, 4326, always_xy=True).transform(c.x, c.y)
                diffs.append(dict(od=od, leg=leg, who=who, m=round(piece.length), roads=names_near(piece),
                                  lat=round(la, 5), lon=round(lo, 5)))
    print(f"  {od} {leg}: 카카오 {kd/1000:.1f}km / 우리 {o_len/1000:.1f}km · 같은 길 비율 — 우리 기준 {ours_on_k*100:.0f}% · 카카오 기준 {k_on_ours*100:.0f}%")

R = pd.DataFrame(rows); D = pd.DataFrame(diffs)
R.to_csv(OUT, index=False, encoding="utf-8-sig")
D.to_csv(OUT.replace(".csv", "_diff.csv"), index=False, encoding="utf-8-sig")
print(f"\n평균 같은 길 비율: 우리 기준 {R.ours_on_kakao.mean():.1f}% · 카카오 기준 {R.kakao_on_ours.mean():.1f}%")
print(f"\n=== 서로 다른 구간 ({MIN_DIFF}m 이상) ===")
print(D.to_string(index=False) if len(D) else "  없음")
print(f"\n({time.time()-T0:.0f}초) 저장: {OUT}")
