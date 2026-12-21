
import os, time, random
import numpy as np, pandas as pd, geopandas as gpd, networkx as nx
from pyproj import Transformer

BASE = os.path.dirname(os.path.abspath(__file__))
# 공유파일/경기동부 안에서 돌리면 같은 폴더의 데이터를, 원래 프로젝트 폴더에서 돌리면 gg_east/data를 읽음
DATA = BASE if os.path.exists(os.path.join(BASE, "gg_segments_final.gpkg")) else os.path.join(BASE, "gg_east", "data")
CRS_M = 5186
MAX_DETOUR = 0.30     # 우회 허용 한도 (서울과 동일)
MAX_TIME   = 0.50     # 시간 허용 한도: 순수 최단 시간 대비 +50% (팀원 리뷰 2026-12-05, 팀에서 정할 값)
                      #  동부는 고속도로·국도와 마을길 속도 차가 커서 거리만 묶으면 시간이 크게 늘 수 있음
NW   = 5.0            # 좁은 길 2단계(폭 4m 미만·비포장) 페널티 → 길이 ×6. 서울 골목 최대 2.5보다 일부러 2배 셈
NW1  = 0.2            # 좁은 길 1단계(폭 4~6m) 페널티 → 길이 ×1.2. 시골 4~6m는 대부분 드라이브 길이라 약하게
                      #  (팀원 리뷰 2026-12-05: 1.0이면 너무 셈). 5장 결과 보며 조절
REL  = 0.2            # 선호 가중치를 키울수록 좁은 길 페널티도 같이 키움 (서울과 동일)
NEAR = 1000           # 출발·도착 반경 안(m)의 좁은 길은 페널티 없음 — 펜션·카페 진입로 허용
T0 = time.time()

seg = gpd.read_file(os.path.join(DATA, "gg_segments_final.gpkg"))
seg = seg.rename(columns={"fun_강변길": "f_river", "fun_계곡숲길": "f_valley"})
for c in ("f_river", "f_valley"):          # 모델이 건너뛰어져 컬럼이 없을 때 대비
    if c not in seg.columns:
        seg[c] = 0.0
if "narrow_lv" not in seg.columns:         # 예전 저장본 대비: narrow 참이면 2단계
    seg["narrow_lv"] = seg["narrow"].astype(bool) * 2
nodes = gpd.read_file(os.path.join(DATA, "gg_nodes.gpkg"), ignore_geometry=True)
rst = pd.read_csv(os.path.join(DATA, "restrictions_gg.csv"))
print(f"로드 {time.time()-T0:.0f}초 / 분할 엣지 {len(seg):,} / 노드 {len(nodes):,} / 회전 제한 {len(rst):,}")

# ---------- 1. 그래프 복원 (본 코드와 같은 규칙) ----------
print("\n=== 1. 그래프 복원 ===")
G = nx.DiGraph()

def add_short(u, v, attrs):
    """같은 두 교차로 사이에 도로가 여러 개면 짧은 쪽을 남김"""
    if G.has_edge(u, v) and G[u][v]["length"] <= attrs["length"]:
        return
    G.add_edge(u, v, **attrs)

n_one = n_rev = n_implied = 0
for r in seg.itertuples(index=False):
    s_ = str(r.oneway).strip().lower()
    rev = (s_ == "-1")
    one = s_ in ("yes", "true", "1") or rev
    # OSM 규칙: oneway 빈칸이어도 고속도로·램프·회전교차로는 일방통행
    if s_ in ("nan", "none", "") and (str(r.highway) in ("motorway", "motorway_link", "trunk_link")
                                      or str(r.junction) in ("roundabout", "circular")):
        one = True
        n_implied += 1
    n_one += one
    n_rev += rev
    attrs = dict(
        length=r.length, way=int(r.id), name=r.road_name if isinstance(r.road_name, str) else "",
        fun=r.fun, f_river=r.f_river, f_valley=r.f_valley,
        river=r.river_s, valley=r.valley_s, forest=r.forest2_s, water=r.water_s, green=r.green_s,
        cafe=r.cafe_s, smooth=r.smooth_s, curve=r.curve_s, straight=r.straight_s, grade=r.grade_s,
        speed=r.speed_est, rank=int(r.road_rank),
        expwy=bool(r.is_expwy), tunnel=bool(r.is_tunnel), narrow=bool(r.narrow), nlv=int(r.narrow_lv),
    )
    u, v = int(r.u), int(r.v)
    if rev:
        add_short(v, u, attrs)
    else:
        add_short(u, v, attrs)
        if not one:
            add_short(v, u, attrs)

# 회전 제한: 제한 있는 교차로만 진입 방향별로 쪼갬 (서울과 동일)
NO_TURN = {(int(f), int(v), int(t)) for k, f, v, t in rst.itertuples(index=False) if k.startswith("no_")}
ONLY_TURN = {}
for k, f, v, t in rst.itertuples(index=False):
    if k.startswith("only_"):
        ONLY_TURN.setdefault((int(f), int(v)), set()).add(int(t))

def turn_ok(w_in, y, w_out):
    if (w_in, y, w_out) in NO_TURN:
        return False
    if (w_in, y) in ONLY_TURN and w_out not in ONLY_TURN[(w_in, y)]:
        return False
    return True

VIA = ({v for _, v, _ in NO_TURN} | {v for _, v in ONLY_TURN}) & set(G.nodes)
n_split = n_block = 0
for y in VIA:
    ins = list(G.in_edges(y, data=True))
    outs = list(G.out_edges(y, data=True))
    for x, _, din in ins:
        vy = ("t", y, x)                       # x에서 들어온 교차로 y
        G.add_edge(x, vy, **din)
        for _, z, dout in outs:
            if turn_ok(din["way"], y, dout["way"]):
                G.add_edge(vy, z, **dout)
            else:
                n_block += 1
        G.remove_edge(x, y)
        n_split += 1
print(f"  회전 제한 교차로 {len(VIA):,}개 / 진입 방향 {n_split:,}개로 분리 / 막은 회전 {n_block:,}개")
print(f"  노드 {G.number_of_nodes():,} / 엣지 {G.number_of_edges():,}")
print(f"  일방통행 {n_one:,} ({n_one/len(seg)*100:.1f}%) / 역방향 {n_rev} / 규칙으로 일방통행 처리 {n_implied:,}")

wcc = max(nx.weakly_connected_components(G), key=len)
big = max(nx.strongly_connected_components(G), key=len)
print(f"  약한 연결 {len(wcc)/G.number_of_nodes()*100:.1f}% / 강한 연결 {len(big)/G.number_of_nodes()*100:.1f}%")

random.seed(0)
ok = 0
pool = sorted(n for n in big if not isinstance(n, tuple))
for i in range(5):
    a, b = random.sample(pool, 2)
    try:
        p = nx.shortest_path(G, a, b, weight="length")
        print(f"  무작위 최단경로 {i+1}: OK — {sum(G[x][y]['length'] for x, y in zip(p, p[1:]))/1000:.1f}km")
        ok += 1
    except nx.NetworkXNoPath:
        print(f"  무작위 최단경로 {i+1}: 실패")
print(f"  성공 {ok}/5  ({time.time()-T0:.0f}초)")

# ---------- 2. 경로 탐색 함수 ----------
EL = list(G.edges())
for i, e in enumerate(EL):
    G.edges[e]["i"] = i                         # 비용은 그래프에 쓰지 않고 배열로 계산 (속도)
LEN = np.array([G.edges[e]["length"] for e in EL])
FK = ["fun", "f_river", "f_valley", "river", "valley", "forest", "water", "green", "cafe",
      "smooth", "curve", "straight", "grade"]
FEAT = {k: np.nan_to_num(np.array([G.edges[e][k] for e in EL], float), nan=0.5) for k in FK}
NAR = np.array([G.edges[e]["narrow"] for e in EL])                    # 2단계 (통계용)
NLV = np.array([G.edges[e]["nlv"] for e in EL])
NARW = np.select([NLV == 2, NLV == 1], [NW, NW1], 0.0)                 # 엣지별 좁은 길 페널티 세기
SPD = np.maximum(np.nan_to_num(np.array([G.edges[e]["speed"] for e in EL], float), nan=25), 5)

def orig(n):
    return n[1] if isinstance(n, tuple) else n

tr = Transformer.from_crs(4326, CRS_M, always_xy=True)
_x, _y = tr.transform(nodes["lon"].values, nodes["lat"].values)
XY = dict(zip(nodes["id"].astype("int64"), zip(_x, _y)))
EXY = np.array([np.add(XY[orig(u)], XY[orig(v)]) / 2 for u, v in EL])   # 엣지 중간점

def cost_arr(pref, a, b, narrow):
    pen = np.zeros(len(LEN))
    for k, w in pref.items():
        pen += w * (1 - FEAT[k])
    if narrow:
        (ax, ay), (bx, by) = XY[orig(a)], XY[orig(b)]
        far = (((EXY[:, 0] - ax) ** 2 + (EXY[:, 1] - ay) ** 2 > NEAR ** 2) &
               ((EXY[:, 0] - bx) ** 2 + (EXY[:, 1] - by) ** 2 > NEAR ** 2))
        # 선호 가중치가 커질수록 좁은 길 페널티도 같이 키움 (서울 REL). 1단계는 세기 비율(NW1/NW)만큼만
        pen += (NARW + REL * sum(pref.values()) * NARW / NW) * far
    return LEN * (1 + pen)

def route(a, b, pref, narrow=True):
    if not pref and not narrow:
        return nx.bidirectional_dijkstra(G, a, b, weight="length")[1]
    C = cost_arr(pref, a, b, narrow)
    return nx.bidirectional_dijkstra(G, a, b, weight=lambda u, v, d: C[d["i"]])[1]

def idx(p):
    return np.array([G[x][y]["i"] for x, y in zip(p, p[1:])])

def km(p):
    return LEN[idx(p)].sum() / 1000

def stats(p):
    """거리·시간·좁은 길 비율(%) + 각 점수의 길이 가중 평균"""
    ii = idx(p); L = LEN[ii]; d = L.sum()
    r = {"km": d / 1000, "min": (L / (SPD[ii] / 3.6)).sum() / 60, "narrow": L[NAR[ii]].sum() / d * 100,
         "narrow1": L[NLV[ii] == 1].sum() / d * 100}
    for k in FK:
        r[k] = (FEAT[k][ii] * L).sum() / d
    return r

def mins(p):
    ii = idx(p)
    return (LEN[ii] / (SPD[ii] / 3.6)).sum() / 60

def route_capped(a, b, pref, narrow=True, iters=6):
    """우회율·시간 상한을 지키며 선호를 최대한 반영 (가중치 이분탐색, 서울과 동일 + 시간 한도)
    기준 = 순수 최단 (서울 check_turns와 동일). "최단" 프리셋(pref 없음)은 페널티 없는 순수 최단"""
    p_raw = route(a, b, {}, narrow=False)
    if not pref:
        return p_raw, 0.0
    p0 = route(a, b, {}, narrow)
    base, base_t = km(p_raw), mins(p_raw)
    lo, hi, best, bk = 0.0, 50.0, None, 0.0
    for _ in range(iters):
        k = (lo + hi) / 2
        p = route(a, b, {key: w * k for key, w in pref.items()}, narrow)
        if km(p) / base - 1 <= MAX_DETOUR and mins(p) / base_t - 1 <= MAX_TIME:
            best, bk, lo = p, k, k
        else:
            hi = k
    return (best or p0), bk

def violations(p):
    n = 0
    for x, y, z in zip(p, p[1:], p[2:]):
        w1, w2 = G[x][y]["way"], G[y][z]["way"]
        if w1 != w2 and not turn_ok(w1, orig(y), w2):
            n += 1
    return n

def road_sequence(p, min_m=500):
    """경로가 지나는 도로명을 순서대로 (일정 길이 이상만)"""
    seq, cur, acc = [], None, 0.0
    for x, y in zip(p, p[1:]):
        nm = G[x][y]["name"] or "(이름없음)"
        if nm == cur:
            acc += G[x][y]["length"]
        else:
            if cur is not None and acc >= min_m:
                seq.append((cur, acc))
            cur, acc = nm, G[x][y]["length"]
    if cur is not None and acc >= min_m:
        seq.append((cur, acc))
    return seq

# 출발·도착 후보: 강한 연결 안, 자동차전용·터널이 아닌 도로에 붙은 실제 교차로
okn = set()
for x, y, d in G.edges(data=True):
    if not d["expwy"] and not d["tunnel"]:
        okn.update(n for n in (x, y) if not isinstance(n, tuple))
okn = (okn - VIA) & big
cid = np.array(sorted(okn))
cxy = np.array([XY[n] for n in cid])

def nearest(lat, lon):
    x, y = tr.transform(lon, lat)
    d = (cxy[:, 0] - x) ** 2 + (cxy[:, 1] - y) ** 2
    i = int(np.argmin(d))
    return int(cid[i]), float(np.sqrt(d[i]))

PRESETS = {
    "최단":         {},
    "드라이브(종합)": {"fun": 1},
    "강변길":        {"f_river": 1},
    "계곡숲길":      {"f_valley": 1},
    "안 막히는 길":   {"smooth": 1},
}
# 실제 구간 (역 좌표 기준). 마지막 칸 = 외부 지도 거리우선 km → 최단거리 비교 출력 (출력의 "네이버"는 지금 카카오 값)
# 마지막 칸: 카카오맵 '거리우선' km (2026-12-05 조회 — 네이버 지도는 브라우저에서 막혀 카카오로 대신)
DEMOS = [
    ("덕소역 → 양수역",   37.5869, 127.2089, 37.5458, 127.3293, 16.3),
    ("양수역 → 양평역",   37.5458, 127.3293, 37.4925, 127.4918, 18.4),
    ("마석역 → 청평역",   37.6521, 127.3118, 37.7355, 127.4265, 15.9),
    ("청평역 → 가평역",   37.7355, 127.4265, 37.8147, 127.5105, 14.9),
    ("구리역 → 청평역",   37.6032, 127.1434, 37.7355, 127.4265, 33.5),
    ("용문역 → 여주역",   37.4824, 127.5945, 37.2825, 127.6286, 29.2),
    ("하남시청 → 양평역", 37.5393, 127.2148, 37.4925, 127.4918, 29.1),
    ("경기광주역 → 여주역", 37.3996, 127.2529, 37.2825, 127.6286, 41.0),
]
OD = []
for nm, la1, lo1, la2, lo2, truth in DEMOS:
    (a, da), (b, db) = nearest(la1, lo1), nearest(la2, lo2)
    OD.append((nm, a, b, truth))
    if max(da, db) > 300:
        print(f"  ⚠ {nm}: 가장 가까운 교차로가 {max(da, db):.0f}m 떨어짐 — 좌표 확인")

# ---------- 3. 가중치 민감도 ----------
print("\n=== 3. 가중치 민감도 (덕소역 → 양수역, 강변길 가중치, 좁은 길 페널티 포함) ===")
nm, a, b, _ = OD[0]
base = km(route(a, b, {}))
for w in [0, 1, 3, 10, 30]:
    r = stats(route(a, b, {"f_river": w} if w else {}))
    print(f"  w={w:3d}  {r['km']:5.1f}km (우회 {(r['km']/base-1)*100:+4.0f}%)  "
          f"강변길 {r['f_river']:.3f}  강변 {r['river']:.3f}  좁은 길 {r['narrow']:3.0f}%")

# ---------- 4. 실제 구간 데모 ----------
print("\n" + "=" * 70 + f"\n4. 실제 구간 데모 (우회 한도 거리 {MAX_DETOUR*100:.0f}%·시간 {MAX_TIME*100:.0f}%, 좁은 길 페널티 NW={NW}/NW1={NW1}, 출발·도착 {NEAR}m 예외)\n" + "=" * 70)
PATHS = {}                       # (구간, 프리셋) → 경로 (6장에서 재사용)
for nm, a, b, truth in OD:
    try:
        p_raw = route(a, b, {}, narrow=False)
    except nx.NetworkXNoPath:
        print(f"\n[{nm}] 경로 없음 — 건너뜀")
        continue
    raw = stats(p_raw)
    t = f" / 네이버 {truth:.1f}km ({(raw['km']/truth-1)*100:+.0f}%)" if truth else ""
    print(f"\n{'─'*70}\n[{nm}]  순수 최단 {raw['km']:.1f}km · 약 {raw['min']:.0f}분 · 좁은 길 {raw['narrow']:.0f}%{t}")
    PATHS[(nm, "순수 최단")] = p_raw
    b_r = None
    shown = {}                   # 경로 → 먼저 나온 프리셋 (같은 경로면 카드 하나로 합침)
    for pn, pref in PRESETS.items():
        p, k = route_capped(a, b, pref)
        PATHS[(nm, pn)] = p
        r = stats(p)
        if pn == "최단":
            b_r, b_set = r, set(zip(p, p[1:]))
        if tuple(p) in shown:
            print(f"\n  ▸ {pn}  (w={k:.1f}) — '{shown[tuple(p)]}'와 같은 경로 (카드 합침)")
            continue
        shown[tuple(p)] = pn
        ov = len(set(zip(p, p[1:])) & b_set) / max(len(p) - 1, 1) * 100
        print(f"\n  ▸ {pn}  (w={k:.1f})")
        print(f"    {r['km']:.1f}km · 약 {r['min']:.0f}분 (순수 최단 대비 거리 {(r['km']/raw['km']-1)*100:+.0f}% · "
              f"시간 {(r['min']/raw['min']-1)*100:+.0f}%) "
              f"· 좁은 길 {r['narrow']:.0f}% · 최단과 {ov:.0f}% 겹침")
        if pn != "최단":
            chg = [f"{lab} {b_r[key]:.2f}→{r[key]:.2f}" for key, lab in
                   [("fun", "종합"), ("f_river", "강변길"), ("f_valley", "계곡숲길"), ("river", "강변"),
                    ("valley", "계곡"), ("forest", "양옆숲"), ("smooth", "소통"), ("cafe", "카페")]
                   if abs(r[key] - b_r[key]) > 0.01]
            print(f"    변화: {' / '.join(chg) if chg else '최단과 동일'}")
        roads = road_sequence(p)
        txt = " → ".join(f"{rn}({L/1000:.1f})" for rn, L in roads[:8]) + (f" → … 외 {len(roads)-8}개" if len(roads) > 8 else "")
        print(f"    경로: {txt}")

# ---------- 5. 좁은 길 페널티 효과 ----------
print("\n=== 5. 좁은 길 페널티 효과 (페널티 없음 → 있음) ===")
rows = []
for nm, a, b, _ in OD:
    for pn in ["강변길", "계곡숲길"]:          # "최단"은 이제 페널티 없는 순수 최단이라 뺌
        if (nm, pn) not in PATHS:
            continue
        p0, _ = route_capped(a, b, PRESETS[pn], narrow=False)
        r0, r1 = stats(p0), stats(PATHS[(nm, pn)])
        rows.append(dict(구간=nm, 유형=pn, 좁전=r0["narrow"], 좁후=r1["narrow"], 약전=r0["narrow1"], 약후=r1["narrow1"],
                         거리전=r0["km"], 거리후=r1["km"]))
        print(f"  {nm:14s} {pn:5s} 좁은 길(4m↓) {r0['narrow']:3.0f}% → {r1['narrow']:3.0f}%  (4~6m) {r0['narrow1']:3.0f}% → {r1['narrow1']:3.0f}%   "
              f"거리 {r0['km']:5.1f} → {r1['km']:5.1f}km  시간 {r0['min']:3.0f} → {r1['min']:3.0f}분")
df = pd.DataFrame(rows)
for pn, g in df.groupby("유형", sort=False):
    print(f"  [평균] {pn:5s} 좁은 길(4m↓) {g['좁전'].mean():4.1f}% → {g['좁후'].mean():4.1f}%  (4~6m) {g['약전'].mean():4.1f}% → {g['약후'].mean():4.1f}%  "
          f"거리 {(g['거리후']/g['거리전']-1).mean()*100:+.0f}%")

# ---------- 5-1. 진단: 용문역 → 여주역 강변길 (팀원 리뷰 5번) ----------
# 페널티 없으면 28.8km, 있으면 36.6km로 늘었던 구간 — 가중치 k별로 거리·시간·좁은 길이 어떻게 바뀌는지
DIAG = [(nm, a, b) for nm, a, b, _ in OD if nm == "용문역 → 여주역"]
if DIAG:
    nm, a, b = DIAG[0]
    p_raw = route(a, b, {}, narrow=False); base, base_t = km(p_raw), mins(p_raw)
    print(f"\n=== 5-1. 진단: {nm} 강변길 (순수 최단 {base:.1f}km · {base_t:.0f}분) ===")
    for nar in (False, True):
        pc, kc = route_capped(a, b, PRESETS["강변길"], narrow=nar)
        print(f"  [좁은 길 페널티 {'있음' if nar else '없음'}] 이분탐색 결과 k={kc:.2f} → {km(pc):.1f}km")
        for k in (0, 1.56, 3.12, 6.25, 12.5, 25, 50):
            p = route(a, b, {"f_river": k} if k else {}, narrow=nar); r = stats(p)
            ok = r["km"] / base - 1 <= MAX_DETOUR and r["min"] / base_t - 1 <= MAX_TIME
            print(f"    k={k:5.2f}  {r['km']:5.1f}km ({(r['km']/base-1)*100:+4.0f}%)  {r['min']:3.0f}분 ({(r['min']/base_t-1)*100:+4.0f}%)  "
                  f"강변길 {r['f_river']:.3f}  좁은 길 {r['narrow']:3.0f}%/{r['narrow1']:3.0f}%  {'통과' if ok else '한도 초과'}")

# ---------- 6. 회전 제한 위반 검사 ----------
bad = [(k, v) for k, p in PATHS.items() if (v := violations(p))]
print(f"\n=== 6. 회전 제한 위반 검사 ===\n  위반 있는 경로 {len(bad)}/{len(PATHS)}개")
for (nm, pn), v in bad:
    print(f"  ✗ {nm} {pn}: {v}건")

# ---------- 7. 응답 속도 ----------
print("\n=== 7. 응답 속도 ===")
nm, a, b, _ = OD[4]
t = time.time(); route(a, b, {}, narrow=False); print(f"  다익스트라 1회 ({nm}) : {time.time()-t:.2f}초")
t = time.time(); route_capped(a, b, {"f_river": 1}); print(f"  route_capped 1회    : {time.time()-t:.2f}초  ← 실제 응답 시간")

print(f"\n전체 {time.time()-T0:.0f}초")
