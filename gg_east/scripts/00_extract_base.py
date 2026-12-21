"""0단계: 경기 동부권 범위 · 도로망 · 노드 · 회전제한 · 수변 추출
기준: final_total_in_seoul.py 1장(도로망)·2장(수변)·10장(노드/분할 엣지)과 restrictions.csv 형식을 그대로 따름

출력 (gg_east/data/)
  gg_region.gpkg         대상 5개 시군 경계(layer=sigungu) + 3km 여유 범위(layer=clip)
  gg_edges_base.gpkg     OSM way 단위 도로 (점수 계산용, 서울 edges와 같은 정리 규칙) + 폭 관련 OSM 태그
  gg_segments_base.gpkg  교차로 단위 분할 엣지 (경로 탐색용, u/v 포함)
  gg_nodes.gpkg          노드 좌표
  gg_water.gpkg          면형 수변 (서울과 같은 필터, 20,000m² 이상)
  restrictions_gg.csv    회전 제한 (kind, from_way, via_node, to_way) — 서울 restrictions.csv와 같은 형식
"""
import os, time, shutil, tempfile
import numpy as np, pandas as pd, geopandas as gpd
from pyrosm import OSM
import osmium

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
PBF = os.path.join(ROOT, "south-korea-261104.osm.pbf")
OUT = os.path.join(ROOT, "gg_east", "data"); os.makedirs(OUT, exist_ok=True)

SIGUNGU = ["남양주시", "구리시", "양평군", "가평군", "여주시"]
CLIP_BUF = 3000          # 경계 밖 여유 (m) — 경로가 경계에서 끊기지 않게
CRS_M = 5186
WMIN_A = 20000           # 서울과 동일
DROP_HW = ["motorway", "motorway_link", "trunk", "trunk_link"]
BAD_WATER = ["wastewater", "basin", "pool", "watertank", "fountain", "now empty"]
KEEP_TAGS = ["width", "lanes", "surface", "maxspeed", "ref", "bridge", "tunnel", "access", "motor_vehicle", "service"]
t00 = time.time()

def fix_geom(g):
    g = g[g.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    bad = ~g.geometry.is_valid
    g.loc[bad, "geometry"] = g.loc[bad, "geometry"].buffer(0)
    return g[g.geometry.is_valid & ~g.geometry.is_empty]

# ---------- 1. 시군 경계 ----------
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

# ---------- 2. 도로망 (서울 1장과 동일 정리) ----------
print("\n=== 도로망 ===")
t0 = time.time()
osm = OSM(PBF, bounding_box=BB)
edges = osm.get_network(network_type="driving")
edges = edges[edges.intersects(clip.to_crs(4326).geometry.iloc[0])]
print(f"  원본 {len(edges):,}개 ({time.time()-t0:.0f}초)")
edges["is_tunnel"] = edges["tunnel"].notna() if "tunnel" in edges.columns else False
edges["is_expwy"] = edges["highway"].isin(DROP_HW)
edges = edges[edges.geom_type == "LineString"].reset_index(drop=True).to_crs(CRS_M)
edges["length"] = edges.geometry.length
edges["in_region"] = edges.intersects(region)       # 5개 시군 내부(학습·점수 대상) vs 여유 범위
for c in KEEP_TAGS:
    if c not in edges.columns:
        edges[c] = None
cols = ["id", "name", "highway", "oneway", "junction", "length", "is_tunnel", "is_expwy", "in_region"] + KEEP_TAGS + ["geometry"]
edges = edges[[c for c in cols if c in edges.columns]]
edges_sc = edges[edges["length"] > 10].reset_index(drop=True)      # 서울: 점수 계산은 10m 초과만
edges_sc.to_file(os.path.join(OUT, "gg_edges_base.gpkg"), driver="GPKG")
print(f"  점수용 way {len(edges_sc):,}개 (시군 내부 {edges_sc['in_region'].sum():,}) / "
      f"{edges_sc['length'].sum()/1000:,.0f} km")

# ---------- 3. 노드 · 분할 엣지 (서울 10장과 동일) ----------
print("\n=== 노드 · 분할 엣지 ===")
t0 = time.time()
nodes_g, edges_g = osm.get_network(network_type="driving", nodes=True)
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

# ---------- 4. 회전 제한 (restrictions.csv 형식) ----------
print("\n=== 회전 제한 ===")
PBF_A = os.path.join(tempfile.gettempdir(), "gg_src.osm.pbf")   # libosmium 한글경로 회피
if not os.path.exists(PBF_A):
    try: os.link(PBF, PBF_A)
    except OSError: shutil.copyfile(PBF, PBF_A)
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

# ---------- 5. 수변 (서울 2장과 동일 필터) ----------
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
