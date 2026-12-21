"""1단계: OSM way ↔ 표준노드링크 공간 매칭 → 제한속도·차로수·ITS 속도를 OSM way에 붙임
기준: final_total_in_seoul.py 5-2장(교통 속도) — spd_wk / spd_var / jam / has_spd 정의를 그대로 씀
  서울은 도로명으로 매칭했지만 여기선 노드링크 링크 기하로 매칭 (도로명 없는 외곽 도로가 많음)

매칭 방법
  - OSM way를 20m 간격 점으로 나눔 → 각 점에서 15m 안의 가장 가까운 노드링크 링크
  - 진행 방향이 30° 이내(정방향) 또는 150° 이상(역방향)일 때만 인정 → 교차로·평행 도로 오매칭 방지
  - 자동차전용(motorway/trunk) ↔ 고속·도시고속·국도만, 일반도로 ↔ 고속·도시고속 제외
  - way 점의 50% 이상 매칭될 때만 그 way에 값 부여

출력 (gg_east/data/)
  gg_way_nodelink.csv : id, nl_cov, max_spd, nl_rank, nl_lanes, spd_wk, spd_var, jam, has_spd, n_links
"""
import os, glob, time
import numpy as np, pandas as pd, geopandas as gpd, shapely

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
RAW, DATA = os.path.join(ROOT, "raw"), os.path.join(ROOT, "data")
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

# ---------- 1. 데이터 ----------
E = gpd.read_file(os.path.join(DATA, "gg_edges_base.gpkg"))
NL = gpd.read_file(os.path.join(RAW, "_nodelink", "east_links.gpkg")).to_crs(E.crs).reset_index(drop=True)
NL["LINK_ID"] = NL["LINK_ID"].astype("int64")
NL["rank"] = NL["ROAD_RANK"].astype(int)
NL["max_spd"] = pd.to_numeric(NL["MAX_SPD"], errors="coerce")
NL["lanes"] = pd.to_numeric(NL["LANES"], errors="coerce")
print(f"OSM way {len(E):,} / 노드링크 {len(NL):,}")

# ---------- 2. 점 샘플 ----------
gi, gx = [], []
for i, g in enumerate(E.geometry.values):
    n = max(int(g.length // STEP), 1)
    gi += [i] * (n + 1)
    gx += [g.interpolate(k / n, normalized=True) for k in range(n + 1)]
P = gpd.GeoDataFrame({"w": gi}, geometry=gx, crs=E.crs)
P["ang"] = local_angle(E.geometry.values[P["w"].values], P.geometry.values)
print(f"샘플 점 {len(P):,}")

# ---------- 3. 최근접 링크 + 방향·등급 조건 ----------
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

# ---------- 4. way별 노드링크 속성 ----------
cov = best.groupby("w")["pt"].nunique().reindex(range(len(E)), fill_value=0) / P.groupby("w").size()
best = best.join(NL[["LINK_ID", "rank", "max_spd", "lanes"]], on="k")
agg = best.groupby("w").agg(max_spd=("max_spd", "median"), nl_rank=("rank", lambda s: s.mode().iloc[0]),
                            nl_lanes=("lanes", "median"), n_links=("LINK_ID", "nunique"))
W = pd.DataFrame({"id": E["id"].values, "nl_cov": cov.values.round(2)}).join(agg)
W.loc[W["nl_cov"] < MIN_COV, ["max_spd", "nl_rank", "nl_lanes"]] = np.nan

# ---------- 5. ITS 속도 → 링크별 지표 (서울 5-2장 정의) ----------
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
