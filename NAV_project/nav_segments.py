"""nav_segments.py — 경로 좌표에 도로 정보(segments)를 붙이는 백엔드용 도우미 (길안내 회전 안내용)

경로 추천 응답의 coords([위도, 경도])만 있고 도로 조각 정보가 없을 때, total_segments 도로 선에 맞춰
길안내 입력 형식 segments = [{from_index, to_index, road_name, highway, way_id, duration_s, matched}] 를 만든다.
경로 계산 코드는 건드리지 않고, 응답을 보내기 전에 route["segments"] = segments_for_coords(...) 만 붙이면 됨.

  idx = SegmentIndex("total_segments.gpkg")          # 서버 시작 때 한 번 (total_segments 70만 행, 수 초)
  route["segments"] = idx.segments_for_coords(route["coords"])

- 연속한 두 좌표의 가운데 점에서 3m 안 도로 선 중, 두 끝점이 가장 가까운 선을 고름 (상·하행 나뉜 길도 구분됨).
  경로 좌표가 그 도로 선의 꼭짓점에서 나온 것이라 보통 0m 안에서 맞음.
- 3m 안에 선이 없으면 matched=false (길안내 모듈은 그 앞뒤에서 회전 안내를 만들지 않음).
- duration_s = 조각 길이 / (speed_est / 3.6). matched=false 구간은 null (길안내 모듈이 경로 전체 시간 비율로 계산). 필요한 패키지: geopandas, shapely 2, numpy, pyproj.
"""
import numpy as np
import geopandas as gpd
import shapely
from pyproj import Transformer

MATCH_M = 3.0
COLS = ["id", "road_name", "highway", "speed_est"]


class SegmentIndex:
    def __init__(self, path_or_gdf):
        g = path_or_gdf if isinstance(path_or_gdf, gpd.GeoDataFrame) else gpd.read_file(path_or_gdf, columns=COLS)
        g = g.to_crs(5186) if g.crs is not None and g.crs.to_epsg() != 5186 else g
        self.geom = g.geometry.values
        self.tree = shapely.STRtree(self.geom)
        self.way = g["id"].to_numpy()
        self.name = g["road_name"].fillna("").astype(str).str.strip().replace({"nan": "", "None": ""}).to_numpy()
        self.hw = g["highway"].fillna("").astype(str).to_numpy()
        sp = g["speed_est"].astype(float).to_numpy()
        self.speed = np.where(np.isfinite(sp) & (sp > 0), sp, 30.0)
        self.tf = Transformer.from_crs(4326, 5186, always_xy=True)

    def segments_for_coords(self, coords, order="latlon"):
        """coords: [[위도, 경도], ...] (order="lonlat"이면 [경도, 위도]). 반환: segments 목록"""
        c = np.asarray(coords, dtype=float)
        if c.ndim != 2 or len(c) < 2:
            raise ValueError("좌표 2개 이상 필요")
        lon, lat = (c[:, 1], c[:, 0]) if order == "latlon" else (c[:, 0], c[:, 1])
        x, y = self.tf.transform(lon, lat)
        pts = shapely.points(x, y)
        mid = shapely.points((x[:-1] + x[1:]) / 2, (y[:-1] + y[1:]) / 2)
        plen = np.hypot(np.diff(x), np.diff(y))
        (qi, si), _ = self.tree.query_nearest(mid, max_distance=MATCH_M, return_distance=True, all_matches=True)
        best = np.full(len(mid), -1)
        if len(qi):                                   # 가운데 점 3m 안 후보 중 두 끝점 거리 합이 가장 작은 선
            score = shapely.distance(pts[qi], self.geom[si]) + shapely.distance(pts[qi + 1], self.geom[si])
            order_ = np.lexsort((score, qi))
            first = np.r_[True, qi[order_][1:] != qi[order_][:-1]]
            best[qi[order_][first]] = si[order_][first]
        out = []
        for i, s in enumerate(best):
            if out and out[-1]["_s"] == s:
                out[-1]["to_index"] = i + 1
                if s >= 0:
                    out[-1]["_t"] += plen[i] / (self.speed[s] / 3.6)
                continue
            if s >= 0:
                out.append(dict(from_index=i, to_index=i + 1, road_name=self.name[s], highway=self.hw[s],
                                way_id=int(self.way[s]), matched=True, _s=s, _t=plen[i] / (self.speed[s] / 3.6)))
            else:
                out.append(dict(from_index=i, to_index=i + 1, road_name="", highway="", way_id=None,
                                matched=False, _s=-1, _t=None))
        for o in out:
            t = o.pop("_t")
            o["duration_s"] = None if t is None else round(float(t), 1)   # 모르는 구간은 시간도 비움 → 전체 durationMin 비율 사용
            o.pop("_s")
        return out
