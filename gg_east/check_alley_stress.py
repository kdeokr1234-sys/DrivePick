"""check_alley_stress.py — 새 컬럼 xing_100m · alley_stress · narrow_ok 확인 (2026-12-07)

1. 기존 컬럼이 하나도 안 바뀌었는지 (total_data/*_before_stress.gpkg 와 비교) — 서울 값 그대로인지 포함
2. 지역·등급별 분포
3. 예시 길: 서울 법원 주변 골목 / 정동길 / 동부 좁지만 좋은 길 상위
4. 규칙 확인: narrow_ok ⊂ 1단계, narrow_ok 와 alley_stress 겹치지 않음
"""
import os
import numpy as np, pandas as pd, geopandas as gpd

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TD = os.path.join(BASE, "total_data")
NEW = ["xing_100m", "alley_stress", "narrow_ok"]

for f in ("total_segments", "total_edges"):
    a = gpd.read_file(os.path.join(TD, f"{f}_before_stress.gpkg"))
    b = gpd.read_file(os.path.join(TD, f"{f}.gpkg"))
    print(f"== {f}: 행 {len(a):,} → {len(b):,} / 새 컬럼 {[c for c in b.columns if c not in a.columns]}")
    assert len(a) == len(b) and (a["id"].values == b["id"].values).all()
    bad = []
    for c in a.columns:
        if c == "geometry":
            same = a.geometry.geom_equals_exact(b.geometry, 1e-6).all()
        else:
            x, y = a[c], b[c]
            same = ((x == y) | (x.isna() & y.isna())).all()
        if not same:
            bad.append(c)
    print("  바뀐 기존 컬럼:", bad or "없음")

s = gpd.read_file(os.path.join(TD, "total_segments.gpkg"),
                  columns=["id", "region", "highway", "road_name", "length", "road_w", "narrow_lv"] + NEW, ignore_geometry=True)
L = s["length"] / 1000
print("\n== 골목 스트레스 (km)")
print(L.groupby([s.region, s.alley_stress]).sum().round(0).unstack().to_string())
print("\n== 등급별 골목 스트레스 1·2 비율 (%)")
t = (L.where(s.alley_stress > 0, 0).groupby([s.region, s.highway]).sum() / L.groupby([s.region, s.highway]).sum() * 100)
print(t[L.groupby([s.region, s.highway]).sum() > 100].round(0).unstack(0).fillna("").to_string())
print("\n== 좁지만 좋은 길 (km)")
print(pd.DataFrame({"narrow_ok": L[s.narrow_ok == 1].groupby(s.region).sum(),
                    "1단계 전체": L[s.narrow_lv == 1].groupby(s.region).sum()}).round(0).to_string())

print("\n== 예시 길")
ex = ["정동길", "덕수궁길", "법원로3길", "반포대로28길", "서초대로42길"]
e = s[s.road_name.isin(ex)].groupby("road_name").agg(km=("length", lambda v: v.sum() / 1000), 폭=("road_w", "median"),
                                                     교차로100m=("xing_100m", "median"), 스트레스=("alley_stress", lambda v: v.mode().iloc[0]),
                                                     좁은길=("narrow_lv", "max"), 좁지만좋음=("narrow_ok", "max"))
print(e.round(1).to_string())
g = s[(s.narrow_ok == 1) & (s.road_name != "")].groupby(["region", "road_name"])["length"].sum().div(1000).round(1)
print("\n좁지만 좋은 길 긴 순 (이름 있는 길):")
print(g.sort_values(ascending=False).groupby(level=0).head(6).to_string())

print("\n== 규칙 확인")
print("  narrow_ok인데 1단계 아님:", int(((s.narrow_ok == 1) & (s.narrow_lv != 1)).sum()))
print("  narrow_ok이면서 골목 스트레스:", int(((s.narrow_ok == 1) & (s.alley_stress > 0)).sum()))
print("  큰 등급(primary 이상)에 골목 스트레스:", int(((s.alley_stress > 0) & s.highway.str.startswith(("motorway", "trunk", "primary"))).sum()))
