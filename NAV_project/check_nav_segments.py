"""check_nav_segments.py — nav_segments.py 확인용 (본 코드 아님)
1. 시험 경로 50개: 좌표만으로 다시 만든 segments 의 도로명이 원래 경로 조각 정보와 얼마나 같은지
2. 프론트 시안(drivepick-design-preview) 저장 경로: [위도,경도] coords 에 붙는지
결과를 data/test_routes_rebuilt.json, data/preview_routes.json 으로 저장 → test.cjs 가 회전 안내 비교에 씀
실행: python check_nav_segments.py [total_segments.gpkg] [시안 폴더]   (기본: 백엔드가 쓰는 공유1/total_segments.gpkg)
"""
import os, sys, re, json, time
import numpy as np
from nav_segments import SegmentIndex

HERE = os.path.dirname(os.path.abspath(__file__))
SEG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(HERE), "공유1", "total_segments.gpkg")
PREVIEW = sys.argv[2] if len(sys.argv) > 2 else r"C:\Users\h5074\Documents\Codex\2026-12-17\new-chat-2\drivepick-design-preview"

t0 = time.time()
idx = SegmentIndex(SEG)
print(f"색인 {SEG} ({time.time() - t0:.0f}초)")

# 1. 시험 경로
routes = json.load(open(os.path.join(HERE, "data", "test_routes.json"), encoding="utf-8"))
same = tot = unmatched = 0
t1 = time.time()
rebuilt = []
for r in routes:
    segs = idx.segments_for_coords(r["route"], order="lonlat")
    want = [None] * (len(r["route"]) - 1)
    for s in r["segments"]:
        for i in range(s["from_index"], s["to_index"]):
            want[i] = s["road_name"]
    got = [None] * len(want)
    for s in segs:
        for i in range(s["from_index"], s["to_index"]):
            got[i] = s["road_name"] if s["matched"] else None
    unmatched += sum(g is None for g in got)
    same += sum(g == w for g, w in zip(got, want))
    tot += len(want)
    rebuilt.append({**r, "segments": segs})
print(f"1. 시험 경로 {len(routes)}개 · 좌표 쌍 {tot:,}개 ({time.time() - t1:.1f}초)")
print(f"   도로명 일치 {same / tot * 100:.2f}% · 못 붙인 쌍 {unmatched} ({unmatched / tot * 100:.2f}%)")
json.dump(rebuilt, open(os.path.join(HERE, "data", "test_routes_rebuilt.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))

# 2. 프론트 시안 저장 경로 (mockRoutes.js 의 coords)
src = open(os.path.join(PREVIEW, "src", "data", "mockRoutes.js"), encoding="utf-8").read()
out = []
for m in re.finditer(r'(?:"([^"]+)"\s*:\s*\{|\{\s*id:\s*"([^"]+)")[^{}]*?durationMin:\s*([\d.]+)[^{}]*?coords:\s*(\[\[.*?\]\])', src, re.S):
    key = m.group(1) or m.group(2)
    coords = json.loads(m.group(4))
    segs = idx.segments_for_coords(coords)
    miss = sum(s["to_index"] - s["from_index"] for s in segs if not s["matched"])
    out.append(dict(id=key, durationMin=float(m.group(3)), coords=coords, segments=segs,
                    mode="loop" if key.startswith("loop") else "destination"))
    print(f"2. 시안 {key:<16} 좌표 {len(coords):>5} · 도로 조각 {len(segs):>4} · 못 붙인 쌍 {miss}")
json.dump(out, open(os.path.join(HERE, "data", "preview_routes.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
print(f"저장: data/test_routes_rebuilt.json, data/preview_routes.json ({len(out)}개) · 전체 {time.time() - t0:.0f}초")
