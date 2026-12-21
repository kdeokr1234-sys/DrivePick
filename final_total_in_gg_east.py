
import os, glob, time, shutil, tempfile, zipfile, tarfile
import numpy as np, pandas as pd, geopandas as gpd, rasterio, shapely
import osmium
from pyrosm import OSM
from scipy import ndimage
from pyproj import Transformer
from shapely.geometry import LineString
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.model_selection import StratifiedKFold, StratifiedGroupKFold, cross_val_score
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
# 서울은 GroupKFold였지만, 외곽은 양성 도로 수가 적어 한 fold에 양성이 0개가 되는 경우가 생김 (강변길 AUC nan)
#  → 도로 단위로 묶는 건 같고, fold마다 양성 비율만 맞추는 StratifiedGroupKFold 사용
GKF = lambda n: StratifiedGroupKFold(n, shuffle=True, random_state=42)

BASE = os.path.dirname(os.path.abspath(__file__))
PBF  = os.path.join(BASE, "south-korea-261104.osm.pbf")
RAW  = os.path.join(BASE, "gg_east", "raw")
DATA = os.path.join(BASE, "gg_east", "data"); os.makedirs(DATA, exist_ok=True)
OUT  = DATA
DEM_F = os.path.join(RAW, "_dem", "output_SRTMGL1.tif")
WC_F  = os.path.join(RAW, "ESA_WorldCover_10m_2021_v200_N36E126_Map.tif")
T_ALL = time.time()

# ---------- 1. 원자료 준비 (있으면 건너뜀) ----------
print("=== 원자료 준비 ===")
def zname(i):
    return i.filename if i.flag_bits & 0x800 else i.filename.encode("cp437").decode("cp949")

# 표준노드링크: 동부권 범위로 자른 링크
NL_BB = [127.10, 37.10, 127.90, 38.00]
NL_DIR = os.path.join(RAW, "_nodelink"); os.makedirs(NL_DIR, exist_ok=True)
if not os.path.exists(os.path.join(NL_DIR, "east_links.gpkg")):
    if not os.path.exists(os.path.join(NL_DIR, "MOCT_LINK.shp")):
        with zipfile.ZipFile(glob.glob(os.path.join(RAW, "*NODELINKDATA.zip"))[0]) as z:
            for i in z.infolist():
                with z.open(i) as a, open(os.path.join(NL_DIR, zname(i)), "wb") as b:
                    b.write(a.read())
    tr_ = Transformer.from_crs(4326, 5186, always_xy=True)
    x0, y0 = tr_.transform(NL_BB[0], NL_BB[1]); x1, y1 = tr_.transform(NL_BB[2], NL_BB[3])
    L_ = gpd.read_file(os.path.join(NL_DIR, "MOCT_LINK.shp"), bbox=(x0, y0, x1, y1), encoding="cp949")
    L_ = L_.set_crs(5186, allow_override=True)           # prj = ITRF2000 Central Belt 60 (= EPSG:5186)
    L_[["LINK_ID"]].to_csv(os.path.join(NL_DIR, "east_link_ids.csv"), index=False)
    L_.to_file(os.path.join(NL_DIR, "east_links.gpkg"), driver="GPKG")
print(f"  노드링크: {os.path.join(NL_DIR, 'east_links.gpkg')}")

# DEM (OpenTopography SRTM GL1 tar.gz)
if not os.path.exists(DEM_F):
    with tarfile.open(os.path.join(RAW, "gg_east_dem.gz"), "r:gz") as t_:
        t_.extractall(os.path.join(RAW, "_dem"), filter="data")
print(f"  DEM: {DEM_F}")

# 대상 시군: 양평은 도로망 연결용, 하남·광주는 서울→여주·양평 길이 끊기지 않게 (2026-12-05 추가)
SIGUNGU = ["남양주시", "구리시", "하남시", "광주시", "양평군", "가평군", "여주시"]
# 상가정보 → 대상 시군 카페 (캐시에 든 시군이 SIGUNGU와 다르면 다시 만듦 — 원칙 1)
ST_DIR = os.path.join(RAW, "_store"); os.makedirs(ST_DIR, exist_ok=True)
_cf = os.path.join(ST_DIR, "east_cafe.csv")
if not os.path.exists(_cf) or set(pd.read_csv(_cf, usecols=["시군구명"])["시군구명"]) != set(SIGUNGU):
    with zipfile.ZipFile(glob.glob(os.path.join(RAW, "소상공인시장진흥공단_상가(상권)정보_*.zip"))[0]) as z:
        gi = [i for i in z.infolist() if "경기" in zname(i)][0]
        with z.open(gi) as f_:
            st_ = pd.read_csv(f_, low_memory=False)
    e_ = st_[st_["시군구명"].isin(SIGUNGU)]
    e_[e_["상권업종소분류명"].str.contains("카페", na=False)].to_csv(
        os.path.join(ST_DIR, "east_cafe.csv"), index=False, encoding="utf-8-sig")
print(f"  카페: {os.path.join(ST_DIR, 'east_cafe.csv')}")

# ITS 5분 속도 zip → 동부권 링크 · 시간대별 평균 (압축 해제 없이 스트리밍, 처리된 날짜는 건너뜀)
#  확인된 원본 특성: 5분 슬롯 288개 중 196개만 존재(매시 10~40분 일부 누락) / 하루 종일 값 1~3개 링크 6.9% → 추정값으로 봄
SPD_DIR = os.path.join(RAW, "_speed"); os.makedirs(SPD_DIR, exist_ok=True)
_ids = set(pd.read_csv(os.path.join(NL_DIR, "east_link_ids.csv"))["LINK_ID"].astype("int64"))
for zp in sorted(glob.glob(os.path.join(RAW, "*_5Min.zip"))):
    day = os.path.basename(zp).split("_")[0]
    dst = os.path.join(SPD_DIR, f"{day}_hourly.csv")
    if os.path.exists(dst):
        continue
    parts = []
    with zipfile.ZipFile(zp) as z, z.open(z.infolist()[0]) as f_:
        for ch in pd.read_csv(f_, chunksize=2_000_000, encoding="utf-8-sig",
                              usecols=["CREATDE", "CREATHM", "LINKID", "PASNGSPED"],
                              dtype={"CREATDE": "int32", "CREATHM": "int16", "LINKID": "int64", "PASNGSPED": "float32"}):
            k = ch[ch["LINKID"].isin(_ids)]
            k = k.assign(hour=k["CREATHM"] // 100)
            parts.append(k.groupby(["CREATDE", "hour", "LINKID"])["PASNGSPED"].agg(["sum", "count"]))
    a_ = pd.concat(parts).groupby(level=[0, 1, 2]).sum()
    a_["spd"] = (a_["sum"] / a_["count"]).round(1)
    a_.rename(columns={"count": "n"})[["spd", "n"]].reset_index().rename(columns={"CREATDE": "date"}).to_csv(dst, index=False)
    print(f"  속도 {day} 처리")
print(f"  속도: {len(glob.glob(os.path.join(SPD_DIR, '*_hourly.csv')))}일치")


# ==================== 범위 · 도로망 · 노드 · 회전제한 · 수변 (서울 1·2·10장) ====================

CLIP_BUF = 3000          # 경계 밖 여유 (m) — 경로가 경계에서 끊기지 않게
CRS_M = 5186
WMIN_A = 20000           # 서울과 동일
BAD_WATER = ["wastewater", "basin", "pool", "watertank", "fountain", "now empty"]
KEEP_TAGS = ["width", "lanes", "surface", "maxspeed", "ref", "bridge", "tunnel", "motorroad", "access", "motor_vehicle", "service"]
t00 = time.time()

def fix_geom(g):
    g = g[g.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    bad = ~g.geometry.is_valid
    g.loc[bad, "geometry"] = g.loc[bad, "geometry"].buffer(0)
    return g[g.geometry.is_valid & ~g.geometry.is_empty]

# ---------- 2. 시군 경계 ----------
print("=== 시군 경계 ===")
osm_all = OSM(PBF, bounding_box=[126.9, 37.0, 128.0, 38.1])
bd = osm_all.get_boundaries(boundary_type="administrative")
bd = bd[(bd["admin_level"].astype(str) == "6") & bd["name"].isin(SIGUNGU)]
bd = fix_geom(bd).dissolve(by="name").reset_index()[["name", "geometry"]].to_crs(CRS_M)
miss = set(SIGUNGU) - set(bd["name"])
assert not miss, f"경계 없음: {miss}"
for r in bd.itertuples():
    print(f"  {r.name}: {r.geometry.area/1e6:,.0f} km²")
region = bd.union_all()
clip = gpd.GeoDataFrame({"name": ["clip"]}, geometry=[region.buffer(CLIP_BUF)], crs=CRS_M)
bd.to_file(os.path.join(OUT, "gg_region.gpkg"), layer="sigungu", driver="GPKG")
clip.to_file(os.path.join(OUT, "gg_region.gpkg"), layer="clip", driver="GPKG")
BB = list(clip.to_crs(4326).total_bounds)
print(f"  추출 범위(bbox) {np.round(BB, 3).tolist()}")

# ---------- 3. 도로망 (서울 1장과 동일 정리) ----------
print("\n=== 도로망 ===")
t0 = time.time()
osm = OSM(PBF, bounding_box=BB)
edges = osm.get_network(network_type="driving")
# OSM 일방통행 방향 오류 보정 (서울 ONEWAY_FIX와 같은 방식 — 로드뷰로 확인한 것만 넣을 것)
#  후보: REVIEW_NOTES.md '일방통행 방향 의심' / map_check.gpkg 의 oneway_suspect 레이어 (판정 = 확인 필요 8곳)
#  값: "-1" = 선 방향 반대로 일방통행, "no" = 양방향, "yes" = 선 방향대로
ONEWAY_FIX = {}
def fix_oneway(df):
    hit = df["id"].isin(ONEWAY_FIX)
    df.loc[hit, "oneway"] = df.loc[hit, "id"].map(ONEWAY_FIX)
    return int(hit.sum())
print(f"  일방통행 방향 보정 {fix_oneway(edges)}개 way")
edges = edges[edges.intersects(clip.to_crs(4326).geometry.iloc[0])]
print(f"  원본 {len(edges):,}개 ({time.time()-t0:.0f}초)")
edges["is_tunnel"] = edges["tunnel"].notna() & (edges["tunnel"].astype(str) != "no")
# 자동차전용: 서울은 trunk 전체(도시고속화도로)였지만 동부 trunk는 대부분 일반국도(경강로·조종로·설악로 등, 신호 있음)
#  → motorway·램프 + motorroad=yes 인 trunk만. 태그 없는 도시고속도로(강변북로 등)는 22장에서 노드링크 등급(101·102)으로 보완
def expwy_rule(df):
    mr = df["motorroad"].astype(str).str.lower().eq("yes") if "motorroad" in df.columns else False
    return df["highway"].isin(["motorway", "motorway_link", "trunk_link"]) | (df["highway"].eq("trunk") & mr)
edges["is_expwy"] = expwy_rule(edges)
edges = edges[edges.geom_type == "LineString"].reset_index(drop=True).to_crs(CRS_M)
edges["length"] = edges.geometry.length
edges["in_region"] = edges.intersects(region)       # 대상 시군 내부(학습·점수 대상) vs 여유 범위
for c in KEEP_TAGS:
    if c not in edges.columns:
        edges[c] = None
cols = ["id", "name", "highway", "oneway", "junction", "length", "is_tunnel", "is_expwy", "in_region"] + KEEP_TAGS + ["geometry"]
edges = edges[[c for c in cols if c in edges.columns]]
edges_sc = edges[edges["length"] > 10].reset_index(drop=True)      # 서울: 점수 계산은 10m 초과만
edges_sc.to_file(os.path.join(OUT, "gg_edges_base.gpkg"), driver="GPKG")
print(f"  점수용 way {len(edges_sc):,}개 (시군 내부 {edges_sc['in_region'].sum():,}) / "
      f"{edges_sc['length'].sum()/1000:,.0f} km")

# ---------- 4. 노드 · 분할 엣지 (서울 10장과 동일) ----------
print("\n=== 노드 · 분할 엣지 ===")
t0 = time.time()
nodes_g, edges_g = osm.get_network(network_type="driving", nodes=True)
fix_oneway(edges_g)                                  # 분할 엣지(경로 그래프)에도 같은 보정
edges_g = edges_g[edges_g["id"].isin(edges["id"])].to_crs(CRS_M)
edges_g["length"] = edges_g.geometry.length
edges_g = edges_g[edges_g["length"] > 0].reset_index(drop=True)
used = set(edges_g["u"]) | set(edges_g["v"])
nodes_out = nodes_g[nodes_g["id"].isin(used)][["id", "lon", "lat", "geometry"]]
nodes_out.to_file(os.path.join(OUT, "gg_nodes.gpkg"), driver="GPKG")
seg_cols = [c for c in ["id", "u", "v", "oneway", "highway", "junction", "name", "length"] + KEEP_TAGS + ["geometry"]
            if c in edges_g.columns]
edges_g[seg_cols].to_file(os.path.join(OUT, "gg_segments_base.gpkg"), driver="GPKG")
print(f"  노드 {len(nodes_out):,} / 분할 엣지 {len(edges_g):,} ({time.time()-t0:.0f}초)")

# ---------- 5. 회전 제한 (restrictions.csv 형식) ----------
print("\n=== 회전 제한 ===")
PBF_A = os.path.join(tempfile.gettempdir(), "gg_src.osm.pbf")   # libosmium 한글경로 회피
def _same(a, b):
    """같은 파일(하드링크)이거나 크기·수정시각이 같은 복사본인지"""
    try:
        if os.path.samefile(a, b):
            return True
    except OSError:
        return False
    sa, sb = os.stat(a), os.stat(b)
    return sa.st_size == sb.st_size and int(sa.st_mtime) == int(sb.st_mtime)
if os.path.exists(PBF_A) and not _same(PBF, PBF_A):     # PBF를 새로 받았으면 옛 링크·복사본 교체 (원칙 1)
    os.remove(PBF_A)
if not os.path.exists(PBF_A):
    try: os.link(PBF, PBF_A)
    except OSError: shutil.copy2(PBF, PBF_A)
ways = set(edges_g["id"].astype("int64"))
rows, skip = [], {"via=way": 0, "조건부": 0, "멤버 불완전": 0}
for r in osmium.FileProcessor(PBF_A, osmium.osm.RELATION).with_filter(osmium.filter.TagFilter(("type", "restriction"))):
    fr = [m.ref for m in r.members if m.role == "from" and m.type == "w"]
    to = [m.ref for m in r.members if m.role == "to" and m.type == "w"]
    vn = [m.ref for m in r.members if m.role == "via" and m.type == "n"]
    if not (set(fr) & ways or set(to) & ways):
        continue
    tags = {t.k: t.v for t in r.tags}
    k = tags.get("restriction") or tags.get("restriction:motorcar")
    if not k:
        skip["조건부"] += 1; continue
    if any(m.role == "via" and m.type == "w" for m in r.members):
        skip["via=way"] += 1; continue
    if not (fr and to and vn):
        skip["멤버 불완전"] += 1; continue
    rows.append((k.strip(), fr[0], vn[0], to[0]))
rst = pd.DataFrame(rows, columns=["kind", "from_way", "via_node", "to_way"]).drop_duplicates()
rst = rst[rst["kind"].str.startswith(("no_", "only_"))]
rst.to_csv(os.path.join(OUT, "restrictions_gg.csv"), index=False)
print(f"  {len(rst):,}건 저장 / 종류 {rst['kind'].value_counts().to_dict()} / 제외 {skip}")

# ---------- 6. 수변 (서울 2장과 동일 필터) ----------
print("\n=== 수변 ===")
water = osm.get_data_by_custom_criteria(
    custom_filter={"natural": ["water"], "waterway": ["river", "riverbank"]},
    filter_type="keep", keep_nodes=False, keep_ways=True, keep_relations=True).to_crs(CRS_M)
water = fix_geom(water)
if "water" in water.columns:
    water = water[~water["water"].isin(BAD_WATER)]
water["area"] = water.geometry.area
water = water[water["area"] >= WMIN_A].reset_index(drop=True)
if "name" not in water.columns:
    water["name"] = (water["tags"].apply(lambda t: (t or {}).get("name") if isinstance(t, dict) else None)
                     if "tags" in water.columns else None)
wcols = [c for c in ["name", "natural", "water", "waterway", "area", "geometry"] if c in water.columns]
water[wcols].to_file(os.path.join(OUT, "gg_water.gpkg"), driver="GPKG")
print(f"  {len(water)}개 / 큰 수면 상위:", water.nlargest(8, "area")[["name", "area"]]
      .assign(area=lambda d: (d["area"]/1e6).round(1)).values.tolist())

print(f"\n완료 ({(time.time()-t00)/60:.1f}분)")


# ==================== 노드링크 매칭 · 속도 지표 (서울 5-2장) ====================
STEP, MAXD, MIN_COV = 20, 15, 0.5
WEEKEND = {"20261128", "20261129"}
DAY_H = range(10, 18)              # 서울 DAY = ~10시 ~ ~18시
JAM_KPH = 15                       # 서울과 동일
t00 = time.time()

def local_angle(lines, pts, d=5.0):
    """선 위에서 점에 가장 가까운 위치의 진행 방향(도)"""
    s = shapely.line_locate_point(lines, pts)
    L = shapely.length(lines)
    a = shapely.line_interpolate_point(lines, np.clip(s - d, 0, L))
    b = shapely.line_interpolate_point(lines, np.clip(s + d, 0, L))
    return np.degrees(np.arctan2(shapely.get_y(b) - shapely.get_y(a), shapely.get_x(b) - shapely.get_x(a)))

# ---------- 7. 데이터 ----------
E = gpd.read_file(os.path.join(DATA, "gg_edges_base.gpkg"))
NL = gpd.read_file(os.path.join(RAW, "_nodelink", "east_links.gpkg")).to_crs(E.crs).reset_index(drop=True)
NL["LINK_ID"] = NL["LINK_ID"].astype("int64")
NL["rank"] = NL["ROAD_RANK"].astype(int)
NL["max_spd"] = pd.to_numeric(NL["MAX_SPD"], errors="coerce")
NL["lanes"] = pd.to_numeric(NL["LANES"], errors="coerce")
print(f"OSM way {len(E):,} / 노드링크 {len(NL):,}")

# ---------- 8. 점 샘플 ----------
gi, gx = [], []
for i, g in enumerate(E.geometry.values):
    n = max(int(g.length // STEP), 1)
    gi += [i] * (n + 1)
    gx += [g.interpolate(k / n, normalized=True) for k in range(n + 1)]
P = gpd.GeoDataFrame({"w": gi}, geometry=gx, crs=E.crs)
P["ang"] = local_angle(E.geometry.values[P["w"].values], P.geometry.values)
P_ROAD = P                         # 19장(도로폭)에서 다시 씀 — 16장이 P를 덮어씀
print(f"샘플 점 {len(P):,}")

# ---------- 9. 최근접 링크 + 방향·등급 조건 ----------
cand = gpd.sjoin(P, gpd.GeoDataFrame({"k": NL.index}, geometry=NL.geometry.buffer(MAXD).values, crs=E.crs),
                 predicate="within").drop(columns="index_right")
cand["dist"] = shapely.distance(cand.geometry.values, NL.geometry.values[cand["k"].values])
cand["lang"] = local_angle(NL.geometry.values[cand["k"].values], cand.geometry.values)
cand["dd"] = np.abs((cand["ang"] - cand["lang"] + 180) % 360 - 180)
cand = cand[(cand["dd"] <= 30) | (cand["dd"] >= 150)]
hw = E["highway"].values[cand["w"].values]
rk = NL["rank"].values[cand["k"].values]
expwy = np.isin(hw, ["motorway", "motorway_link", "trunk", "trunk_link"])
ok = np.where(expwy, np.isin(rk, [101, 102, 103]), ~np.isin(rk, [101, 102]))
cand = cand[ok]
# 같은 점에서 정방향·역방향 각각 가장 가까운 링크 1개씩 (양방향 도로는 두 방향 링크 모두 붙음)
cand["dirn"] = np.where(cand["dd"] <= 30, "f", "b")
cand["pt"] = cand.index
best = cand.sort_values("dist").groupby(["pt", "dirn"]).head(1)
print(f"매칭 점-링크 쌍 {len(best):,} ({time.time()-t00:.0f}초)")

# ---------- 10. way별 노드링크 속성 ----------
cov = best.groupby("w")["pt"].nunique().reindex(range(len(E)), fill_value=0) / P.groupby("w").size()
best = best.join(NL[["LINK_ID", "rank", "max_spd", "lanes"]], on="k")
agg = best.groupby("w").agg(max_spd=("max_spd", "median"), nl_rank=("rank", lambda s: s.mode().iloc[0]),
                            nl_lanes=("lanes", "median"), n_links=("LINK_ID", "nunique"))
W = pd.DataFrame({"id": E["id"].values, "nl_cov": cov.values.round(2)}).join(agg)
W.loc[W["nl_cov"] < MIN_COV, ["max_spd", "nl_rank", "nl_lanes"]] = np.nan

# ---------- 11. ITS 속도 → 링크별 지표 (서울 5-2장 정의) ----------
parts = []
for f in sorted(glob.glob(os.path.join(RAW, "_speed", "*_hourly.csv"))):
    d = pd.read_csv(f); d["wk"] = os.path.basename(f)[:8] in WEEKEND; parts.append(d)
S = pd.concat(parts, ignore_index=True)
flat = S.groupby("LINKID")["spd"].nunique() <= 3                    # 하루 종일 값이 거의 안 변함 → 추정값으로 봄
S = S[~S["LINKID"].isin(flat[flat].index)]
wk = S[S["wk"] & S["hour"].isin(DAY_H)].groupby("LINKID")["spd"].mean()
var = S[~S["wk"]].groupby(["LINKID", "hour"])["spd"].mean().groupby("LINKID").std()
jam = (S["spd"] < JAM_KPH).groupby(S["LINKID"]).mean()
LS = pd.DataFrame({"spd_wk": wk, "spd_var": var, "jam": jam})
print(f"속도 지표 링크 {len(LS):,} (추정값 의심 제외 {flat.sum():,})")

bl = best[["w", "LINK_ID"]].drop_duplicates().join(LS, on="LINK_ID").dropna(subset=["spd_wk"])
sp = bl.groupby("w")[["spd_wk", "spd_var", "jam"]].mean()
W = W.join(sp)
W["has_spd"] = W["spd_wk"].notna() & (W["nl_cov"] >= MIN_COV)
W.loc[~W["has_spd"], ["spd_wk", "spd_var", "jam"]] = np.nan
W.drop(columns=[]).to_csv(os.path.join(DATA, "gg_way_nodelink.csv"), index=False)
print(f"저장: gg_way_nodelink.csv ({len(W):,}행, {(time.time()-t00)/60:.1f}분)")


# ==================== 도로별 변수 (서울 4·5·6장) ====================
CRS_M = 5186
STEP = 20                 # 서울과 동일 (굴곡 리샘플·경사 샘플 간격)
GRADE_STEP, GRADE_FLOOR = 20, 0.03
BUF = 150                 # 서울 녹지 버퍼
WMAX = 500                # 서울 수변 최대거리
RIVER_D, RIVER_MIN_A = 300, 200_000     # 강변: 0.2km² 이상 수면에서 300m 이내
VALLEY_OFF = [100, 200, 300, 400, 500]  # 좌우 고도 비교 거리 (m)
FOREST_OFF = [50, 100, 150, 200, 250, 300]
CAFE_MAX = 500            # 서울 문화시설 거리감쇠 방식, 반경만 500m
CAFE_URBAN = 0.3          # 카페 주변 300m 시가지 비율이 이보다 크면 '도심 카페'로 보고 제외
t00 = time.time()
to4326 = Transformer.from_crs(CRS_M, 4326, always_xy=True)

# ---------- 12. 공통 함수 (서울 코드 그대로) ----------
def to_score(s):
    out = pd.Series(0.0, index=s.index)
    nz = s > 0
    if nz.any():
        out[nz] = s[nz].rank(pct=True)
    return out

def resample(line, step=STEP):
    n = max(int(line.length // step), 2)
    return LineString([line.interpolate(i / n, normalized=True) for i in range(n + 1)])

def curvature(geom):
    if geom is None or geom.is_empty or geom.geom_type != "LineString" or geom.length < 10:
        return 0.0
    xy = np.array(resample(geom).coords)
    if len(xy) < 3:
        return 0.0
    d = np.diff(xy, axis=0)
    ang = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
    return float(np.sum(np.abs(np.diff(ang))) / geom.length)

class Raster:
    """WGS84 래스터를 5186 좌표로 샘플링"""
    def __init__(self, path, smooth=None, window_bb=None):
        with rasterio.open(path) as s:
            if window_bb is not None:
                win = rasterio.windows.from_bounds(*window_bb, transform=s.transform).round_offsets().round_lengths()
                self.Z = s.read(1, window=win); self.inv = ~s.window_transform(win)
            else:
                self.Z = s.read(1); self.inv = ~s.transform
            self.nodata = s.nodata
        if smooth:
            self.Z = smooth(self.Z)
    def at(self, x, y, order=1):
        lon, lat = to4326.transform(np.asarray(x), np.asarray(y))
        col, row = self.inv * (lon, lat)
        if order == 0:
            r = np.clip(np.floor(row).astype(int), 0, self.Z.shape[0] - 1)
            c = np.clip(np.floor(col).astype(int), 0, self.Z.shape[1] - 1)
            return self.Z[r, c]
        return ndimage.map_coordinates(self.Z, [row - 0.5, col - 0.5], order=1, mode="nearest")

# ---------- 13. 도로 ----------
E = gpd.read_file(os.path.join(DATA, "gg_edges_base.gpkg"))
E = E.merge(pd.read_csv(os.path.join(DATA, "gg_way_nodelink.csv")), on="id", how="left")
E["is_tunnel"] = E["is_tunnel"].astype(bool)
is_bridge = E["bridge"].notna() & (E["bridge"].astype(str) != "no")
print(f"도로 {len(E):,}개")

# 20m 간격 점 + 진행 방향 (way 번호 i)
pi, px, py, pa = [], [], [], []
for i, g in enumerate(E.geometry.values):
    n = max(int(g.length // GRADE_STEP), 1)
    ds = np.linspace(0, g.length, n + 1)
    p = shapely.line_interpolate_point(g, ds)
    q = shapely.line_interpolate_point(g, np.clip(ds + 5, 0, g.length))
    r = shapely.line_interpolate_point(g, np.clip(ds - 5, 0, g.length))
    pi.append(np.full(n + 1, i)); px.append(shapely.get_x(p)); py.append(shapely.get_y(p))
    pa.append(np.arctan2(shapely.get_y(q) - shapely.get_y(r), shapely.get_x(q) - shapely.get_x(r)))
pi, px, py, pa = map(np.concatenate, (pi, px, py, pa))
print(f"샘플 점 {len(pi):,} ({time.time()-t00:.0f}초)")

# ---------- 14. 경사 (서울 4장 그대로) ----------
def seoul_dem_smooth(Z):
    Z = Z.astype(float); Z[(Z < 0) | (Z > 2000)] = np.nan
    Z = Z[tuple(ndimage.distance_transform_edt(np.isnan(Z), return_distances=False, return_indices=True))]
    return ndimage.gaussian_filter(ndimage.median_filter(Z, size=9), 1)
dem_g = Raster(DEM_F, smooth=seoul_dem_smooth)
zp = dem_g.at(px, py)
prof = pd.DataFrame({"i": pi, "z": zp})
dz = prof["z"].diff().abs(); dz[prof["i"].ne(prof["i"].shift())] = 0.0
climb = dz.groupby(prof["i"]).sum().reindex(range(len(E)), fill_value=0).values
E["grade"] = (climb / E["length"].values - GRADE_FLOOR).clip(0, 0.20)
E.loc[E["is_tunnel"] | is_bridge, "grade"] = 0.0
print(f"경사: 평균 {E['grade'].mean()*100:.2f}% / 0 아닌 비율 {(E['grade']>0).mean()*100:.0f}%")

# ---------- 15. 계곡도 · 양옆 숲 · 녹지 (좌우 수직 방향 샘플) ----------
def light(Z):
    Z = Z.astype(float); Z[(Z < -50) | (Z > 2000)] = np.nan
    Z = Z[tuple(ndimage.distance_transform_edt(np.isnan(Z), return_distances=False, return_indices=True))]
    return ndimage.gaussian_filter(Z, 1)
dem = Raster(DEM_F, smooth=light)
bb = list(gpd.GeoSeries(E.geometry.values, crs=CRS_M).to_crs(4326).total_bounds + np.array([-.01, -.01, .01, .01]))
wc = Raster(WC_F, window_bb=bb)
z0 = dem.at(px, py)
nx_, ny_ = np.cos(pa + np.pi / 2), np.sin(pa + np.pi / 2)
side = {}
for sgn, nm in [(1, "L"), (-1, "R")]:
    rise = np.mean([dem.at(px + sgn * d * nx_, py + sgn * d * ny_) - z0 for d in VALLEY_OFF], axis=0)
    tree = np.mean([wc.at(px + sgn * d * nx_, py + sgn * d * ny_, order=0) == 10 for d in FOREST_OFF], axis=0)
    lc = [wc.at(px + sgn * d * nx_, py + sgn * d * ny_, order=0) for d in [25, 50, 75, 100, 125, 150]]
    gr = np.mean([np.isin(v, [10, 30]) for v in lc], axis=0)
    ub = np.mean([v == 50 for v in lc], axis=0)
    side[nm] = (np.clip(rise, 0, None), tree, gr, ub)
pt = pd.DataFrame({"i": pi,
                   "valley": np.minimum(side["L"][0], side["R"][0]),
                   "forest2": np.minimum(side["L"][1], side["R"][1]),
                   "green": (side["L"][2] + side["R"][2]) / 2,
                   "urban": (side["L"][3] + side["R"][3]) / 2})       # 도로 150m 안 시가지 비율 (신도시 구분용)
agg = pt.groupby("i")[["valley", "forest2", "green", "urban"]].mean().reindex(range(len(E)), fill_value=0)
for c in agg.columns:
    E[c] = agg[c].values
# 다리: DEM이 다리 아래 바닥 높이를 읽어서 양옆이 높게 나옴 (경사와 같은 문제, 원칙 8)
#  → 다리는 양 끝에 붙은 일반 구간의 계곡도 평균을 물려받음 (연속 다리는 몇 번 반복해서 전파)
ends = gpd.GeoDataFrame({"w": np.repeat(np.arange(len(E)), 2)}, crs=CRS_M,
                        geometry=np.ravel(np.column_stack([shapely.get_point(E.geometry.values, 0),
                                                           shapely.get_point(E.geometry.values, -1)])))
touch = gpd.sjoin(ends, gpd.GeoDataFrame({"n": np.arange(len(E))}, geometry=E.geometry.buffer(1).values, crs=CRS_M),
                  predicate="within")
touch = touch[touch["w"] != touch["n"]][["w", "n"]].drop_duplicates()
done = ~is_bridge.values
val = E["valley"].values.copy()
for _ in range(5):
    t_ = touch[~done[touch["w"].values] & done[touch["n"].values]]
    if t_.empty:
        break
    m_ = pd.Series(val[t_["n"].values]).groupby(t_["w"].values).mean()
    val[m_.index.values] = m_.values
    done[m_.index.values] = True
val[~done] = 0.0                                   # 일반 구간과 안 닿는 다리
print(f"다리 {is_bridge.sum():,}개 계곡도 보정: 평균 {E.loc[is_bridge, 'valley'].mean():.1f}m → {val[is_bridge.values].mean():.1f}m "
      f"(이웃 없음 {(~done).sum()}개 → 0)")
E["valley"] = val
print(f"계곡도 평균 {E['valley'].mean():.1f}m (상위10% {E['valley'].quantile(.9):.0f}m) / "
      f"양옆숲 평균 {E['forest2'].mean():.2f} / 녹지 평균 {E['green'].mean():.2f} ({time.time()-t00:.0f}초)")

# ---------- 16. 수변 (서울 정의) · 강변 연속성 (신규) ----------
water = gpd.read_file(os.path.join(DATA, "gg_water.gpkg"))
nr = gpd.sjoin_nearest(E[["geometry"]], water[["geometry"]], max_distance=WMAX, distance_col="dw")
dw = nr.groupby(nr.index)["dw"].min()
E["water"] = ((1 - dw / WMAX).reindex(E.index).fillna(0).clip(0, 1)) ** 2
big = water[water["area"] >= RIVER_MIN_A]
P = gpd.GeoDataFrame({"i": pi}, geometry=shapely.points(px, py), crs=CRS_M)
hit = gpd.sjoin_nearest(P, big[["geometry"]], max_distance=RIVER_D, distance_col="d")
hit = hit.groupby(level=0)["d"].min()
# 강까지 거리를 연속값으로 (예전: 300m 안 점 비율 → 강 옆 도로가 전부 1.0으로 뭉침, 원칙 4)
P["near"] = (1 - hit.reindex(P.index) / RIVER_D).clip(0, 1).fillna(0)
E["river"] = P.groupby("i")["near"].mean().reindex(range(len(E)), fill_value=0).values
print(f"수변: 큰 수면 {len(big)}개 / 강변 비율>0.5 도로 {(E['river']>0.5).sum():,}개 "
      f"({E.loc[E['river']>0.5,'length'].sum()/1000:.0f}km)")

# ---------- 17. 굴곡 (서울 그대로) ----------
E["curve"] = [curvature(g) for g in E.geometry.values]

# ---------- 18. 외곽 카페 ----------
c = pd.read_csv(os.path.join(RAW, "_store", "east_cafe.csv"))
c = c[(c["상권업종소분류명"] == "카페") & (c["표준산업분류명"] != "독서실 운영업")]
cg = gpd.GeoDataFrame(c[["상호명", "시군구명", "도로명주소"]],
                      geometry=gpd.points_from_xy(c["경도"], c["위도"]), crs=4326).to_crs(CRS_M)
cx, cy = cg.geometry.x.values, cg.geometry.y.values
ring = [(dx, dy) for dx in range(-300, 301, 100) for dy in range(-300, 301, 100) if dx * dx + dy * dy <= 300 ** 2]
cg["urban"] = np.mean([wc.at(cx + dx, cy + dy, order=0) == 50 for dx, dy in ring], axis=0)
cg["remote"] = cg["urban"] <= CAFE_URBAN
cg.to_file(os.path.join(DATA, "gg_cafes.gpkg"), driver="GPKG")
rc = cg[cg["remote"]]
nc = gpd.sjoin_nearest(E[["geometry"]], rc[["geometry"]], max_distance=CAFE_MAX, distance_col="dc")
dc = nc.groupby(nc.index)["dc"].min()
E["cafe"] = ((1 - dc / CAFE_MAX).reindex(E.index).fillna(0).clip(0, 1)) ** 2
print(f"카페 {len(cg):,} 중 외곽 {len(rc):,} / 시군별 외곽 {rc['시군구명'].value_counts().to_dict()}")

# ---------- 19. 도로폭 · 좁은 길 (국토지리정보원 연속수치지형도 도로중심선) ----------
# 원자료: V-World "도로중심선" SHP zip 8개 (전국, 파일마다 200만 개씩 나뉨 — 지역별 아님). 칸 정의는
#   raw/연속수치지형도_데이터_설명서.pdf p13: RVWD 도로폭(m) · RDLN 차로수 · PVQT 포장(RDQ005 비포장)
# 처음 한 번만 동부 범위로 잘라 data/ngii_centerline.gpkg 로 저장 (약 30초)
WIDTH_HARD = 4.0    # 이 폭 미만 또는 비포장 → 좁은 길 2단계 (승용차 한 대도 빠듯, 건축법 도로 최소 폭 4m)
WIDTH_SOFT = 6.0    # 4~6m → 1단계 (왕복 2차로 = 6m 이상만 정상 통행, 사용자 확정. 6.0m 정확히는 정상)
NG_CACHE = os.path.join(DATA, "ngii_centerline.gpkg")
if not os.path.exists(NG_CACHE):
    import pyogrio
    _bb = tuple(E.to_crs(5179).total_bounds + [-200, -200, 200, 200])
    _parts = []
    for z in sorted(glob.glob(os.path.join(RAW, "**", "(연속수치지형도)도로중심선_*.zip"), recursive=True)):
        n = os.path.basename(z).rsplit("_", 1)[-1][:3]
        _parts.append(pyogrio.read_dataframe(f"/vsizip/{z}/N3L_A0020000_{n}.shp", encoding="cp949", bbox=_bb))
    assert _parts, "도로중심선 zip 없음 — V-World 연속수치지형도 도로중심선 8개를 gg_east/raw 아래에 두세요"
    pd.concat(_parts, ignore_index=True).drop_duplicates("UFID").to_crs(E.crs).to_file(NG_CACHE, driver="GPKG")
NG = gpd.read_file(NG_CACHE, columns=["RVWD", "RDLN", "PVQT"]).reset_index(drop=True)
# road_w = 도로폭(m). OSM width 태그 컬럼과 이름이 겹치지 않게 따로 둠
# 8장 샘플 점(P_ROAD, 20m 간격)마다 12m 안 가장 가까운 중심선, 방향 30° 안만 → way별 중앙값
_j = gpd.sjoin_nearest(P_ROAD[["w", "ang", "geometry"]], NG, max_distance=12, distance_col="_d")
_j = _j[~_j.index.duplicated()]
_dd = np.abs((_j["ang"] - local_angle(NG.geometry.values[_j["index_right"].values], _j.geometry.values) + 180) % 360 - 180)
_j = _j[(_dd <= 30) | (_dd >= 150)]
_w = _j.groupby("w").agg(road_w=("RVWD", "median"), ng_lanes=("RDLN", "median"),
                         unpaved=("PVQT", lambda s: (s == "RDQ005").mean()), _n=("RVWD", "size"))
_w["ng_cov"] = _w["_n"] / P_ROAD.groupby("w").size().reindex(_w.index)
_w.loc[_w["ng_cov"] < 0.5, ["road_w", "ng_lanes", "unpaved"]] = np.nan      # 절반 넘게 안 붙으면 값 없음
_w.index = E.index[_w.index]
E[["road_w", "ng_lanes", "unpaved"]] = _w[["road_w", "ng_lanes", "unpaved"]].reindex(E.index)
# 비포장 표시 정리 (2026-12-06 사용자 확정): 도로중심선이 개통 전(공사 중) 상태라 새 고속도로·램프 약 50km가 "비포장"으로 찍힘
#   (수도권제2순환고속도로 폭 12~28m인데 비포장 → 4m 미만 골목 취급). 다른 자료와 규칙으로 정리 —
#   ㄱ. 큰 도로(motorway·trunk·primary·secondary, 램프 포함)나 자동차전용은 비포장 표시 무시
#   ㄴ. OSM surface가 포장(asphalt·concrete 등)이면 비포장 표시 무시 (작은 길 37km 중 대부분 unclassified)
BIG_HW = ["motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link"]
PAVED = ["asphalt", "concrete", "paved", "concrete:plates", "concrete:lanes", "paving_stones", "sett", "chipseal", "metal"]
_expwy19 = E["is_expwy"].astype(bool) | (E["highway"].isin(["trunk", "trunk_link"]) & E["nl_rank"].isin([101, 102]))
_paved = E["highway"].isin(BIG_HW) | _expwy19 | E["surface"].isin(PAVED)
print(f"  비포장 표시 무시: 큰 도로·자동차전용 {E.loc[_paved & ~E['surface'].isin(PAVED) & (E['unpaved'] > 0.5), 'length'].sum()/1000:.0f}km"
      f" / OSM 포장 {E.loc[E['surface'].isin(PAVED) & (E['unpaved'] > 0.5), 'length'].sum()/1000:.0f}km")
E.loc[_paved & E["unpaved"].notna(), "unpaved"] = 0.0
# 좁은 길 단계: 2 = 폭 4m 미만 또는 비포장 (강한 페널티), 1 = 4~6m (약한 페널티), 0 = 6m 이상
# 폭이 안 붙은 길(시군 안 약 5%, 신규 단지 길 등)은 예전 임시 규칙(작은 등급 + 노드링크 없음)이면 1단계로 둠
MINOR = ["residential", "unclassified", "living_street", "service", "road", "track"]
_old = (E["nl_cov"].fillna(0) < 0.5) & E["highway"].isin(MINOR)
E["narrow_lv"] = np.select([(E["road_w"] < WIDTH_HARD) | (E["unpaved"] > 0.5), E["road_w"] < WIDTH_SOFT,
                            E["road_w"].isna() & _old], [2, 1, 1], 0).astype(int)
# 차로 정보와 어긋나면 중간(1단계)으로 — 양방향 도로만 (노드링크 LANES는 편도라 1 = 왕복 2차로)
#   ㄱ. 노드링크 왕복 2차로 이상 또는 OSM lanes≥2 인데 폭 4m 미만 (65곳 33km) → 2단계 대신 1단계
#   ㄴ. OSM lanes=1 인데 폭 6m 이상 (39곳 23km) → 0 대신 1단계
_two = ~E["oneway"].astype(str).str.lower().isin(["yes", "-1", "true", "1"])
_ol = pd.to_numeric(E["lanes"], errors="coerce")
_fixA = _two & ((E["nl_lanes"] >= 1) | (_ol >= 2)) & (E["road_w"] < WIDTH_HARD) & ~(E["unpaved"] > 0.5)
_fixB = _two & (_ol == 1) & (E["road_w"] >= WIDTH_SOFT)
E.loc[_fixA | _fixB, "narrow_lv"] = 1
print(f"  차로 정보와 어긋나 1단계로 조정: 2차로인데 4m 미만 {_fixA.sum()}개 / 1차로인데 6m 이상 {_fixB.sum()}개")
# 고속도로·램프·자동차전용은 좁은 길에서 뺌 (2026-12-06): 골목이 아니고, 중앙분리 도로·램프는 폭이 한쪽 차로나
#   옆 작은 길 값으로 잘못 붙기도 함 (중부내륙고속도로 3.2m 등)
_nx = E["highway"].isin(["motorway", "motorway_link", "trunk_link"]) | _expwy19
print(f"  고속도로·램프·자동차전용 좁은 길 해제 {E.loc[_nx & (E['narrow_lv'] > 0), 'length'].sum()/1000:.0f}km")
E.loc[_nx, "narrow_lv"] = 0
E["narrow_tmp"] = E["narrow_lv"] == 2          # 기존 참/거짓 `narrow` 컬럼 = 2단계만 (경로 코드 호환)
_r = E[E["in_region"]]
print(f"도로폭 붙음 {_r['road_w'].notna().mean()*100:.1f}% (way 기준) / 좁은 길 2단계 {_r.loc[_r['narrow_lv'] == 2, 'length'].sum()/1000:,.0f}km"
      f" · 1단계 {_r.loc[_r['narrow_lv'] == 1, 'length'].sum()/1000:,.0f}km / 시군 내부 {_r['length'].sum()/1000:,.0f}km")

# ---------- 20. 가로수 꽃·단풍 노선 ----------
t = pd.read_csv(os.path.join(RAW, "경기도_도로대장전산화시스템_가로수.csv"), encoding="cp949")
FL = "벚|단풍|은행|메타|이팝"
t["fl"] = t["종류"].astype(str).str.contains(FL) | t["비고"].astype(str).str.contains(FL)
routes = set(t[t["fl"]].groupby("노선번호")["수량"].sum().loc[lambda s: s >= 100].index.astype(str))
E["flower"] = [any(r.strip() in routes for r in str(v).split(";")) if isinstance(v, str) else False
               for v in E["ref"]]
E.loc[E["highway"].isin(MINOR + ["motorway", "motorway_link"]), "flower"] = False

# ---------- 21. 터널 0점 · 정규화 (서울 6장) ----------
for c_ in ["green", "water", "river", "valley", "forest2", "cafe"]:
    E.loc[E["is_tunnel"], c_] = 0.0
for c_ in ["green", "water", "river", "valley", "forest2", "curve", "grade", "cafe", "urban"]:
    E[c_ + "_s"] = to_score(E[c_])
E["rural_s"] = 1 - E["urban_s"]
E["straight_s"] = np.where(E["curve"] > 0, 1 - E["curve_s"], 1.0)
# 소통: 서울은 정체 비율(jam) 순위였지만, 시골길은 15km/h 아래로 막히는 일이 거의 없어 jam=0 동점이 68% (원칙 4)
#  → 주말 낮 속도 ÷ 제한속도 순위로 (제한속도는 매칭된 링크면 100% 있음)
E["flow"] = E["spd_wk"] / E["max_spd"].where(E["max_spd"] > 0)
for src, dst, inv in [("flow", "smooth_s", False), ("spd_var", "stable_s", True), ("spd_wk", "spd_wk_s", False)]:
    v = pd.Series(0.5, index=E.index)
    sub = E.loc[E["has_spd"].fillna(False).astype(bool), src].dropna().rank(pct=True)
    v[sub.index] = (1 - sub) if inv else sub
    E[dst] = v
E["maxspd_s"] = to_score(E["max_spd"].fillna(0))
E["has_spd"] = E["has_spd"].fillna(False).astype(bool)

E.to_file(os.path.join(DATA, "gg_edges_feat.gpkg"), driver="GPKG")
print(f"\n저장: gg_edges_feat.gpkg ({len(E):,}행 × {E.shape[1]}열, {(time.time()-t00)/60:.1f}분)")


# ==================== 라벨 · 모델 · 점수 · 분할 엣지 · 저장 (서울 7·8·9·10-2·11장) ====================
HW_RANK = {"residential": 1, "living_street": 1, "unclassified": 1,
           "tertiary": 2, "tertiary_link": 2, "secondary": 3, "secondary_link": 3,
           "primary": 4, "primary_link": 4,
           "trunk": 5, "trunk_link": 5, "motorway": 5, "motorway_link": 5}
# 실측 없는 구간 속도: 제한속도 × 등급별 비율 → 없으면 등급별 기본값. 둘 다 시군 안 실측 중앙값으로 정함 (원칙 9, 24장)
#  서울 DEFAULT_KPH(20~24)는 도심값이라 안 씀. 아래는 실측이 없는 등급에만 쓰는 예비값
DEFAULT_KPH = {1: 25, 2: 35, 3: 45, 4: 50, 5: 70}

# ---------- 22. 라벨 (사용자 확정 2026-12-05) ----------
ROAD_TYPES = {
    # 경강로 제외 (2026-12-05): 시군 내 30km 대부분이 시내·내륙 구간이라 자기 강변 점수 0.07 → 라벨 잡음
    # 양근로 제외 (2026-12-05 사용자 결정): 자기 강변 점수 0.14, 길이 55%가 강에서 300m 밖
    "강변길":  ["북한강로", "다산로", "북한강변로", "금사로", "장흥로"],
    # 유명로는 자기 점수 0.41로 낮지만 유지 (2026-12-05 사용자 결정)
    "계곡숲길": ["용추로", "백둔로", "명지산로", "화악산로", "벗고갯길", "중미산로", "유명로", "주어로"],
}
# 라벨에서 뺐지만 일부는 강을 따라가서 음성으로 쓰면 잡음 → 학습에서만 뺌 (점수는 매김)
LABEL_SKIP = {"양근로": "강변길(제외)"}
FEAT_SET = {
    # 소통(smooth_s) 제외 (2026-12-05): 빼면 도로별 AUC +0.007, 계수 −0.05로 기여 없음. 양성 거르기도 필요 없어짐 (74 → 83)
    "강변길":  ["river_s", "water_s", "rural_s", "curve_s"],
    # 소통(smooth_s) 제외: 쓰면 양성도 속도 있는 구간만 남겨야 하는데(23장), 벗고갯길 0%·용추로 9%라 핵심 라벨이 빠짐
    "계곡숲길": ["valley_s", "forest2_s", "curve_s", "grade_s"],
}
t00 = time.time()
edges = gpd.read_file(os.path.join(DATA, "gg_edges_feat.gpkg"))
edges["road_name"] = edges["name"].fillna("")
edges["road_rank"] = edges["highway"].map(HW_RANK).fillna(1).astype(int)
edges["is_expwy"] = edges["is_expwy"].astype(bool); edges["is_tunnel"] = edges["is_tunnel"].astype(bool)
# motorroad 태그가 없는 도시고속도로(강변북로·북부간선로 등)는 노드링크 등급 101(고속국도)·102(도시고속도로)로 보완
_add = edges["highway"].isin(["trunk", "trunk_link"]) & edges["nl_rank"].isin([101, 102]) & ~edges["is_expwy"]
edges.loc[_add, "is_expwy"] = True
_t = edges[edges["highway"].eq("trunk") & edges["in_region"]]
print(f"trunk {_t['length'].sum()/1000:.0f}km 중 자동차전용 {_t.loc[_t['is_expwy'], 'length'].sum()/1000:.0f}km "
      f"(노드링크 등급 보완 {_add.sum()}개) / 일반국도로 학습·점수 대상 {_t.loc[~_t['is_expwy'], 'length'].sum()/1000:.0f}km")
edges["has_spd"] = edges["has_spd"].astype(bool)
# 학습·점수는 대상 시군 안쪽만 (여유 범위 도로는 경로용으로만 둠)
name2type = {r: t for t, rs in ROAD_TYPES.items() for r in rs}
edges["rtype"] = np.where(edges["in_region"], edges["road_name"].map(name2type).fillna(""), "")
_skip = edges["in_region"] & edges["road_name"].isin(LABEL_SKIP)
edges.loc[_skip, "rtype"] = edges.loc[_skip, "road_name"].map(LABEL_SKIP)
# 강변길은 강변 구간만 양성 (2026-12-05): 경강로 등은 도로명 일부만 강을 따라감.
# 기준은 느슨하게 — 큰 수면 300m 안에 한 점이라도 있으면(river > 0) 강변. 나머지는 양성도 음성도 아닌 "(제외)".
# 주의: 모델 변수(river_s)로 양성을 거르므로 AUC가 도로명 전체 라벨 때보다 높게 나옴 (0.83 → 0.90, 직접 비교 불가)
_inland = (edges["rtype"] == "강변길") & ~(edges["river"] > 0)
edges.loc[_inland, "rtype"] = "강변길(제외)"
print(f"강변길 라벨 중 강변 아닌 구간 {_inland.sum()}개 ({edges.loc[_inland, 'length'].sum()/1000:.1f}km) → 학습 제외")

print(f"라벨 {(edges['rtype'] != '').sum()}개")
print(edges[edges["rtype"] != ""].groupby(["rtype", "road_name"]).size().to_string())
have = set(edges["road_name"])
for t, rs in ROAD_TYPES.items():
    no = [r for r in rs if r not in have]
    print(f"  {t}: {len(rs)-len(no)}/{len(rs)}개" + (f"  없음: {no}" if no else ""))

allf = sorted({f for fs in FEAT_SET.values() for f in fs})
cmp_ = edges[edges["in_region"] & (edges["rtype"] != "")].groupby("rtype")[allf].mean()
cmp_.loc["(비라벨)"] = edges[edges["in_region"] & (edges["rtype"] == "")][allf].mean()
print("\n[유형별 평균 점수]"); print(cmp_.round(3).T)

# ---------- 23. 유형별 모델 (서울 train_type 그대로, 시군 내부만) ----------
def train_type(rtype, feats, seed=42, verbose=True):
    base = edges[(edges["length"] > 50) & (~edges["is_expwy"]) & (~edges["is_tunnel"]) & edges["in_region"]]
    pos = base[base["rtype"] == rtype]
    use_spd = any(f in feats for f in ["smooth_s", "stable_s", "spd_wk_s"])
    cand = base[base["rtype"] == ""]
    if use_spd:                       # 소통 변수를 쓰면 양성·음성 모두 속도 있는 구간만 (0.5 채움값 교란 방지)
        cand = cand[cand["has_spd"]]
        pos = pos[pos["has_spd"]]
    # 최소 도로 수 5 (서울은 6) — 양근로를 빼 강변길 라벨이 5개 도로가 됨 (2026-12-05). 5-fold라 5개면 도로별 검증 가능
    if pos["road_name"].nunique() < 5 or len(pos) < 30 or len(cand) < 100:
        if verbose:
            print(f"\n[{rtype}] 라벨/음성 부족 (양성 {len(pos)} / 음성후보 {len(cand)}) — 건너뜀")
        return None
    neg = pd.concat([
        cand[cand["road_rank"] == r].sample(min(n * 3, (cand["road_rank"] == r).sum()), random_state=seed)
        for r, n in pos["road_rank"].value_counts().items() if (cand["road_rank"] == r).sum() > 0])
    d = pd.concat([pos, neg]).copy()
    d["lab"] = (d["rtype"] == rtype).astype(int)
    d["grp"] = np.where(d["road_name"] != "", d["road_name"], "unnamed_" + d.index.astype(str))
    X, y, g = d[feats].values, d["lab"].values, d["grp"].values
    p = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))
    nfold = min(5, pos["road_name"].nunique())
    if not verbose:
        try:
            return cross_val_score(p, X, y, cv=GKF(nfold), groups=g, scoring="roc_auc").mean()
        except Exception:
            return None
    print(f"\n{'='*50}\n[{rtype} 모델]  변수: {', '.join(feats)}")
    print(f"  음성 후보 {len(cand):,}개 (속도데이터 {'있는 것만' if use_spd else '전체'})")
    print(f"  학습 {len(d)}개 (양성 {y.sum()} / 음성 {len(y)-y.sum()}) / 도로 {pos['road_name'].nunique()}개 / {nfold}-fold")
    a = cross_val_score(p, X, y, cv=StratifiedKFold(5, shuffle=True, random_state=42), scoring="roc_auc")
    b = cross_val_score(p, X, y, cv=GKF(nfold), groups=g, scoring="roc_auc")
    m_ = cross_val_score(make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(16,), max_iter=3000, random_state=42)),
                         X, y, cv=GKF(nfold), groups=g, scoring="roc_auc")
    print(f"  AUC  무작위 {a.mean():.3f} / 도로별 {b.mean():.3f} (±{b.std():.3f}) / MLP {m_.mean():.3f}")
    p.fit(X, y)
    print("  계수:", "  ".join(f"{k} {v:+.2f}" for k, v in
          pd.Series(p.named_steps["logisticregression"].coef_[0], index=feats).sort_values(key=abs, ascending=False).items()))
    print("  변수 제외 시 AUC:")
    for drop in feats:
        f2 = [c for c in feats if c != drop]
        s = cross_val_score(make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000)),
                            d[f2].values, y, cv=GKF(nfold), groups=g, scoring="roc_auc")
        print(f"    {drop:12s} 제외 → {s.mean():.3f} ({s.mean()-b.mean():+.3f})")
    seeds = [train_type(rtype, feats, seed=s, verbose=False) for s in range(10)]
    seeds = [v for v in seeds if v is not None and not np.isnan(v)]
    if seeds:
        print(f"  시드 {len(seeds)}회 평균 {np.mean(seeds):.3f} (±{np.std(seeds):.3f}, {min(seeds):.3f}~{max(seeds):.3f})")
    return p

pipes = {rt: p for rt, fs in FEAT_SET.items() if (p := train_type(rt, fs)) is not None}
FEAT_SET = {k: v for k, v in FEAT_SET.items() if k in pipes}
print(f"\n학습 완료: {list(pipes)}")

# ---------- 24. 점수 ----------
for rt, fs in FEAT_SET.items():
    edges[f"fun_{rt}"] = pipes[rt].predict_proba(edges[fs].values)[:, 1]
fcols = [f"fun_{rt}" for rt in FEAT_SET]
edges["fun"] = edges[fcols].max(axis=1)
edges["fun_type"] = edges[fcols].idxmax(axis=1).str[4:]
mask = edges["is_expwy"] | edges["is_tunnel"]
for col in fcols + ["fun"]:
    edges.loc[mask, col] = 0.0

lg = edges[(edges["road_name"] != "") & (edges["length"] > 300) & edges["in_region"]]
byname = lg.groupby("road_name").agg(**{rt: (f"fun_{rt}", "mean") for rt in FEAT_SET},
                                     km=("length", lambda s: s.sum() / 1000), rtype=("rtype", "first"),
                                     narrow=("narrow_lv", lambda v: (v > 0).mean()))
byname["best"] = byname[list(FEAT_SET)].max(axis=1)
for rt in FEAT_SET:
    print(f"\n[{rt} 상위 15 도로 (총연장 1km 이상, 라벨 제외)]")
    print(byname[(byname["km"] > 1) & (byname["rtype"] == "")].nlargest(15, rt).round(3).to_string())

# speed_est: 실측 → 제한속도 × 등급별 (실측/제한) 중앙값 → 등급별 실측 중앙값
_m = edges[edges["has_spd"] & edges["in_region"] & ~edges["is_expwy"]]
LIMIT_RATIO = (_m["spd_wk"] / _m["max_spd"]).groupby(_m["road_rank"]).median().round(2).to_dict()
DEFAULT_KPH = {**DEFAULT_KPH, **_m.groupby("road_rank")["spd_wk"].median().round(0).to_dict()}
print(f"\n속도 추정  제한속도 비율 {LIMIT_RATIO} / 기본값 {DEFAULT_KPH}")
edges["speed_est"] = np.where(edges["has_spd"], edges["spd_wk"],
                     np.where(edges["max_spd"].notna(), edges["max_spd"] * edges["road_rank"].map(LIMIT_RATIO).fillna(0.7),
                              edges["road_rank"].map(DEFAULT_KPH)))
MIN_KPH = 10    # ITS 짧은 링크에 2~4km/h 같은 값이 있음(이배재로 2.1 등) → 시간 계산이 튀지 않게 하한
print(f"속도 하한 {MIN_KPH}km/h 적용: {(edges['speed_est'] < MIN_KPH).sum()}개")
edges["speed_est"] = edges["speed_est"].clip(lower=MIN_KPH)
edges["narrow"] = edges["narrow_tmp"].astype(bool)          # = narrow_lv 2단계 (19장). 1단계 반영은 경로 코드 몫
edges["narrow_lv"] = edges["narrow_lv"].fillna(0).astype(int)

# ---------- 25. 분할 엣지에 점수 붙이기 (서울 그대로) ----------
score_cols = ["road_name", "road_rank", "is_expwy", "is_tunnel", "speed_est", "has_spd", "narrow",
              "curve_s", "straight_s", "grade_s", "green_s", "water_s", "river_s", "valley_s", "forest2_s",
              "cafe_s", "rural_s", "smooth_s", "stable_s", "maxspd_s", "spd_wk", "jam", "max_spd",
              "fun", "fun_type", "flower"] + fcols + ["narrow_lv", "road_w", "unpaved"]
seg = gpd.read_file(os.path.join(DATA, "gg_segments_base.gpkg"))
seg = seg.merge(edges[["id"] + score_cols], on="id", how="left")
seg["length"] = seg.geometry.length
seg = seg[seg["length"] > 0].reset_index(drop=True)
short = seg["fun"].isna()
if short.any():
    seg.loc[short, "road_name"] = seg.loc[short, "name"].fillna("")
    seg.loc[short, "road_rank"] = seg.loc[short, "highway"].map(HW_RANK).fillna(1)
    seg.loc[short, "is_expwy"] = expwy_rule(seg.loc[short])
    seg.loc[short, "is_tunnel"] = seg.loc[short, "tunnel"].notna() & (seg.loc[short, "tunnel"].astype(str) != "no")
    seg.loc[short, "has_spd"] = False
    seg.loc[short, "speed_est"] = seg.loc[short, "road_rank"].map(DEFAULT_KPH).fillna(25)
    seg.loc[short, "fun_type"] = ""
    seg.loc[short, "flower"] = False
    numc = [c for c in score_cols if c not in ("road_name", "road_rank", "is_expwy", "is_tunnel", "speed_est",
                                                "has_spd", "fun_type", "narrow", "narrow_lv", "flower")]
    known = seg.loc[~short]
    nmean = pd.concat([known[["u"] + numc].rename(columns={"u": "n"}),
                       known[["v"] + numc].rename(columns={"v": "n"})]).groupby("n")[numc].mean()
    for c in numc:
        a = seg.loc[short, "u"].map(nmean[c]); b = seg.loc[short, "v"].map(nmean[c])
        seg.loc[short, c] = pd.concat([a, b], axis=1).mean(axis=1).fillna(0.0)
    # 짧은 연결로의 좁은 길 여부: 양 끝 도로가 모두 좁으면 좁음
    nn = pd.concat([known[["u", "narrow"]].rename(columns={"u": "n"}),
                    known[["v", "narrow"]].rename(columns={"v": "n"})]).groupby("n")["narrow"].min()
    seg.loc[short, "narrow"] = (seg.loc[short, "u"].map(nn).fillna(False).astype(bool) &
                                seg.loc[short, "v"].map(nn).fillna(False).astype(bool))
    nl = pd.concat([known[["u", "narrow_lv"]].rename(columns={"u": "n"}),
                    known[["v", "narrow_lv"]].rename(columns={"v": "n"})]).groupby("n")["narrow_lv"].min()
    seg.loc[short, "narrow_lv"] = np.minimum(seg.loc[short, "u"].map(nl).fillna(0), seg.loc[short, "v"].map(nl).fillna(0))
    fz = [c for c in numc if c.startswith("fun")]
    seg.loc[short & (seg["is_expwy"].astype(bool) | seg["is_tunnel"].astype(bool)), fz] = 0.0
    seg["road_rank"] = seg["road_rank"].astype(int)
for c in ("is_expwy", "is_tunnel", "has_spd", "narrow", "flower"):
    seg[c] = seg[c].fillna(False).astype(bool)
seg["narrow_lv"] = seg["narrow_lv"].fillna(0).astype(int)
print(f"\n분할 엣지 {len(seg):,}개 (짧은 연결로 {short.sum():,}개 포함)")

# ---------- 26. 저장 ----------
cols = [c for c in ["id", "road_name", "highway", "length", "road_rank", "oneway", "in_region", "is_expwy", "is_tunnel",
                    "narrow", "flower"] + score_cols[7:] + ["speed_est", "has_spd", "geometry"] if c in edges.columns]
cols = list(dict.fromkeys(cols))
edges[cols].to_file(os.path.join(DATA, "gg_edges_final.gpkg"), driver="GPKG")
seg_cols = list(dict.fromkeys([c for c in ["id", "u", "v", "oneway", "highway", "junction", "length"] + score_cols + ["geometry"]
                               if c in seg.columns]))
seg[seg_cols].to_file(os.path.join(DATA, "gg_segments_final.gpkg"), driver="GPKG")
print(f"저장: gg_edges_final.gpkg ({len(edges):,}행) / gg_segments_final.gpkg ({len(seg):,}행) "
      f"({(time.time()-t00)/60:.1f}분)")

print(f"\n전체 완료 ({(time.time()-T_ALL)/60:.1f}분)")
