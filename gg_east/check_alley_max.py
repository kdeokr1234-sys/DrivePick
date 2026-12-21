"""check_alley_max.py — 골목(좁은 길) 최대 회피 시험 (2026-12-07, 확인용 — 본 코드·데이터는 안 바꿈)

목적: 비포장 오류를 고친 total_data로, 30km 넘는 6개 구간을 왕복으로 돌려
  (1) 골목을 최대한 피하게 했을 때 출발·도착 1km 밖에서 좁은 길이 정말 0이 되는지
  (2) 남는 좁은 길이 있다면 어디인지 (피할 길이 없는 곳인지, 데이터가 이상한 곳인지)
  (3) 도로 등급 13종이 모두 경로에 들어가는지 (고속도로부터 골목까지 한 번씩은 지나가게)
  (4) 회전 제한 위반이 없는지

골목 페널티 — 여기서만 쓰는 '최대 회피' 값 (all_test·test_total의 10 / 0.5 / 1.0보다 훨씬 셈)
  비용 = 길이 × (1 + k(1 − 점수) + 좁은 길 페널티)
  2단계(narrow_lv 2, 폭 4m 미만·비포장): 1000 + k  → 4m 미만 1m 대신 약 1km 돌아가는 것도 택함 = 사실상 금지
  1단계(narrow_lv 1, 폭 4~6m):            10 + k    → 선호 점수로 얻을 수 있는 이득(최대 k)보다 항상 큼
  출발·도착 NEAR(1000m) 안 교차로는 페널티 없음 (목적지 진입로는 어쩔 수 없이 좁을 수 있으므로) — 다른 시험과 같음
  '최단' = 페널티 없는 순수 최단 (비교 기준), '골목회피' = 선호 없이 골목만 최대 회피
  프리셋은 거리 +30% · 시간 +50% 한도 안에서 k를 이분탐색 (test_total.py와 같은 방식)
"""
import os, sys, time
import numpy as np, pandas as pd, geopandas as gpd, networkx as nx
from shapely.geometry import Point
from pyproj import Transformer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TD = os.path.join(BASE, "total_data")
OUTCSV = os.path.join(BASE, "gg_east", "data", "check_alley_max_summary.csv")
OUTNW = os.path.join(BASE, "gg_east", "data", "check_alley_max_narrow_left.csv")

MAX_DETOUR, MAX_TIME, K_MAX = 0.30, 0.50, 50.0
NW2, NW1 = 1000.0, 10.0          # 최대 회피 값 (위 설명)
NEAR = 1000
PRESETS = {"최단": None, "골목회피": "none", "직선길": "straight", "수변길": "water", "숲길": "green", "카페길": "cafe"}
# 6개 구간 (모두 30km 이상). 끝점 일부를 시골 계곡·마을에 둬서 작은 길(unclassified·living_street)도 지나가게 함
OD = [("연신내역", 37.6190, 126.9210, "수동 비룡계곡", 37.7290, 127.3330),
      ("마곡나루역", 37.5667, 126.8272, "하남 검단산 입구", 37.5280, 127.2240),
      ("노원역", 37.6551, 127.0617, "양평 용문사", 37.5430, 127.5850),
      ("사당역", 37.4766, 126.9816, "가평 용추계곡", 37.8650, 127.4600),
      ("가평역", 37.8142, 127.5110, "여주 신륵사", 37.2990, 127.6480),
      ("경기광주 곤지암역", 37.3514, 127.3460, "남양주 진접 광릉숲", 37.7480, 127.1700)]

T0 = time.time()
print("=== 1. 그래프 ===")
seg = gpd.read_file(os.path.join(TD, "total_segments.gpkg"),
                    columns=["id", "u", "v", "oneway", "highway", "junction", "length", "speed_est", "region", "road_name",
                             "road_w", "unpaved", "narrow_lv", "straight_s", "water_s", "green_s", "cafe_s"])
nod = gpd.read_file(os.path.join(TD, "total_nodes.gpkg")).to_crs(5186)
rst = pd.read_csv(os.path.join(TD, "total_restrictions.csv"))
G = nx.DiGraph()
def add_short(u, v, a):
    if G.has_edge(u, v) and G[u][v]["length"] <= a["length"]:
        return
    G.add_edge(u, v, **a)
f0 = lambda x: 0.0 if pd.isna(x) else float(x)
for i, r in enumerate(seg[["id", "u", "v", "oneway", "highway", "junction", "length", "speed_est", "region", "road_name",
                           "narrow_lv", "straight_s", "water_s", "green_s", "cafe_s"]].itertuples(index=False)):
    s_ = str(r.oneway).strip().lower(); rev = s_ == "-1"; one = s_ in ("yes", "true", "1") or rev
    if s_ in ("nan", "none", "", "<na>") and (str(r.highway) in ("motorway", "motorway_link", "trunk_link")
                                              or str(r.junction) in ("roundabout", "circular")):
        one = True
    a = dict(length=r.length, way=int(r.id), sec=r.length / (r.speed_est / 3.6), reg=r.region, seg=i, hw=str(r.highway),
             name=r.road_name if isinstance(r.road_name, str) else "",
             straight=f0(r.straight_s), water=f0(r.water_s), green=f0(r.green_s), cafe=f0(r.cafe_s), none=1.0,
             nlv=0 if pd.isna(r.narrow_lv) else int(r.narrow_lv))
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
VIA = ({v for _, v, _ in T_NO} | {v for _, v in T_ONLY}) & set(G.nodes)
for y in VIA:
    ins, outs = list(G.in_edges(y, data=True)), list(G.out_edges(y, data=True))
    for x, _, di in ins:
        vy = ("t", y, x); G.add_edge(x, vy, **di)
        for _, z, do in outs:
            if turn_ok(di["way"], y, do["way"]):
                G.add_edge(vy, z, **do)
        G.remove_edge(x, y)
real = lambda n: n[1] if isinstance(n, tuple) else n
print(f"  노드 {G.number_of_nodes():,} / 엣지 {G.number_of_edges():,} ({time.time()-T0:.0f}초)")

big = max(nx.strongly_connected_components(G), key=len)
tf = Transformer.from_crs(4326, 5186, always_xy=True)
cand = nod[nod["id"].isin({n for n in big if not isinstance(n, tuple)})].reset_index(drop=True)
nxy = nod.set_index("id").geometry
def nearest(la, lo):
    x, y = tf.transform(lo, la); d = cand.distance(Point(x, y)); i = d.idxmin()
    return int(cand.loc[i, "id"]), d[i]
def near_set(s, t):
    out = set()
    for n in (s, t):
        out |= set(nod.loc[nod.distance(nxy[n]) <= NEAR, "id"].astype(int))
    return out
def violations(p):
    return sum(1 for x, y, z in zip(p, p[1:], p[2:]) if not turn_ok(G[x][y]["way"], real(y), G[y][z]["way"]))
def km_min(p):
    E = [G[x][y] for x, y in zip(p, p[1:])]
    return sum(e["length"] for e in E) / 1000, sum(e["sec"] for e in E) / 60
def cost(key, k, near):
    def w(u, v, d):
        pen = k * (1 - d[key]) if key and key != "none" else 0.0
        if d["nlv"] and real(u) not in near:
            pen += (NW2 if d["nlv"] == 2 else NW1) + k
        return d["length"] * (1 + pen)
    return w
def route(s, t, key, p_raw, near):
    if key is None:
        return p_raw, 0.0
    best = nx.shortest_path(G, s, t, weight=cost(None, 0.0, near))       # 골목만 최대 회피
    if key == "none":
        return best, 0.0
    bk = 0.0; b_km, b_min = km_min(p_raw); lo, hi = 0.0, K_MAX
    for _ in range(6):
        k = (lo + hi) / 2
        p = nx.shortest_path(G, s, t, weight=cost(key, k, near))
        km, mn = km_min(p)
        if km / b_km - 1 <= MAX_DETOUR and mn / b_min - 1 <= MAX_TIME:
            best, bk, lo = p, k, k
        else:
            hi = k
    return best, bk

print("\n=== 2. 6개 구간 왕복 (프리셋 6개 × 가는 길·오는 길) ===")
rows, left, hw_km = [], [], {}
for a_nm, la1, lo1, b_nm, la2, lo2 in OD:
    (a, da), (b, db) = nearest(la1, lo1), nearest(la2, lo2)
    print(f"\n[{a_nm} ↔ {b_nm}]  (좌표 → 가장 가까운 교차로 {da:.0f}m · {db:.0f}m)")
    for leg, s, t in (("가는 길", a, b), ("오는 길", b, a)):
        near = near_set(s, t)
        p_raw = nx.shortest_path(G, s, t, weight="length"); b_km, b_min = km_min(p_raw)
        for pre, key in PRESETS.items():
            t1 = time.time()
            p, k = route(s, t, key, p_raw, near)
            km, mn = km_min(p)
            n2 = n2f = n1 = n1f = 0.0
            for x, y in zip(p, p[1:]):
                e = G[x][y]; hw_km.setdefault(pre, {}).setdefault(e["hw"], 0.0)
                hw_km[pre][e["hw"]] += e["length"] / 1000
                if e["nlv"]:
                    far = real(x) not in near
                    if e["nlv"] == 2:
                        n2 += e["length"]; n2f += e["length"] * far
                    else:
                        n1 += e["length"]; n1f += e["length"] * far
                    if far and pre != "최단":
                        r = seg.iloc[e["seg"]]
                        left.append(dict(od=f"{a_nm} ↔ {b_nm}", leg=leg, preset=pre, lv=e["nlv"], way=e["way"],
                                         road_name=e["name"], highway=e["hw"], region=e["reg"], road_w=r["road_w"],
                                         unpaved=r["unpaved"], length_m=round(e["length"], 1)))
            v = violations(p)
            rows.append(dict(od=f"{a_nm} ↔ {b_nm}", leg=leg, preset=pre, km=round(km, 1), d_km=round((km / b_km - 1) * 100, 1),
                             min=round(mn), d_min=round((mn / b_min - 1) * 100, 1), k=round(k, 1),
                             n2=round(n2), n2_far=round(n2f), n1=round(n1), n1_far=round(n1f), viol=v))
            print(f"  {leg} {pre:4s} {km:5.1f}km ({(km/b_km-1)*100:+4.0f}%) {mn:4.0f}분 ({(mn/b_min-1)*100:+4.0f}%) k={k:4.1f} · "
                  f"4m미만 {n2:5.0f}m (1km밖 {n2f:4.0f}) · 4~6m {n1:5.0f}m (1km밖 {n1f:4.0f}) · 회전위반 {v} ({time.time()-t1:.0f}초)")

S = pd.DataFrame(rows); S.to_csv(OUTCSV, index=False, encoding="utf-8-sig")
L = pd.DataFrame(left); L.to_csv(OUTNW, index=False, encoding="utf-8-sig")

print("\n=== 3. 요약 (12개 경로 합계, 프리셋별) ===")
g = S.groupby("preset", sort=False).agg(km=("km", "sum"), d_km=("d_km", "mean"), d_min=("d_min", "mean"),
                                        n2=("n2", "sum"), n2_far=("n2_far", "sum"), n1=("n1", "sum"), n1_far=("n1_far", "sum"),
                                        min30=("km", "min"), viol=("viol", "sum"))
print(g.round(1).to_string())

print("\n=== 4. 도로 등급별 지나간 거리 (km, 12개 경로 합계) ===")
H = pd.DataFrame(hw_km).fillna(0).round(1)
order = ["motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link",
         "tertiary", "tertiary_link", "unclassified", "residential", "living_street"]
H = H.reindex(order + [i for i in H.index if i not in order]).fillna(0)
print(H.to_string())
miss = [h for h in order if H.loc[h].sum() == 0]
print(f"  13개 등급 중 안 지나간 것: {miss if miss else '없음'}")

print("\n=== 5. 출발·도착 1km 밖에서 남은 좁은 길 (최단 제외) ===")
if len(L):
    W = L.groupby(["lv", "way", "road_name", "highway", "region"], dropna=False).agg(
        m=("length_m", "max"), road_w=("road_w", "first"), unpaved=("unpaved", "first"), n=("preset", "size"),
        where=("od", lambda x: ", ".join(sorted(set(x))))).reset_index().sort_values(["lv", "m"], ascending=[False, False])
    print(W.to_string(index=False))
else:
    print("  없음")

fails = []
if S["viol"].sum():
    fails.append(f"회전 위반 {S['viol'].sum()}건")
if (S[S.preset == "최단"]["km"] < 30).any():
    fails.append("30km 안 되는 구간 있음")
if (S[S.preset != "최단"]["n2_far"] > 0).any():
    fails.append("최대 회피인데 1km 밖 4m 미만 남음 (5장 확인)")
print(f"\n{'✗ ' + ', '.join(fails) if fails else '✓ 모두 통과'}  (전체 {time.time()-T0:.0f}초)")
print(f"저장: {OUTCSV}\n      {OUTNW}")
