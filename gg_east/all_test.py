import os, runpy
_chk = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "check_gg_east.py")
globals().update(runpy.run_path(_chk))
# ---------- 8. 수정 반영 확인 (시간 한도 · 최단 페널티 · 4~6m 페널티) ----------
print("\n=== 8. 수정 반영 확인 ===")
MAXT = globals().get("MAX_TIME", 0.5)      # 시간 한도 변수가 없으면 50%로 검사
names = sorted({k[0] for k in PATHS})
fails = []

for nm in names:
    if (nm, "순수 최단") not in PATHS:
        continue
    p0 = PATHS[(nm, "순수 최단")]
    r0 = stats(p0)
    s0 = set(zip(p0, p0[1:]))
    print(f"\n[{nm}]  순수 최단 {r0['km']:.1f}km · {r0['min']:.0f}분")
    for pn in PRESETS:
        if (nm, pn) not in PATHS:
            continue
        p = PATHS[(nm, pn)]
        r = stats(p)
        dk = r["km"] / r0["km"] - 1
        dt = r["min"] / r0["min"] - 1
        same = set(zip(p, p[1:])) == s0
        nar = "  ".join(f"{k} {v:.0f}%" for k, v in r.items() if "narrow" in k or "좁" in k)
        line = f"  {pn:8s} 거리 {dk*100:+4.0f}%  시간 {dt*100:+4.0f}%  {'순수최단과 같음' if same else ''}  {nar}"

        bad = []
        if pn == "최단" and not same:
            bad.append("최단에 페널티가 남아 있음")
        if dk > MAX_DETOUR + 0.005:
            bad.append(f"거리 우회 {dk*100:.0f}% > {MAX_DETOUR*100:.0f}%")
        if dt > MAXT + 0.005:
            bad.append(f"시간 {dt*100:.0f}% > {MAXT*100:.0f}%")
        print(("  ✗" if bad else "  ✓") + line[1:] + (f"   ← {', '.join(bad)}" if bad else ""))
        fails += [f"{nm} {pn}: {b}" for b in bad]

# 4~6m 페널티가 약해졌는지: 지난번 사라졌던 강변길이 돌아왔는지
key = ("청평역 → 가평역", "강변길")
if key in PATHS and ("청평역 → 가평역", "순수 최단") in PATHS:
    same = set(zip(PATHS[key], PATHS[key][1:])) == set(zip(*(lambda q: (q, q[1:]))(PATHS[("청평역 → 가평역", "순수 최단")])))
    print(f"\n청평역 → 가평역 강변길: {'여전히 최단과 같음 (4~6m 페널티가 아직 셀 수 있음)' if same else '최단과 다른 길이 나옴'}")

print(f"\n{'✗ ' + str(len(fails)) + '건' if fails else '✓ 모두 통과'}")
for f_ in fails:
    print("  -", f_)
# ---------- 9. 서울 + 동부 합친 데이터 연결 확인 (total_navigation_project.py 결과) ----------
# 합친 파일로 그래프를 새로 만들어 (서울 check_turns.py와 같은 규칙 + 회전 제한) 두 지역이 이어지는지 본다
import time, random
import numpy as np, pandas as pd, geopandas as gpd, networkx as nx
from shapely.geometry import Point
from pyproj import Transformer
print("\n=== 9. 서울 + 동부 합친 데이터 연결 확인 ===")
_t0 = time.time()
TOT = os.path.join(os.path.dirname(_chk), "total_data")   # __file__은 위 runpy가 덮어써서 _chk 기준
tseg = gpd.read_file(os.path.join(TOT, "total_segments.gpkg"), ignore_geometry=True,
                     columns=["id", "u", "v", "oneway", "highway", "junction", "length", "speed_est", "region", "road_name",
                              "straight_s", "water_s", "green_s", "cafe_s", "narrow_lv"])
tnod = gpd.read_file(os.path.join(TOT, "total_nodes.gpkg")).to_crs(5186)
trst = pd.read_csv(os.path.join(TOT, "total_restrictions.csv"))

TG = nx.DiGraph()
def _add(u, v, a):
    if TG.has_edge(u, v) and TG[u][v]["length"] <= a["length"]:
        return
    TG.add_edge(u, v, **a)
for r in tseg.itertuples(index=False):
    s_ = str(r.oneway).strip().lower(); rev = s_ == "-1"; one = s_ in ("yes", "true", "1") or rev
    if s_ in ("nan", "none", "", "<na>") and (str(r.highway) in ("motorway", "motorway_link", "trunk_link")
                                              or str(r.junction) in ("roundabout", "circular")):
        one = True
    a = dict(length=r.length, way=int(r.id), sec=r.length / (r.speed_est / 3.6), reg=r.region,
             name=r.road_name if isinstance(r.road_name, str) else "",
             straight=0.0 if pd.isna(r.straight_s) else r.straight_s, water=0.0 if pd.isna(r.water_s) else r.water_s,
             green=0.0 if pd.isna(r.green_s) else r.green_s, cafe=0.0 if pd.isna(r.cafe_s) else r.cafe_s,
             nlv=0 if pd.isna(r.narrow_lv) else int(r.narrow_lv))
    if rev:
        _add(int(r.v), int(r.u), a)
    else:
        _add(int(r.u), int(r.v), a)
        if not one:
            _add(int(r.v), int(r.u), a)
T_NO = {(f, v, t) for k, f, v, t, _ in trst.itertuples(index=False) if k.startswith("no_")}
T_ONLY = {}
for k, f, v, t, _ in trst.itertuples(index=False):
    if k.startswith("only_"):
        T_ONLY.setdefault((f, v), set()).add(t)
def _ok(wi, y, wo):
    return not ((wi, y, wo) in T_NO or ((wi, y) in T_ONLY and wo not in T_ONLY[(wi, y)]))
T_VIA = ({v for _, v, _ in T_NO} | {v for _, v in T_ONLY}) & set(TG.nodes)
for y in T_VIA:
    ins, outs = list(TG.in_edges(y, data=True)), list(TG.out_edges(y, data=True))
    for x, _, di in ins:
        vy = ("t", y, x); TG.add_edge(x, vy, **di)
        for _, z, do in outs:
            if _ok(di["way"], y, do["way"]):
                TG.add_edge(vy, z, **do)
        TG.remove_edge(x, y)
tbig = max(nx.strongly_connected_components(TG), key=len)
treg = pd.concat([tseg[["u", "region"]].rename(columns={"u": "n"}),
                  tseg[["v", "region"]].rename(columns={"v": "n"})]).drop_duplicates("n").set_index("n")["region"]
_real = [n for n in TG.nodes if not isinstance(n, tuple)]
_out = [n for n in _real if n not in tbig]
print(f"  노드 {TG.number_of_nodes():,} / 회전 제한 교차로 {len(T_VIA):,} / 강한 연결 {len(tbig)/TG.number_of_nodes()*100:.1f}% "
      f"({time.time()-_t0:.0f}초)")
print(f"  큰 덩어리 밖 교차로 {len(_out):,}개 — 지역별 {pd.Series(treg.reindex(_out).values).value_counts().to_dict()}")

# (1) 무작위 서울 ↔ 동부 쌍
_S = [n for n in tbig if not isinstance(n, tuple) and treg.get(n) == "seoul"]
_E = [n for n in tbig if not isinstance(n, tuple) and treg.get(n) == "gg_east"]
random.seed(1); _n_ok = 0; N_PAIR = 100
for _ in range(N_PAIR):
    a, b = (random.choice(_S), random.choice(_E)) if random.random() < 0.5 else (random.choice(_E), random.choice(_S))
    try:
        nx.shortest_path(TG, a, b, weight="length"); _n_ok += 1
    except nx.NetworkXNoPath:
        pass
print(f"  무작위 서울 ↔ 동부 {N_PAIR}쌍 중 경로 있음 {_n_ok}개")

# (2) 실제 구간 — 거리·시간·지역 바뀌는 횟수·회전 제한 위반·지나는 도로
_tf = Transformer.from_crs(4326, 5186, always_xy=True)
_cand = tnod[tnod["id"].isin({n for n in tbig if not isinstance(n, tuple)})].reset_index(drop=True)
def _nn(la, lo):
    x, y = _tf.transform(lo, la)
    return int(_cand.loc[_cand.distance(Point(x, y)).idxmin(), "id"])
def _viol(p):
    n = 0
    for x, y, z in zip(p, p[1:], p[2:]):
        yy = y[1] if isinstance(y, tuple) else y
        if not _ok(TG[x][y]["way"], yy, TG[y][z]["way"]):
            n += 1
    return n
# 마지막 칸: 카카오맵 '거리우선' km — 같은 좌표로 조회 (map.kakao.com/link/by/car/이름,위도,경도/..., 2026-12-05)
#   여주역 → 강남역은 카카오가 이천을 지나는 성남이천로로 가는데, 이천시는 데이터 범위 밖이라 우리는 고속도로로 돌아감 (+5%)
T_OD = [("서울역 → 가평역", 37.5547, 126.9707, 37.8147, 127.5107, 64.9), ("강남역 → 양평역", 37.4979, 127.0276, 37.4927, 127.4918, 48.7),
        ("잠실역 → 경기광주역", 37.5133, 127.1001, 37.3996, 127.2524, 21.5), ("청량리역 → 덕소역", 37.5803, 127.0469, 37.5869, 127.2089, 15.8),
        ("하남시청 → 서울역", 37.5393, 127.2148, 37.5547, 126.9707, 26.1), ("여주역 → 강남역", 37.2822, 127.6280, 37.4979, 127.0276, 65.5)]
_fails9 = []
for nm, la1, lo1, la2, lo2, kakao in T_OD:
    try:
        p = nx.shortest_path(TG, _nn(la1, lo1), _nn(la2, lo2), weight="length")
    except nx.NetworkXNoPath:
        print(f"  ✗ {nm}: 경로 없음"); _fails9.append(nm); continue
    E_ = [TG[x][y] for x, y in zip(p, p[1:])]
    sw = sum(1 for e1, e2 in zip(E_, E_[1:]) if e1["reg"] != e2["reg"])
    v = _viol(p)
    roads, last = [], None
    for e in E_:
        if e["name"] and e["name"] != last:
            roads.append(e["name"]); last = e["name"]
    _km = sum(e['length'] for e in E_) / 1000
    print(f"  {'✗' if v else '✓'} {nm:12s} {_km:5.1f}km (카카오 거리우선 {kakao:.1f}km, {(_km/kakao-1)*100:+.0f}%) · {sum(e['sec'] for e in E_)/60:3.0f}분 · "
          f"지역 바뀜 {sw}번 · 회전 위반 {v}건 · {' → '.join(roads[:6])}{' …' if len(roads) > 6 else ''}")
    if v:
        _fails9.append(nm)
if _n_ok < N_PAIR:
    _fails9.append(f"무작위 쌍 {N_PAIR - _n_ok}개 경로 없음")
print(f"\n  9장 {'✗ ' + ', '.join(_fails9) if _fails9 else '✓ 모두 통과'}  ({time.time()-_t0:.0f}초)")

# ---------- 10. 왕복 경로 예시 — 건대입구역 → 다산 스페이스원 → 건대입구역 (QGIS로 보기용 저장) ----------
# 9장 합친 그래프(TG)로 다섯 가지 경로: 최단(거리만) / 직선길(straight_s) / 수변길(water_s) / 숲길(green_s) / 카페길(cafe_s)
#   직선·수변·녹지는 두 지역 공통 점수. 카페는 동부에만 있어서 서울 구간은 0점으로 침 → 사실상 동부 구간에서만 끌림
#   (녹지 정의도 서울 = OSM 공원 겹침, 동부 = 위성 토지피복 좌우 샘플로 다름) 비용 = 길이 × (1 + k × (1 − 점수)), k는 최단 대비 거리 +30%·시간 +50% 안에서 가장 크게
#   (동부 check_gg_east.py route_capped와 같은 방식)
#   좁은 길 페널티 (2026-12-06 추가, 식은 동부 check_gg_east.py와 같고 값은 시험용으로 더 셈 — 아래 NW10 줄): narrow_lv 2단계(4m 미만·비포장) +NW, 1단계(4~6m) +NW1,
#   선호 가중치 k가 클수록 REL만큼 같이 커짐, 출발·도착 NEAR m 안은 페널티 없음. "최단"은 페널티 없는 순수 최단
# 결과: gg_east/data/route_gundae_dasan.gpkg → QGIS 프로젝트 route_gundae_dasan.qgz
print("\n=== 10. 왕복 경로: 건대입구역 → 다산 스페이스원 → 건대입구역 ===")
_t0 = time.time()
TRIP = [("건대입구역", 37.5404, 127.0692), ("다산 스페이스원", 37.6156, 127.1529)]   # 스페이스원 = OSM 현대프리미엄아울렛 스페이스원
PRE10 = {"최단": None, "직선길": "straight", "수변길": "water", "숲길": "green", "카페길": "cafe"}
_gseg = gpd.read_file(os.path.join(TOT, "total_segments.gpkg"),
                      columns=["id", "u", "v", "road_name", "highway", "region", "narrow_lv", "road_w", "speed_est", "length",
                               "straight_s", "water_s", "green_s", "cafe_s"])
_gseg = _gseg.sort_values("length").drop_duplicates(["u", "v"])          # 같은 두 교차로 사이는 짧은 것 (그래프와 같은 규칙)
_geo = {(int(u), int(v)): i for i, (u, v) in enumerate(zip(_gseg["u"], _gseg["v"]))}

def _km_min(p):
    E_ = [TG[x][y] for x, y in zip(p, p[1:])]
    return sum(e["length"] for e in E_) / 1000, sum(e["sec"] for e in E_) / 60

# 1차(12-06): check_gg_east.py와 같은 5.0, 0.2, 0.2 → k≈49에서 선호 점수에 밀려 4m 미만 골목을 그대로 지남 (기록 data/all_test_log_narrow_v1.txt)
# 2차(12-06, 시험용 강화): 2단계 10, 1단계 0.5, REL 1.0 (k만큼 같이 커짐 → 4m 미만 = 길이 × (11 + k))
NW10, NW1_10, REL10, NEAR10 = 10.0, 0.5, 1.0, 1000
_nod_xy = tnod.set_index("id").geometry

def _near_set(s, t):
    """출발·도착 NEAR10 m 안 교차로 — 펜션·카페 진입로처럼 어쩔 수 없는 좁은 길은 봐줌"""
    out = set()
    for n in (s, t):
        g0 = _nod_xy[n]
        out |= set(tnod.loc[tnod.distance(g0) <= NEAR10, "id"].astype(int))
    return out

def _cost(key, k, near):
    def w(u, v, d):
        ru = u[1] if isinstance(u, tuple) else u
        pen = k * (1 - d[key]) if key else 0.0
        if d["nlv"] and ru not in near:
            nw = NW10 if d["nlv"] == 2 else NW1_10
            pen += nw + REL10 * k * nw / NW10
        return d["length"] * (1 + pen)
    return w

def _route10(s, t, key):
    p_raw = nx.shortest_path(TG, s, t, weight="length")
    if key is None:
        return p_raw, 0.0
    near = _near_set(s, t)
    p0 = nx.shortest_path(TG, s, t, weight=_cost(None, 0.0, near))       # 좁은 길만 피한 경로 (한도 못 지키면 이것)
    b_km, b_min = _km_min(p_raw)
    lo, hi, best, bk = 0.0, 50.0, p0, 0.0
    for _ in range(6):
        k = (lo + hi) / 2
        p = nx.shortest_path(TG, s, t, weight=_cost(key, k, near))
        km_, mn_ = _km_min(p)
        if km_ / b_km - 1 <= 0.30 and mn_ / b_min - 1 <= 0.50:
            best, bk, lo = p, k, k
        else:
            hi = k
    return best, bk

_rows = []
_a, _b = _nn(TRIP[0][1], TRIP[0][2]), _nn(TRIP[1][1], TRIP[1][2])
_base = {}
for pre, key in PRE10.items():
    for leg, s, t in (("가는 길", _a, _b), ("오는 길", _b, _a)):
        p, k = _route10(s, t, key)
        real = [n[1] if isinstance(n, tuple) else n for n in p]
        real = [n for i, n in enumerate(real) if i == 0 or n != real[i - 1]]
        cum, mine = 0.0, []
        for st, (x, y) in enumerate(zip(real, real[1:])):
            if (x, y) in _geo:
                r = _gseg.iloc[_geo[(x, y)]]; g = r.geometry
            else:                                                    # 양방향 도로를 거꾸로 지날 때
                r = _gseg.iloc[_geo[(y, x)]]; g = r.geometry.reverse()
            cum += r["length"]
            mine.append(dict(preset=pre, leg=leg, step=st, road_name=r["road_name"] or "", highway=r["highway"],
                             region=r["region"], narrow_lv=int(r["narrow_lv"]), road_w=r["road_w"], speed=r["speed_est"],
                             straight_s=r["straight_s"], water_s=r["water_s"], green_s=r["green_s"],
                             cafe_s=0.0 if pd.isna(r["cafe_s"]) else r["cafe_s"],
                             length_m=round(r["length"], 1), cum_km=round(cum / 1000, 2), geometry=g))
        _rows += mine
        L = np.array([m["length_m"] for m in mine]); tot = L.sum()
        _km = tot / 1000
        _min = sum(m["length_m"] / (m["speed"] / 3.6) for m in mine) / 60
        _st = (np.array([m["straight_s"] for m in mine]) * L).sum() / tot
        _wa = (np.array([m["water_s"] for m in mine]) * L).sum() / tot
        _gr = (np.array([m["green_s"] for m in mine]) * L).sum() / tot
        _cf = (np.array([m["cafe_s"] for m in mine]) * L).sum() / tot
        _set = set(zip(real, real[1:]))
        if pre == "최단":
            _base[leg] = (_km, _min, _set)
        bkm, bmin, bset = _base[leg]
        ov = len(_set & bset) / max(len(_set), 1) * 100
        _roads, _last = [], None
        for m in mine:
            if m["road_name"] and m["road_name"] != _last:
                _roads.append([m["road_name"], 0.0]); _last = m["road_name"]
            if m["road_name"] and _roads:
                _roads[-1][1] += m["length_m"]
        print(f"  [{pre}] {leg}: {_km:.1f}km ({(_km/bkm-1)*100:+.0f}%) · 약 {_min:.0f}분 ({(_min/bmin-1)*100:+.0f}%) · k={k:.1f} · "
              f"직선 {_st:.2f} · 수변 {_wa:.2f} · 녹지 {_gr:.2f} · 카페 {_cf:.2f} · 최단과 {ov:.0f}% 겹침 · 회전 위반 {_viol(p)}건 · 좁은 길 2단계 "
              f"{sum(m['length_m'] for m in mine if m['narrow_lv'] == 2):.0f}m · 1단계 {sum(m['length_m'] for m in mine if m['narrow_lv'] == 1):.0f}m")
        print("      " + " → ".join(f"{n}({l/1000:.1f})" for n, l in _roads if l >= 500))
_R = gpd.GeoDataFrame(_rows, geometry="geometry", crs=5186)
_P = gpd.GeoDataFrame({"name": [TRIP[0][0], TRIP[1][0]], "role": ["출발·도착", "경유(반환점)"]},
                      geometry=gpd.points_from_xy([TRIP[0][2], TRIP[1][2]], [TRIP[0][1], TRIP[1][1]]), crs=4326).to_crs(5186)
_out = os.path.join(os.path.dirname(_chk), "gg_east", "data", "route_gundae_dasan.gpkg")
# 서울 데이터 ↔ 동부 데이터가 바뀌는 지점 (합친 경계가 이어지는 곳)
_sw = []
for (pre, leg), g_ in _R.groupby(["preset", "leg"], sort=False):
    g_ = g_.sort_values("step")
    for (_, r1), (_, r2) in zip(g_.iloc[:-1].iterrows(), g_.iloc[1:].iterrows()):
        if r1["region"] != r2["region"]:
            _sw.append(dict(preset=pre, leg=leg, change=f"{r1['region']} → {r2['region']}",
                            road=r2["road_name"] or r1["road_name"], geometry=Point(r2.geometry.coords[0])))
_SW = gpd.GeoDataFrame(_sw, geometry="geometry", crs=5186)
print(f"  지역 바뀌는 지점 {len(_SW)}곳: " + " / ".join(f"{r.preset} {r.leg} {r.change} ({r.road})" for r in _SW.itertuples()))
# 보기용: 같은 경로·같은 지역이 이어지는 조각을 한 줄로 (화살표를 일정 간격으로 찍기 위해)
from shapely.geometry import LineString
_runs = []
for (pre, leg), g_ in _R.groupby(["preset", "leg"], sort=False):
    cur, coords, km0 = None, [], 0.0
    for r in g_.sort_values("step").itertuples():
        if r.region != cur and coords:
            _runs.append(dict(preset=pre, leg=leg, region=cur, km=round(km0 / 1000, 2), geometry=LineString(coords)))
            coords, km0 = [], 0.0
        cur = r.region
        c = list(r.geometry.coords)
        coords += c if not coords else c[1:]
        km0 += r.length_m
    _runs.append(dict(preset=pre, leg=leg, region=cur, km=round(km0 / 1000, 2), geometry=LineString(coords)))
gpd.GeoDataFrame(_runs, geometry="geometry", crs=5186).to_file(_out, layer="route_line", driver="GPKG")
_R.to_file(_out, layer="route", driver="GPKG")
_P.to_file(_out, layer="points", driver="GPKG")
_SW.to_file(_out, layer="region_switch", driver="GPKG")
print(f"  저장: {_out} (route {len(_R):,}조각, region_switch {len(_SW)}개) ({time.time()-_t0:.0f}초)")

# ---------- 11. 왕복 5곳 — 잠실역 ↔ 경기 동부 (서울 ↔ 경기 드나들기, 2026-12-06) ----------
# 10장과 같은 그래프·프리셋·좁은 길 페널티(NW10 등)로 잠실역에서 5곳 왕복. 좌표는 OSM(nominatim)
#   가평역 · 여주 프리미엄 아울렛 (사용자 지정) / 양평 두물머리 · 광주 남한산성 행궁 · 남양주 축령산자연휴양림 (경치 프리셋 확인용으로 추가)
# 결과: gg_east/data/route_jamsil_5.gpkg (dest 컬럼으로 목적지 구분) → QGIS route_jamsil_5.qgz
print("\n=== 11. 왕복 5곳: 잠실역 ↔ 경기 동부 ===")
_t0 = time.time()
HOME11 = ("잠실역", 37.5133, 127.1001)
DEST11 = [("가평역", 37.81424, 127.51104), ("여주 프리미엄 아울렛", 37.24137, 127.61252),
          ("양평 두물머리", 37.53277, 127.31593), ("남한산성 행궁", 37.47784, 127.18285),
          ("축령산자연휴양림", 37.75478, 127.31445)]

def _segs(p, pre, leg, dest):
    real = [n[1] if isinstance(n, tuple) else n for n in p]
    real = [n for i, n in enumerate(real) if i == 0 or n != real[i - 1]]
    cum, out = 0.0, []
    for st, (x, y) in enumerate(zip(real, real[1:])):
        if (x, y) in _geo:
            r = _gseg.iloc[_geo[(x, y)]]; g = r.geometry
        else:
            r = _gseg.iloc[_geo[(y, x)]]; g = r.geometry.reverse()
        cum += r["length"]
        out.append(dict(dest=dest, preset=pre, leg=leg, step=st, u=x, road_name=r["road_name"] or "", highway=r["highway"],
                        region=r["region"], narrow_lv=int(r["narrow_lv"]), road_w=r["road_w"], speed=r["speed_est"],
                        straight_s=r["straight_s"], water_s=r["water_s"], green_s=r["green_s"],
                        cafe_s=0.0 if pd.isna(r["cafe_s"]) else r["cafe_s"],
                        length_m=round(r["length"], 1), cum_km=round(cum / 1000, 2), geometry=g))
    return out, set(zip(real, real[1:]))

_rows11, _sum11 = [], []
_h = _nn(HOME11[1], HOME11[2])
for dest, la, lo in DEST11:
    _d = _nn(la, lo)
    _near = _near_set(_h, _d)
    base = {}
    print(f"\n  [{HOME11[0]} ↔ {dest}]")
    for pre, key in PRE10.items():
        for leg, s, t in (("가는 길", _h, _d), ("오는 길", _d, _h)):
            p, k = _route10(s, t, key)
            mine, es = _segs(p, pre, leg, dest)
            _rows11 += mine
            L = np.array([m["length_m"] for m in mine]); tot = L.sum()
            km_, mn_ = _km_min(p)
            av = {c: (np.array([m[c + "_s"] for m in mine]) * L).sum() / tot for c in ("straight", "water", "green", "cafe")}
            if pre == "최단":
                base[leg] = (km_, mn_, es)
            bkm, bmin, bset = base[leg]
            regs = [m["region"] for m in mine]
            sw = sum(1 for a_, b_ in zip(regs, regs[1:]) if a_ != b_)
            n2 = sum(m["length_m"] for m in mine if m["narrow_lv"] == 2)
            n2far = sum(m["length_m"] for m in mine if m["narrow_lv"] == 2 and m["u"] not in _near)
            n1 = sum(m["length_m"] for m in mine if m["narrow_lv"] == 1)
            roads, last = [], None
            for m in mine:
                if m["road_name"] and m["road_name"] != last:
                    roads.append([m["road_name"], 0.0]); last = m["road_name"]
                if m["road_name"] and roads:
                    roads[-1][1] += m["length_m"]
            v = _viol(p)
            _sum11.append(dict(dest=dest, preset=pre, leg=leg, km=round(km_, 1), d_km=round((km_ / bkm - 1) * 100),
                               min=round(mn_), d_min=round((mn_ / bmin - 1) * 100), k=round(k, 1),
                               straight=round(av["straight"], 2), water=round(av["water"], 2), green=round(av["green"], 2),
                               cafe=round(av["cafe"], 2), overlap=round(len(es & bset) / max(len(es), 1) * 100),
                               region_sw=sw, viol=v, n2=round(n2), n2_far=round(n2far), n1=round(n1)))
            print(f"    [{pre}] {leg}: {km_:.1f}km ({(km_/bkm-1)*100:+.0f}%) · 약 {mn_:.0f}분 ({(mn_/bmin-1)*100:+.0f}%) · k={k:.1f} · "
                  f"직선 {av['straight']:.2f} · 수변 {av['water']:.2f} · 녹지 {av['green']:.2f} · 카페 {av['cafe']:.2f} · "
                  f"최단과 {len(es & bset)/max(len(es), 1)*100:.0f}% 겹침 · 지역 바뀜 {sw}번 · 회전 위반 {v}건 · "
                  f"4m 미만 {n2:.0f}m (1km 밖 {n2far:.0f}m) · 4~6m {n1:.0f}m")
            print("        " + " → ".join(f"{n}({l/1000:.1f})" for n, l in roads if l >= 1000))

_S11 = pd.DataFrame(_sum11)
_S11.to_csv(os.path.join(os.path.dirname(_chk), "gg_east", "data", "route_jamsil_5_summary.csv"), index=False, encoding="utf-8-sig")
_R11 = gpd.GeoDataFrame(_rows11, geometry="geometry", crs=5186).drop(columns="u")
_P11 = gpd.GeoDataFrame({"name": [HOME11[0]] + [d[0] for d in DEST11], "role": ["출발·도착"] + ["반환점"] * len(DEST11)},
                        geometry=gpd.points_from_xy([HOME11[2]] + [d[2] for d in DEST11], [HOME11[1]] + [d[1] for d in DEST11]),
                        crs=4326).to_crs(5186)
_sw11, _runs11 = [], []
for (dest, pre, leg), g_ in _R11.groupby(["dest", "preset", "leg"], sort=False):
    g_ = g_.sort_values("step"); prev, cur, coords, km0 = None, None, [], 0.0
    for r in g_.itertuples():
        if prev is not None and r.region != prev.region:
            _sw11.append(dict(dest=dest, preset=pre, leg=leg, change=f"{prev.region} → {r.region}",
                              road=r.road_name or prev.road_name, geometry=Point(r.geometry.coords[0])))
        if r.region != cur and coords:
            _runs11.append(dict(dest=dest, preset=pre, leg=leg, region=cur, km=round(km0 / 1000, 2), geometry=LineString(coords)))
            coords, km0 = [], 0.0
        cur = r.region
        c = list(r.geometry.coords); coords += c if not coords else c[1:]
        km0 += r.length_m; prev = r
    _runs11.append(dict(dest=dest, preset=pre, leg=leg, region=cur, km=round(km0 / 1000, 2), geometry=LineString(coords)))
_out11 = os.path.join(os.path.dirname(_chk), "gg_east", "data", "route_jamsil_5.gpkg")
if os.path.exists(_out11):
    os.remove(_out11)
gpd.GeoDataFrame(_runs11, geometry="geometry", crs=5186).to_file(_out11, layer="route_line", driver="GPKG")
_R11.to_file(_out11, layer="route", driver="GPKG")
_P11.to_file(_out11, layer="points", driver="GPKG")
gpd.GeoDataFrame(_sw11, geometry="geometry", crs=5186).to_file(_out11, layer="region_switch", driver="GPKG")
_bad11 = _S11[(_S11.viol > 0) | (_S11.region_sw == 0)]
print(f"\n  11장 {'✗ ' + str(len(_bad11)) + '개 (회전 위반 또는 지역 안 바뀜)' if len(_bad11) else '✓ 50개 경로 모두 회전 위반 0건 · 서울↔동부 넘나듦'}"
      f"  저장: {_out11} ({time.time()-_t0:.0f}초)")
