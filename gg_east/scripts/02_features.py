"""2단계: 도로(way)별 변수 계산 — 외곽 드라이브용
기준: final_total_in_seoul.py 4장(경사)·5장(속성)·6장(정규화)의 계산·정규화 규칙을 그대로 씀
  그대로 가져온 것 : grade(경사), curve(굴곡), water(수변 근접), to_score 백분위, 터널 0점
  바꾼 것         : green → WorldCover(수목+초지) 비율 (OSM 녹지 입력이 외곽에서 부실)
  새로 만든 것     : river   강을 따라가는 정도 (큰 수면 300m 안에 있는 구간 비율)
                    valley  양옆이 산인 정도 (도로 좌우 100~500m 지점이 도로보다 높은 정도의 작은 쪽)
                    forest2 양옆 숲 (좌우 50~300m 수목 비율의 작은 쪽)
                    urban   도로 150m 안 시가지 비율 → rural_s = 1 - urban_s (신도시 하천길과 외곽 강변길 구분)
                    cafe    외곽 카페 근접 (시가지 한가운데 카페는 제외)
                    narrow_tmp  좁은 길 임시 판정 (실폭 데이터 오면 교체)
                    flower  가로수 꽃·단풍 노선 표시 (모델 변수 아님)
  뺀 것           : tree(가로수), signal(신호), culture(문화재)

입력: data/gg_edges_base.gpkg, data/gg_water.gpkg, data/gg_way_nodelink.csv, raw/_dem, raw/WorldCover, raw/_store
출력: data/gg_edges_feat.gpkg, data/gg_cafes.gpkg(경유지 후보)
"""
import os, time
import numpy as np, pandas as pd, geopandas as gpd, rasterio, shapely
from scipy import ndimage
from pyproj import Transformer
from shapely.geometry import LineString

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
RAW, DATA = os.path.join(ROOT, "raw"), os.path.join(ROOT, "data")
DEM_F = os.path.join(RAW, "_dem", "output_SRTMGL1.tif")
WC_F = os.path.join(RAW, "ESA_WorldCover_10m_2021_v200_N36E126_Map.tif")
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

# ---------- 공통 함수 (서울 코드 그대로) ----------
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

# ---------- 1. 도로 ----------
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

# ---------- 2. 경사 (서울 4장 그대로) ----------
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

# ---------- 3. 계곡도 · 양옆 숲 · 녹지 (좌우 수직 방향 샘플) ----------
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
print(f"계곡도 평균 {E['valley'].mean():.1f}m (상위10% {E['valley'].quantile(.9):.0f}m) / "
      f"양옆숲 평균 {E['forest2'].mean():.2f} / 녹지 평균 {E['green'].mean():.2f} ({time.time()-t00:.0f}초)")

# ---------- 4. 수변 (서울 정의) · 강변 연속성 (신규) ----------
water = gpd.read_file(os.path.join(DATA, "gg_water.gpkg"))
nr = gpd.sjoin_nearest(E[["geometry"]], water[["geometry"]], max_distance=WMAX, distance_col="dw")
dw = nr.groupby(nr.index)["dw"].min()
E["water"] = ((1 - dw / WMAX).reindex(E.index).fillna(0).clip(0, 1)) ** 2
big = water[water["area"] >= RIVER_MIN_A]
P = gpd.GeoDataFrame({"i": pi}, geometry=shapely.points(px, py), crs=CRS_M)
hit = gpd.sjoin_nearest(P, big[["geometry"]], max_distance=RIVER_D, distance_col="d")
hit = hit[~hit.index.duplicated()]
P["near"] = P.index.isin(hit.index)
E["river"] = P.groupby("i")["near"].mean().reindex(range(len(E)), fill_value=0).values
print(f"수변: 큰 수면 {len(big)}개 / 강변 비율>0.5 도로 {(E['river']>0.5).sum():,}개 "
      f"({E.loc[E['river']>0.5,'length'].sum()/1000:.0f}km)")

# ---------- 5. 굴곡 (서울 그대로) ----------
E["curve"] = [curvature(g) for g in E.geometry.values]

# ---------- 6. 외곽 카페 ----------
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

# ---------- 7. 좁은 길 임시 판정 (실폭 오면 교체) ----------
MINOR = ["residential", "unclassified", "living_street", "service", "road", "track"]
E["narrow_tmp"] = ((E["nl_cov"].fillna(0) < 0.5) & E["highway"].isin(MINOR)) | \
                  ((E["nl_rank"] == 107) & (E["nl_lanes"] <= 1) & (E["max_spd"] <= 30) & E["highway"].isin(MINOR))
print(f"좁은 길(임시) {E.loc[E['narrow_tmp'] & E['in_region'],'length'].sum()/1000:,.0f}km "
      f"/ 시군 내부 {E.loc[E['in_region'],'length'].sum()/1000:,.0f}km")

# ---------- 8. 가로수 꽃·단풍 노선 ----------
t = pd.read_csv(os.path.join(RAW, "경기도_도로대장전산화시스템_가로수.csv"), encoding="cp949")
FL = "벚|단풍|은행|메타|이팝"
t["fl"] = t["종류"].astype(str).str.contains(FL) | t["비고"].astype(str).str.contains(FL)
routes = set(t[t["fl"]].groupby("노선번호")["수량"].sum().loc[lambda s: s >= 100].index.astype(str))
E["flower"] = [any(r.strip() in routes for r in str(v).split(";")) if isinstance(v, str) else False
               for v in E["ref"]]
E.loc[E["highway"].isin(MINOR + ["motorway", "motorway_link"]), "flower"] = False

# ---------- 9. 터널 0점 · 정규화 (서울 6장) ----------
for c_ in ["green", "water", "river", "valley", "forest2", "cafe"]:
    E.loc[E["is_tunnel"], c_] = 0.0
for c_ in ["green", "water", "river", "valley", "forest2", "curve", "grade", "cafe", "urban"]:
    E[c_ + "_s"] = to_score(E[c_])
E["rural_s"] = 1 - E["urban_s"]
E["straight_s"] = np.where(E["curve"] > 0, 1 - E["curve_s"], 1.0)
for src, dst, inv in [("jam", "smooth_s", True), ("spd_var", "stable_s", True), ("spd_wk", "spd_wk_s", False)]:
    v = pd.Series(0.5, index=E.index)
    sub = E.loc[E["has_spd"].fillna(False).astype(bool), src].rank(pct=True)
    v[sub.index] = (1 - sub) if inv else sub
    E[dst] = v
E["maxspd_s"] = to_score(E["max_spd"].fillna(0))
E["has_spd"] = E["has_spd"].fillna(False).astype(bool)

E.to_file(os.path.join(DATA, "gg_edges_feat.gpkg"), driver="GPKG")
print(f"\n저장: gg_edges_feat.gpkg ({len(E):,}행 × {E.shape[1]}열, {(time.time()-t00)/60:.1f}분)")
