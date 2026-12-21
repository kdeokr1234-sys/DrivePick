"""check_kakao_weights.py — 도로 등급별 배수(비용 = 길이 × 배수)를 주면 카카오 '거리우선'과 얼마나 같아지는지 (2026-12-07, 확인용)

본 코드·데이터는 안 건드림. 그래프·끝점·카카오 선은 check_kakao_route.py와 같음 (data/kakao_routes/R1~R12.txt).
등급 단계 L (highway 기준, _link는 본 도로와 같은 단계)
  0 motorway·trunk(자동차전용 포함)  1 primary  2 secondary  3 tertiary  4 unclassified·residential  5 living_street·기타
배수 조합
  선형   : 배수 = 1 + s × L/5                         (s = 단계 5의 추가 비율)
  계단형 : 배수 = 1 + s × min(L,3)/3 + (L>=4) × b       (큰길 사이 기울기 s, 작은 길 추가 b)
  예시   : 1.0 / 1.05 / 1.1 / 1.15 / 1.3 / 1.5 (설명 때 든 값)
평가: 같은 길 비율 = (우리 선 중 카카오 25m 안 비율 + 카카오 선 중 우리 25m 안 비율) / 2
과적합 확인: 6개 구간 중 1개를 빼고 나머지 5개로 가장 좋은 조합을 고른 뒤, 뺀 구간에서 점수 (6번 반복)
2차 (같은 날): 카카오 경로 30개 추가 (data/kakao_routes/routes_more.csv, K01~K30 — 서울 안 10·동부 안 10·서울↔동부 10, 편도)
  - 카카오 선이 우리 도로망 밖(25m 넘게 떨어짐)을 10% 넘게 지나면 지역 밖 경유로 보고 뺌 (이번엔 없음, 최저 93%)
  - 12개로 고른 조합을 새 30개에 그대로 대 봄 (진짜 처음 보는 경로 검증) → 42개 전체로 다시 고름 → 구간마다 하나씩 빼고 고르기
  - +폭Wm = secondary·tertiary·주택가라도 도로폭(road_w) W m 이상이면 단계 1(큰길)로 봄 — OSM 등급이 실제보다 낮은 길 보정
  - 큰길같음 = 고속·자동차전용과 primary를 같은 값(1.0)으로, 고속가산 = 고속도로만 조금 더 비싸게 (새 경로에서 고속도로로 돌아가는 문제 확인용)
"""
import os, time
import numpy as np, pandas as pd, geopandas as gpd, networkx as nx
from shapely.geometry import Point, LineString
from shapely.ops import unary_union
from pyproj import Transformer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TD = os.path.join(BASE, "total_data")
KD = os.path.join(BASE, "gg_east", "data", "kakao_routes")
OUT = os.path.join(BASE, "gg_east", "data", "check_kakao_weights.csv")   # 12개만 쓴 1차 결과는 *_12.csv
TOL = 25
ROUTES = {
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
MORE = pd.read_csv(os.path.join(KD, "routes_more.csv"))
GROUP = {k: "기존 12개" for k in ROUTES}
for r in MORE.itertuples(index=False):
    ROUTES[r.key] = (f"{r._2} → {r.to}", "편도", (r.lat1, r.lon1), (r.lat2, r.lon2))
    GROUP[r.key] = r.group
FIRST = "계단 s=0.2 b=0.6"   # 12개로 고른 조합
LEVEL = {"motorway": 0, "trunk": 0, "primary": 1, "secondary": 2, "tertiary": 3,
         "unclassified": 4, "residential": 4}           # 나머지(living_street 등) = 5

SETS = {"순수 최단": [1.0] * 6, "예시값": [1.0, 1.05, 1.1, 1.15, 1.3, 1.5]}
for s in (0.1, 0.2, 0.3, 0.4):
    SETS[f"선형 s={s}"] = [1 + s * L / 5 for L in range(6)]
for s in (0.0, 0.1, 0.15, 0.2, 0.25, 0.3):
    for b in (0.3, 0.6, 1.0):
        SETS[f"계단 s={s} b={b}"] = [1 + s * min(L, 3) / 3 + (b if L >= 4 else 0) for L in range(6)]
# 3차: 새 30개에서 고속도로로 돌아가는 문제 → 고속도로·국도·간선(단계 0·1)을 같은 값으로 두는 조합
for s in (0.1, 0.15, 0.2, 0.3):
    for b in (0.3, 0.6):
        SETS[f"큰길같음 s={s} b={b}"] = [1, 1, 1 + s / 2, 1 + s] + [1 + b] * 2
for m0 in (1.05, 1.1):   # 고속도로만 조금 비싸게
    SETS[f"고속가산 {m0}"] = [m0, 1.0, 1.05, 1.1, 1.6, 1.6]
for s in (0.0, 0.05):   # 경계 확인 (큰길같음 s=0.1이 가장 좋았음)
    for b in (0.6, 1.0):
        SETS[f"큰길같음 s={s} b={b}"] = [1, 1, 1 + s / 2, 1 + s] + [1 + b] * 2
SETS["큰길같음 s=0.1 b=1.0"] = [1, 1, 1.05, 1.1, 2.0, 2.0]
SETS = {k: (v, None) for k, v in SETS.items()}
for base in ("예시값", "계단 s=0.15 b=0.6", "큰길같음 s=0.15 b=0.6", "큰길같음 s=0.2 b=0.6"):
    for W in (20, 25):
        SETS[f"{base} +폭{W}m"] = (SETS[base][0], W)

# PROBE=글자 → 이름에 그 글자가 든 조합 + 순수 최단만 돌리고 결과는 *_probe 파일로 (본 결과 파일은 그대로)
PROBE = os.environ.get("PROBE")
T0 = time.time()
seg = gpd.read_file(os.path.join(TD, "total_segments.gpkg"),
                    columns=["id", "u", "v", "oneway", "highway", "junction", "length", "is_expwy", "road_w"])
nod = gpd.read_file(os.path.join(TD, "total_nodes.gpkg")).to_crs(5186)
rst = pd.read_csv(os.path.join(TD, "total_restrictions.csv"))
hw = seg["highway"].astype(str).str.replace("_link", "", regex=False)
LV = hw.map(LEVEL).fillna(5).astype(int).to_numpy().copy()
LV[seg["is_expwy"].fillna(False).astype(bool).values] = 0
# 4차: 폭 보정 — OSM 등급은 낮아도(예: 남양주 경춘로 18km = tertiary, 노드링크 시군도 107, 편도 2~3차로) 폭이 넓으면 큰길(단계 1)로
RW = seg["road_w"].to_numpy()
LVW = {None: LV}
for W in (20, 25):
    a = LV.copy(); a[(LV >= 2) & (LV <= 4) & (RW >= W)] = 1; LVW[W] = a
SEG_LEN = seg["length"].values
SEG_U = seg["u"].astype(int).values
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
if PROBE:
    SETS = {k: v for k, v in SETS.items() if k == "순수 최단" or PROBE in k}
    OUT = OUT.replace(".csv", "_probe.csv")
EDGES = [(d, d["seg"]) for _, _, d in G.edges(data=True)]
print(f"그래프 ({time.time()-T0:.0f}초) · 배수 조합 {len(SETS)}개 × 경로 {len(ROUTES)}개", flush=True)

def kakao(path):
    nm, dist, names, enc = open(path, encoding="utf-8").read().strip().split("#")
    v = [int(t, 36) for t in enc.split(",")]
    xs, ys = np.cumsum(v[0::2]) / 1e5, np.cumsum(v[1::2]) / 1e5
    X, Y = tf.transform(xs, ys)
    return int(dist), LineString(list(zip(X, Y)))

KK, ENDS = {}, {}
for key, (od, leg, (la1, lo1), (la2, lo2)) in ROUTES.items():
    kd, K = kakao(os.path.join(KD, f"{key}.txt"))
    KK[key] = (kd, K, K.buffer(TOL))
    ENDS[key] = (nearest(la1, lo1), nearest(la2, lo2))
geom = seg.geometry.values
from shapely import STRtree
tree = STRtree(geom)
COVER = {}
for key, (kd, K, Kb) in KK.items():
    pts = [K.interpolate(d) for d in np.arange(0, K.length, 10.0)]
    idx = tree.query(pts, predicate="dwithin", distance=TOL)
    COVER[key] = len(set(idx[0])) / len(pts) * 100
# 90% 미만만 뺌. 98% 미만이던 K08·K18·K19는 확인해 보니 데이터 빠짐이 아님:
#   K18 = 수도권제2순환 터널(우리 데이터에 양방향 굴 있음) 안에서 카카오 선이 58m 비켜 그려짐, K08·K19 = 출발·도착 공항·주차장 안 도로
OUTSIDE = [k for k, c in COVER.items() if c < 90]
print("카카오 선이 우리 도로 25m 안에 있는 비율 최저 5개:",
      ", ".join(f"{k} {COVER[k]:.1f}%" for k in sorted(COVER, key=COVER.get)[:5]))
print("지역 밖 경유로 뺀 경로:", OUTSIDE or "없음", flush=True)
for k in OUTSIDE:
    ROUTES.pop(k)

rows = []
for name, (mult, wk) in SETS.items():
    LVs = LVW[wk]
    m = np.array(mult)[LVs]
    for d, i in EDGES:
        d["c"] = SEG_LEN[i] * m[i]
    for key, (od, leg, *_ ) in ROUTES.items():
        kd, K, Kb = KK[key]
        p = nx.shortest_path(G, *ENDS[key], weight="c")
        segs = [G[x][y]["seg"] for x, y in zip(p, p[1:])]
        parts = [geom[i] for i in segs]
        o_len = SEG_LEN[segs].sum()
        Ob = unary_union(parts).buffer(TOL)
        a = sum(g.intersection(Kb).length for g in parts) / o_len
        b = K.intersection(Ob).length / K.length
        lv_km = np.bincount(LVs[segs], weights=SEG_LEN[segs], minlength=6) / 1000
        rows.append(dict(set=name, route=key, group=GROUP[key], od=od, leg=leg, kakao_km=kd / 1000, ours_km=o_len / 1000,
                         ours_on_kakao=a * 100, kakao_on_ours=b * 100, same=(a + b) * 50,
                         big_km=lv_km[:2].sum(), small_km=lv_km[4:].sum()))
    r = pd.DataFrame(rows[-len(ROUTES):])
    print(f"  {name:<18} 같은 길 {r.same.mean():5.1f}% (기존 {r[r.group=='기존 12개'].same.mean():.1f} · 새 {r[r.group!='기존 12개'].same.mean():.1f})  거리 {r.ours_km.sum():6.1f}km (카카오 {r.kakao_km.sum():.1f})"
          f"  ({time.time()-T0:.0f}초)", flush=True)

R = pd.DataFrame(rows).round(2)
R.to_csv(OUT, index=False, encoding="utf-8-sig")
NEW = R.group != "기존 12개"
def summary(D):
    S = D.groupby("set", sort=False).agg(same=("same", "mean"), ours_km=("ours_km", "sum"), kakao_km=("kakao_km", "sum"),
                                         small_km=("small_km", "sum"))
    S["vs_shortest_%"] = (S.ours_km / S.loc["순수 최단", "ours_km"] - 1) * 100
    S["vs_kakao_%"] = (S.ours_km / S.kakao_km - 1) * 100
    return S.round(2)
S = summary(R).sort_values("same", ascending=False)
S.to_csv(OUT.replace(".csv", "_summary.csv"), encoding="utf-8-sig")

print(f"\n=== 1) 12개로 고른 '{FIRST}'를 처음 보는 새 경로 {NEW.sum() // len(SETS)}개에 ===")
G1 = R[NEW & R.set.isin(["순수 최단", FIRST])].pivot_table(index="group", columns="set", values="same", aggfunc="mean")
G1.loc["새 경로 전체"] = R[NEW & R.set.isin(["순수 최단", FIRST])].groupby("set").same.mean()
print(G1.round(1).to_string())

print("\n=== 2) 42개 전체 조합별 (같은 길 높은 순, 상위 12) ===")
GS = R.pivot_table(index="set", columns="group", values="same", aggfunc="mean").round(1)
print(S.join(GS).head(12).to_string())
print("  순수 최단:", S.loc["순수 최단", "same"], "%")

print("\n=== 3) 구간 하나씩 빼고 고르기 (기존 6구간 + 새 경로 각각) ===")
cv = []
for od in R.od.unique():
    tr = R[R.od != od].groupby("set").same.mean()
    best = tr.idxmax()
    cv.append(dict(od=od, group=R[R.od == od].group.iloc[0], best_on_others=best,
                   held_out_same=R[(R.od == od) & (R.set == best)].same.mean(),
                   shortest_same=R[(R.od == od) & (R.set == "순수 최단")].same.mean()))
CV = pd.DataFrame(cv).round(1)
CV.to_csv(OUT.replace(".csv", "_cv.csv"), index=False, encoding="utf-8-sig")
print(CV.best_on_others.value_counts().to_string())
print(CV.groupby("group")[["held_out_same", "shortest_same"]].mean().round(1).to_string())
print(f"  전체 평균: 배수 {CV.held_out_same.mean():.1f}% / 순수 최단 {CV.shortest_same.mean():.1f}%")

best = S.index[0]
print(f"\n=== 가장 좋은 조합 '{best}' 배수: {[round(x, 3) for x in SETS[best][0]]} 폭보정 {SETS[best][1]} ===")
B = R[R.set == best].set_index("route"); B0 = R[R.set == "순수 최단"].set_index("route")
T = pd.DataFrame({"묶음": B.group, "구간": B.od, "최단": B0.same.round(0), "배수": B.same.round(0),
                  "카카오km": B.kakao_km.round(1), "우리km": B.ours_km.round(1)})
print(T.to_string())
print(f"\n({time.time()-T0:.0f}초) 저장: {OUT} (+ _summary, _cv)")
