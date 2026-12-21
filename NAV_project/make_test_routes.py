"""make_test_routes.py — 시험용 경로 만들기 (길안내 모듈 test.cjs 용)
gg_east/data/route_jamsil_5.gpkg 의 route 레이어(경로 조각별 도로명·등급·길이·속도)를
길안내 입력 형식 {route:[[lon,lat]...], segments:[{from_index,to_index,road_name,highway,duration_s}]} 로 바꿔 저장.
실행: python make_test_routes.py [team_project 경로]   (생략하면 이 폴더의 부모)
"""
import os, sys, json
import numpy as np, geopandas as gpd

BASE = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
g = gpd.read_file(os.path.join(BASE, "gg_east", "data", "route_jamsil_5.gpkg"), layer="route").to_crs(4326)
out = []
for (dest, preset, leg), r in g.groupby(["dest", "preset", "leg"], sort=False):
    r = r.sort_values("step")
    parts = [np.asarray(geom.coords)[:, :2] for geom in r.geometry]
    for i in range(len(parts)):                      # 조각 방향을 진행 방향으로 맞춤
        if i == 0:
            nxt = parts[1] if len(parts) > 1 else parts[0][::-1]
            e = min(np.hypot(*(parts[0][-1] - nxt[0])), np.hypot(*(parts[0][-1] - nxt[-1])))
            s = min(np.hypot(*(parts[0][0] - nxt[0])), np.hypot(*(parts[0][0] - nxt[-1])))
            if s < e:
                parts[0] = parts[0][::-1]
        else:
            p = parts[i - 1][-1]
            if np.hypot(*(parts[i][-1] - p)) < np.hypot(*(parts[i][0] - p)):
                parts[i] = parts[i][::-1]
    coords, segs = [], []
    for part, row in zip(parts, r.itertuples(index=False)):
        start = max(len(coords) - 1, 0)
        coords.extend([[round(x, 7), round(y, 7)] for x, y in (part if not coords else part[1:])])
        sp = row.speed if row.speed and row.speed > 0 else 30
        segs.append(dict(from_index=start, to_index=len(coords) - 1, road_name=row.road_name or "",
                         highway=row.highway or "", duration_s=round(row.length_m / (sp / 3.6), 1)))
    out.append(dict(dest=dest, preset=preset, leg=leg, km=round(float(r.length_m.sum()) / 1000, 2),
                    route=coords, segments=segs))
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "test_routes.json")
json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(len(out), "경로 저장:", p, f"{os.path.getsize(p)/1e6:.1f}MB")
