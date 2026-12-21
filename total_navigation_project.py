"""total_navigation_project.py — 서울 + 경기 동부 데이터를 경로 탐색용 하나로 합침

입력 (각 본 코드가 만든 저장본 — 이 파일은 다시 계산하지 않고 합치기만 함)
  서울  : final_total_in_seoul.py   → seoul_segments_final.gpkg / seoul_edges_final.gpkg / seoul_nodes.gpkg / restrictions.csv
  동부  : final_total_in_gg_east.py → gg_east/data/gg_segments_final.gpkg / gg_edges_final.gpkg / gg_nodes.gpkg / restrictions_gg.csv
출력 (total_data/)
  total_segments.gpkg   경로 탐색용 분할 엣지 (u → v), 그래프는 이 파일로 만듦
  total_edges.gpkg      way 단위 (점수 확인·지도용)
  total_nodes.gpkg      노드 좌표
  total_restrictions.csv 회전 제한 (두 지역 합집합) — 회전 제한 쪼개기는 합친 그래프에서 한 번만 할 것

합치는 규칙
  1. 두 지역 모두 같은 OSM 파일(south-korea-261104)이라 way·노드 번호가 같다 → 번호로 바로 이어짐
  2. 두 지역에 다 있는 way(서울 bbox가 구리·하남·다산까지 덮음)는 way 단위로 한쪽만 남김:
     way 가운데 점이 동부 7개 시군 안이면 동부 것, 아니면 서울 것 (각 지역 모델이 자기 땅에 맞춰져 있으므로)
  3. 컬럼은 합집합. 한쪽에만 있는 컬럼은 다른 쪽에서 빈칸(NaN) — 0으로 채우지 않음
     (예: 서울에는 강변길·계곡숲길 모델이 없으니 fun_강변길은 "0점"이 아니라 "모름")
  5. 합친 뒤 두 지역 같은 규칙으로 새 컬럼 추가 (5-2장): xing_100m · alley_stress · narrow_ok — 골목 스트레스 / 좁지만 좋은 길
  4. region 컬럼("seoul" / "gg_east")으로 어느 쪽 점수인지 표시. fun·green_s 등은 같은 이름이어도
     뜻(정규화 범위·녹지 정의)이 다르니 지역을 넘나드는 비교는 알고리즘 쪽에서 판단 (REVIEW_NOTES 5장)
"""
import os, time
import numpy as np, pandas as pd, geopandas as gpd

BASE = os.path.dirname(os.path.abspath(__file__))
GG = os.path.join(BASE, "gg_east", "data")
OUT = os.path.join(BASE, "total_data")
os.makedirs(OUT, exist_ok=True)
CRS_M = 5186
T0 = time.time()

# 서울 본 코드의 일방통행 보정 (로드뷰 확인분). 동부 쪽 같은 way에도 똑같이 적용 — 소유가 동부로 가도 보정이 빠지지 않게
ONEWAY_FIX = {470202034: "-1", 1437075625: "-1"}

# ---------- 1. 읽기 ----------
src = {
    "seoul":   dict(seg="seoul_segments_final.gpkg", edge="seoul_edges_final.gpkg", node="seoul_nodes.gpkg",
                    rst="restrictions.csv", dir=BASE),
    "gg_east": dict(seg="gg_segments_final.gpkg", edge="gg_edges_final.gpkg", node="gg_nodes.gpkg",
                    rst="restrictions_gg.csv", dir=GG),
}
SEG, EDG, NOD, RST = {}, {}, {}, {}
for rg, f in src.items():
    SEG[rg] = gpd.read_file(os.path.join(f["dir"], f["seg"])).to_crs(CRS_M)
    EDG[rg] = gpd.read_file(os.path.join(f["dir"], f["edge"])).to_crs(CRS_M)
    NOD[rg] = gpd.read_file(os.path.join(f["dir"], f["node"]))
    RST[rg] = pd.read_csv(os.path.join(f["dir"], f["rst"]))
    print(f"[{rg}] 분할 엣지 {len(SEG[rg]):,} / way {SEG[rg]['id'].nunique():,} / 노드 {len(NOD[rg]):,} / 회전 제한 {len(RST[rg]):,}")
region = gpd.read_file(os.path.join(GG, "gg_region.gpkg"), layer="sigungu").to_crs(CRS_M).union_all()
print(f"읽기 {time.time()-T0:.0f}초")

# ---------- 1-2. 서울 도로폭 · 좁은 길 (동부 19장과 같은 방법·같은 기준) ----------
# 서울 본 코드에는 도로폭이 없어서(골목 = 등급 1 + 속도 실측 없음으로 짐작) 여기서 붙임 → 두 지역 좁은 길 기준 통일
# 원자료: 국토지리정보원 연속수치지형도 도로중심선 (gg_east/raw 아래 zip 8개, 동부와 같은 파일)
# 처음 한 번만 서울 범위로 잘라 total_data/ngii_centerline_seoul.gpkg, way별 결과는 seoul_width_by_way.csv 로 저장
import glob, shapely
WIDTH_HARD, WIDTH_SOFT = 4.0, 6.0      # 동부와 동일: 4m 미만·비포장 = 2단계, 4~6m = 1단계 (사용자 확정 2026-12-05)
STEP = 20.0                            # 샘플 점 간격 (동부 8장과 동일)
NG_S = os.path.join(OUT, "ngii_centerline_seoul.gpkg")
W_S = os.path.join(OUT, "seoul_width_by_way.csv")

def local_angle(lines, pts, d=5.0):
    """선 위에서 점에 가장 가까운 위치의 진행 방향(도) — 동부 본 코드와 같은 함수"""
    s = shapely.line_locate_point(lines, pts)
    L = shapely.length(lines)
    a = shapely.line_interpolate_point(lines, np.clip(s - d, 0, L))
    b = shapely.line_interpolate_point(lines, np.clip(s + d, 0, L))
    return np.degrees(np.arctan2(shapely.get_y(b) - shapely.get_y(a), shapely.get_x(b) - shapely.get_x(a)))

if not os.path.exists(W_S):
    t0 = time.time()
    if not os.path.exists(NG_S):
        import pyogrio
        _bb = tuple(SEG["seoul"].to_crs(5179).total_bounds + [-200, -200, 200, 200])
        _parts = []
        for z in sorted(glob.glob(os.path.join(BASE, "gg_east", "raw", "**", "(연속수치지형도)도로중심선_*.zip"), recursive=True)):
            n = os.path.basename(z).rsplit("_", 1)[-1][:3]
            _parts.append(pyogrio.read_dataframe(f"/vsizip/{z}/N3L_A0020000_{n}.shp", encoding="cp949", bbox=_bb,
                                                 columns=["UFID", "RVWD", "RDLN", "PVQT"]))
        assert _parts, "도로중심선 zip 없음 — gg_east/raw 아래에 V-World 연속수치지형도 도로중심선 8개를 두세요"
        pd.concat(_parts, ignore_index=True).drop_duplicates("UFID").to_crs(CRS_M).to_file(NG_S, driver="GPKG")
    NG = gpd.read_file(NG_S, columns=["RVWD", "RDLN", "PVQT"]).reset_index(drop=True)
    # 분할 엣지마다 20m 간격 점 → 12m 안 가장 가까운 중심선, 방향 30° 안만 → way별 중앙값
    lines = SEG["seoul"].geometry.values
    nseg = np.maximum((shapely.length(lines) // STEP).astype(int), 1)
    rep = np.repeat(np.arange(len(lines)), nseg + 1)
    start = np.repeat(np.cumsum(nseg + 1) - (nseg + 1), nseg + 1)
    frac = (np.arange(len(rep)) - start) / np.repeat(nseg, nseg + 1)
    pts = shapely.line_interpolate_point(lines[rep], frac, normalized=True)
    P = gpd.GeoDataFrame({"w": SEG["seoul"]["id"].values[rep], "ang": local_angle(lines[rep], pts)}, geometry=pts, crs=CRS_M)
    _j = gpd.sjoin_nearest(P, NG, max_distance=12, distance_col="_d")
    _j = _j[~_j.index.duplicated()]
    _dd = np.abs((_j["ang"] - local_angle(NG.geometry.values[_j["index_right"].values], _j.geometry.values) + 180) % 360 - 180)
    _j = _j[(_dd <= 30) | (_dd >= 150)]
    _w = _j.groupby("w").agg(road_w=("RVWD", "median"), ng_lanes=("RDLN", "median"),
                             unpaved=("PVQT", lambda s: (s == "RDQ005").mean()), _n=("RVWD", "size"))
    _w["ng_cov"] = _w["_n"] / P.groupby("w").size().reindex(_w.index)
    _w.loc[_w["ng_cov"] < 0.5, ["road_w", "ng_lanes", "unpaved"]] = np.nan      # 절반 넘게 안 붙으면 값 없음
    _w.drop(columns="_n").rename_axis("id").to_csv(W_S)
    print(f"\n서울 도로폭 매칭: 중심선 {len(NG):,}개 / 샘플 점 {len(P):,}개 ({time.time()-t0:.0f}초)")
W = pd.read_csv(W_S, index_col="id")

# OSM lanes·surface는 서울 원시 저장본에서 (분할 엣지 파일엔 없음)
_raw = gpd.read_file(os.path.join(BASE, "seoul_edges_raw.gpkg"), columns=["id", "lanes", "surface"], ignore_geometry=True).drop_duplicates("id").set_index("id")
MINOR = ["residential", "unclassified", "living_street", "service", "road", "track"]
# 비포장 표시 정리·고속도로 좁은 길 해제 — 동부 19장과 같은 규칙 (2026-12-06 사용자 확정)
BIG_HW = ["motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link"]
PAVED = ["asphalt", "concrete", "paved", "concrete:plates", "concrete:lanes", "paving_stones", "sett", "chipseal", "metal"]

def seoul_narrow(df):
    """동부 19장과 같은 규칙. 노드링크 차로수가 없어 차로 확인은 OSM lanes만 씀.
    폭이 안 붙은 길은 서울 골목 정의(작은 등급 + 속도 실측 없음)면 1단계 — 동부의 '작은 등급 + 노드링크 없음'과 같은 뜻"""
    w = W.reindex(df["id"].values)
    road_w, unp = w["road_w"].values, w["unpaved"].values.copy()
    hw = df["highway"].astype(str).values
    expwy = df["is_expwy"].astype(bool).values
    surf = _raw["surface"].reindex(df["id"].values).isin(PAVED).values
    unp[(np.isin(hw, BIG_HW) | expwy | surf) & np.isfinite(unp)] = 0.0   # 큰 도로·자동차전용·OSM 포장이면 비포장 표시 무시
    lv = np.select([(road_w < WIDTH_HARD) | (unp > 0.5), road_w < WIDTH_SOFT,
                    np.isnan(road_w) & df["highway"].isin(MINOR).values & ~df["has_spd"].astype(bool).values], [2, 1, 1], 0)
    two = ~df["oneway"].astype(object).fillna("").astype(str).str.lower().isin(["yes", "-1", "true", "1"]).values
    ol = pd.to_numeric(_raw["lanes"].reindex(df["id"].values), errors="coerce").values
    fixA = two & (ol >= 2) & (road_w < WIDTH_HARD) & ~(unp > 0.5)
    fixB = two & (ol == 1) & (road_w >= WIDTH_SOFT)
    lv[fixA | fixB] = 1
    lv[np.isin(hw, ["motorway", "motorway_link", "trunk_link"]) | expwy] = 0   # 고속도로·램프·자동차전용은 좁은 길 아님
    return road_w, unp, lv.astype(int), int(fixA.sum()), int(fixB.sum())

for name, df in (("SEG", SEG["seoul"]), ("EDG", EDG["seoul"])):
    rw, up, lv, fa, fb = seoul_narrow(df)
    df["road_w"], df["unpaved"], df["narrow_lv"] = rw, up, lv
    df["narrow"] = lv == 2                      # 동부와 같은 뜻: 2단계만 참
    if name == "SEG":
        L = df["length"].values
        print(f"\n서울 도로폭 붙음 {np.isfinite(rw).mean()*100:.1f}% (분할 엣지) / 좁은 길 2단계 {L[lv == 2].sum()/1000:,.0f}km · "
              f"1단계 {L[lv == 1].sum()/1000:,.0f}km / 전체 {L.sum()/1000:,.0f}km  (차로 정보로 조정 {fa}·{fb}개)")
        _alley = (df["road_rank"] == 1) & ~df["has_spd"].astype(bool)          # 서울 check_turns.py 골목 정의
        _t = pd.crosstab(np.where(_alley, "서울 골목", "골목 아님"), lv, values=L / 1000, aggfunc="sum").round(0)
        print("  서울 골목 정의 vs 도로폭 단계 (km):\n" + _t.to_string())

# ---------- 2. 겹치는 way 소유 정하기 ----------
both = set(SEG["seoul"]["id"]) & set(SEG["gg_east"]["id"])
g = SEG["gg_east"][SEG["gg_east"]["id"].isin(both)]
# way 가운데 점 = way의 분할 엣지들을 이어 붙인 선의 중간 지점 (가장 긴 조각 가운데로 근사)
mid = g.loc[g.groupby("id")["length"].idxmax(), ["id", "geometry"]].set_index("id").geometry.interpolate(0.5, normalized=True)
to_east = set(mid.index[mid.within(region)])
to_seoul = both - to_east
print(f"\n두 지역에 다 있는 way {len(both):,}개 → 동부 7개 시군 안 {len(to_east):,}개는 동부 것, 나머지 {len(to_seoul):,}개는 서울 것")

# 같은 way인데 두 데이터가 다른지 (같은 OSM 파일이라 거의 같아야 정상)
_s = SEG["seoul"][SEG["seoul"]["id"].isin(both)]
_ow = lambda d: d.groupby("id")["oneway"].first().astype(object).fillna("").astype(str)
_cmp = pd.concat([_ow(_s).rename("s"), _ow(g).rename("g")], axis=1, join="inner")
print(f"  겹치는 way 중 oneway가 다른 것 {(_cmp['s'] != _cmp['g']).sum()}개")
_ks = set(map(tuple, _s[["id", "u", "v"]].values)); _kg = set(map(tuple, g[["id", "u", "v"]].values))
print(f"  분할 지점이 다른 조각: 서울에만 {len(_ks - _kg):,} / 동부에만 {len(_kg - _ks):,} — way 단위로 한쪽만 쓰니 중복 없음")

def keep(rg, df):
    drop = to_east if rg == "seoul" else to_seoul
    return df[~df["id"].isin(drop)].assign(region=rg)

# ---------- 3. 분할 엣지 합치기 ----------
seg = pd.concat([keep(rg, SEG[rg]) for rg in SEG], ignore_index=True)
seg = gpd.GeoDataFrame(seg, geometry="geometry", crs=CRS_M)
assert not seg.duplicated(["id", "u", "v"]).any(), "같은 조각이 두 번 들어감"

hit = seg["id"].isin(ONEWAY_FIX)
seg.loc[hit, "oneway"] = seg.loc[hit, "id"].map(ONEWAY_FIX)
print(f"\n일방통행 보정(서울 ONEWAY_FIX) {hit.sum()}개 조각")

# 한쪽에만 있는 참/거짓 컬럼은 빈칸 때문에 object가 되므로 숫자(1/0/빈칸)로 통일
for c in ("is_expwy", "is_tunnel", "has_spd"):
    seg[c] = seg[c].astype(bool)
for c in ("narrow", "flower"):
    if c in seg.columns:
        seg[c] = seg[c].map({True: 1.0, False: 0.0, 1: 1.0, 0: 0.0}).astype(float)
seg["road_rank"] = seg["road_rank"].astype(int)
seg["road_name"] = seg["road_name"].fillna("")
seg["fun_type"] = seg["fun_type"].fillna("")

FIRST = ["id", "u", "v", "region", "oneway", "highway", "junction", "length", "road_name", "road_rank",
         "is_expwy", "is_tunnel", "speed_est", "has_spd", "spd_wk", "jam", "fun", "fun_type"]
cols = FIRST + [c for c in seg.columns if c not in FIRST + ["geometry"]] + ["geometry"]
seg = seg[cols]

common = [c for c in cols if c in SEG["seoul"].columns and c in SEG["gg_east"].columns]
only_s = [c for c in cols if c in SEG["seoul"].columns and c not in SEG["gg_east"].columns]
only_g = [c for c in cols if c in SEG["gg_east"].columns and c not in SEG["seoul"].columns]
print(f"공통 컬럼 {len(common)}개 / 서울에만 {only_s} / 동부에만 {only_g}")

# ---------- 4. way 단위 · 노드 · 회전 제한 ----------
edg = pd.concat([keep(rg, EDG[rg]) for rg in EDG], ignore_index=True)
edg = gpd.GeoDataFrame(edg, geometry="geometry", crs=CRS_M)
hit = edg["id"].isin(ONEWAY_FIX)
edg.loc[hit, "oneway"] = edg.loc[hit, "id"].map(ONEWAY_FIX)
for c in ("is_expwy", "is_tunnel", "has_spd", "in_region"):
    if c in edg.columns:
        edg[c] = edg[c].map({True: 1.0, False: 0.0, 1: 1.0, 0: 0.0}).astype(float) if c == "in_region" else edg[c].astype(bool)
for c in ("narrow", "flower"):
    if c in edg.columns:
        edg[c] = edg[c].map({True: 1.0, False: 0.0, 1: 1.0, 0: 0.0}).astype(float)
edg = edg[[c for c in ["id", "region"] + [c for c in edg.columns if c not in ("id", "region", "geometry")] + ["geometry"]]]

used = set(seg["u"]) | set(seg["v"])
nod = pd.concat([NOD["seoul"], NOD["gg_east"]], ignore_index=True).drop_duplicates("id")
nod = gpd.GeoDataFrame(nod[nod["id"].isin(used)], geometry="geometry", crs=NOD["seoul"].crs)
miss = len(used - set(nod["id"]))

rst = pd.concat([RST["seoul"].assign(src="seoul"), RST["gg_east"].assign(src="gg_east")], ignore_index=True)
n_raw = len(rst)
rst = rst.groupby(["kind", "from_way", "via_node", "to_way"], as_index=False)["src"].agg(lambda s: "+".join(sorted(set(s))))
ways = set(seg["id"])
ok = rst["from_way"].isin(ways) & rst["to_way"].isin(ways) & rst["via_node"].isin(used)
print(f"\n회전 제한 {n_raw:,}건 → 중복 뺀 {len(rst):,}건 (두 자료 공통 {(rst['src'] == 'gg_east+seoul').sum():,}) "
      f"/ 합친 도로망에 way·교차로가 다 있는 것 {ok.sum():,}건만 저장")
# 두 자료에 다 있는 way끼리인데 한쪽에만 있는 제한 — 같은 OSM 파일이라 0에 가까워야 정상
_one = rst[(rst["src"] != "gg_east+seoul") & rst["from_way"].isin(both) & rst["to_way"].isin(both)]
print(f"  겹치는 way끼리인데 한쪽 자료에만 있는 제한 {len(_one)}건" + (f" ({_one['src'].value_counts().to_dict()})" if len(_one) else ""))
rst = rst[ok].reset_index(drop=True)

# ---------- 5. 경계에서 이어지는지 ----------
own = seg.groupby("region")[["u", "v"]].agg(lambda s: set(s)).apply(lambda r: r["u"] | r["v"], axis=1)
link = own["seoul"] & own["gg_east"]
cross = seg[seg["u"].isin(link) | seg["v"].isin(link)]
print(f"\n서울 ↔ 동부를 잇는 교차로 {len(link):,}개 (여기서 두 지역 조각이 만남, 이 교차로에 붙은 조각 {len(cross):,}개)")

# ---------- 5-2. 골목 스트레스 · 좁지만 좋은 길 (2026-12-07 사용자 요청, 새 컬럼만 추가 — 기존 값·서울 규칙은 그대로) ----------
# 폭(narrow_lv)만으로는 "폭은 되는데 주차·보행자·잦은 교차로로 신경 쓰이는 골목"과 "좁아도 쭉 이어지는 숲길"을 못 가름
#   xing_100m    조각 가운데 점 반경 100m 안 교차로 수 (교차로 = 서로 다른 이웃 노드 3개 이상. 연결 2개짜리는 모양점이라 뺌)
#   alley_stress 작은 등급 길(주택가·골목·unclassified 등)에서 xing_100m 4개 이상 = 1, 8개 이상 = 2, 그 밖 0
#                (서울 주택가 길이 중앙값 7개, 동부 주택가 1개 / 예: 서초 법원로3길 6개 → 1, 반포대로28길 9개 → 2, 정동길 1개 → 0)
#   narrow_ok    좁은 길 1단계 중 폭 4m 이상 실측 + xing_100m 2개 이하 + 경치 점수가 지역 안 상위 30% (길이 기준) = 1
#                경치 점수 = 지역별 fun 계열 최댓값 (서울 fun·fun_숲길·fun_도심 / 동부 fun·fun_강변길·fun_계곡숲길). 2단계(4m 미만·비포장)는 안전 때문에 제외
# 두 지역 같은 규칙. 합친 그래프에서 세야 경계 교차로도 맞게 셈
from scipy.spatial import cKDTree
XING_R, STRESS1, STRESS2, OK_XING, SCENIC_Q = 100.0, 4, 8, 2, 0.7
ALLEY_HW = ["residential", "living_street", "unclassified", "service", "road", "track"]
SCENIC = {"seoul": ["fun", "fun_숲길", "fun_도심"], "gg_east": ["fun", "fun_강변길", "fun_계곡숲길"]}
_e = pd.concat([seg[["u", "v"]], seg[["v", "u"]].rename(columns={"v": "u", "u": "v"})]).drop_duplicates()
_deg = _e.groupby("u").size()
_x = nod[nod["id"].isin(_deg.index[_deg >= 3])].to_crs(CRS_M)
_mid = seg.geometry.interpolate(0.5, normalized=True)
seg["xing_100m"] = [len(r) for r in cKDTree(np.c_[_x.geometry.x, _x.geometry.y]).query_ball_point(np.c_[_mid.x, _mid.y], XING_R)]
_small = seg["highway"].isin(ALLEY_HW) & ~seg["is_expwy"]
seg["alley_stress"] = np.select([_small & (seg["xing_100m"] >= STRESS2), _small & (seg["xing_100m"] >= STRESS1)], [2, 1], 0)
_sc = pd.Series(np.nan, index=seg.index)
_thr = {}
for rg, cs in SCENIC.items():
    k = seg["region"] == rg
    _sc[k] = seg.loc[k, [c for c in cs if c in seg.columns]].max(axis=1)
    o = np.argsort(_sc[k].values); cum = np.cumsum(seg.loc[k, "length"].values[o]) / seg.loc[k, "length"].sum()
    _thr[rg] = float(_sc[k].values[o][np.searchsorted(cum, SCENIC_Q)])
seg["narrow_ok"] = ((seg["narrow_lv"] == 1) & (seg["road_w"] >= 4.0) & (seg["xing_100m"] <= OK_XING)
                    & (_sc >= seg["region"].map(_thr))).astype(float)
_L = seg["length"] / 1000
print(f"\n교차로 {len(_x):,}개 (연결 3개 이상) / 경치 상위 30% 기준 " + ", ".join(f"{k} {v:.2f}" for k, v in _thr.items()))
print("골목 스트레스 (km):\n" + _L.groupby([seg["region"], seg["alley_stress"]]).sum().round(0).unstack().to_string())
print("좁지만 좋은 길 (km): " + ", ".join(f"{rg} {_L[(seg['region'] == rg) & (seg['narrow_ok'] == 1)].sum():,.0f}"
                                     f" / 1단계 {_L[(seg['region'] == rg) & (seg['narrow_lv'] == 1)].sum():,.0f}" for rg in SCENIC))
# way 단위: 가장 긴 길이를 차지하는 값 (narrow_ok는 길이 절반 이상이면 1), xing_100m은 길이 가중 평균
_w = seg[["id", "length", "alley_stress", "narrow_ok", "xing_100m"]].copy()
_w["xl"] = _w["xing_100m"] * _w["length"]
_ws = _w.groupby(["id", "alley_stress"])["length"].sum().reset_index().sort_values("length").drop_duplicates("id", keep="last").set_index("id")["alley_stress"]
_wg = _w.groupby("id").agg(L=("length", "sum"), xl=("xl", "sum"), ok=("narrow_ok", lambda v: 0))
_wg["ok"] = (_w["narrow_ok"] * _w["length"]).groupby(_w["id"]).sum() / _wg["L"]
edg["xing_100m"] = edg["id"].map(_wg["xl"] / _wg["L"]).round(1)
edg["alley_stress"] = edg["id"].map(_ws).fillna(0).astype(int)
edg["narrow_ok"] = (edg["id"].map(_wg["ok"]).fillna(0) >= 0.5).astype(float)
seg = seg[[c for c in seg.columns if c != "geometry"] + ["geometry"]]
edg = edg[[c for c in edg.columns if c != "geometry"] + ["geometry"]]

# ---------- 6. 저장 ----------
seg.to_file(os.path.join(OUT, "total_segments.gpkg"), driver="GPKG")
edg.to_file(os.path.join(OUT, "total_edges.gpkg"), driver="GPKG")
nod.to_file(os.path.join(OUT, "total_nodes.gpkg"), driver="GPKG")
rst.to_csv(os.path.join(OUT, "total_restrictions.csv"), index=False, encoding="utf-8")
print(f"\n저장: total_data/")
print(f"  total_segments.gpkg  {len(seg):,}행 × {seg.shape[1]}열  (서울 {(seg['region']=='seoul').sum():,} / 동부 {(seg['region']=='gg_east').sum():,})")
print(f"  total_edges.gpkg     {len(edg):,}행  (서울 {(edg['region']=='seoul').sum():,} / 동부 {(edg['region']=='gg_east').sum():,})")
print(f"  total_nodes.gpkg     {len(nod):,}개" + (f"  ※ 좌표 없는 노드 {miss:,}개" if miss else ""))
print(f"  total_restrictions.csv {len(rst):,}건")
print(f"전체 {time.time()-T0:.0f}초")
