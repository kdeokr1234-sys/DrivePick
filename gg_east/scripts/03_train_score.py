"""3단계: 라벨 → 유형별 모델 → 점수 → 경로 탐색용 분할 파일
기준: final_total_in_seoul.py 7장(라벨)·8장(train_type)·9장(점수)·10-2장(분할 엣지)·11장(저장) 그대로
  바뀐 것: 유형(강변길 / 계곡숲길), 변수 세트, speed_est 기본값(외곽 속도), 좁은 길 플래그 추가

입력: data/gg_edges_feat.gpkg, data/gg_segments_base.gpkg
출력: data/gg_edges_final.gpkg   (way 단위, 서울 seoul_edges_final.gpkg 대응)
      data/gg_segments_final.gpkg (분할 엣지, 서울 seoul_segments_final.gpkg 대응)
"""
import os, time
import numpy as np, pandas as pd, geopandas as gpd
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.model_selection import StratifiedKFold, StratifiedGroupKFold, cross_val_score
# 서울은 GroupKFold였지만, 외곽은 양성 도로 수가 적어 한 fold에 양성이 0개가 되는 경우가 생김 (강변길 AUC nan)
#  → 도로 단위로 묶는 건 같고, fold마다 양성 비율만 맞추는 StratifiedGroupKFold 사용
GKF = lambda n: StratifiedGroupKFold(n, shuffle=True, random_state=42)
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
DROP_HW = ["motorway", "motorway_link", "trunk", "trunk_link"]
HW_RANK = {"residential": 1, "living_street": 1, "unclassified": 1,
           "tertiary": 2, "tertiary_link": 2, "secondary": 3, "secondary_link": 3,
           "primary": 4, "primary_link": 4,
           "trunk": 5, "trunk_link": 5, "motorway": 5, "motorway_link": 5}
# 외곽 기본 속도: 실측·제한속도 모두 없을 때만 사용 (서울 DEFAULT_KPH 20~24는 도심값)
DEFAULT_KPH = {1: 25, 2: 35, 3: 45, 4: 50, 5: 70}
LIMIT_RATIO = 0.7        # 실측 없으면 제한속도 × 0.7 (1단계 검증: 낮 평균/제한 중앙값 국도 0.82·지방도 0.75·시군도 0.55)

# ---------- 7. 라벨 (사용자 확정 2026-12-05) ----------
ROAD_TYPES = {
    # 경강로 제외 (2026-12-05): 시군 내 30km 대부분이 시내·내륙 구간이라 자기 강변 점수 0.07 → 라벨 잡음
    "강변길":  ["북한강로", "다산로", "북한강변로", "금사로", "양근로", "장흥로"],
    "계곡숲길": ["용추로", "백둔로", "명지산로", "화악산로", "벗고갯길", "중미산로", "유명로", "주어로"],
}
FEAT_SET = {
    "강변길":  ["river_s", "water_s", "rural_s", "curve_s", "smooth_s"],
    "계곡숲길": ["valley_s", "forest2_s", "curve_s", "grade_s", "smooth_s"],
}
t00 = time.time()
edges = gpd.read_file(os.path.join(DATA, "gg_edges_feat.gpkg"))
edges["road_name"] = edges["name"].fillna("")
edges["road_rank"] = edges["highway"].map(HW_RANK).fillna(1).astype(int)
edges["is_expwy"] = edges["is_expwy"].astype(bool); edges["is_tunnel"] = edges["is_tunnel"].astype(bool)
edges["has_spd"] = edges["has_spd"].astype(bool)
# 학습·점수는 5개 시군 안쪽만 (여유 범위 도로는 경로용으로만 둠)
name2type = {r: t for t, rs in ROAD_TYPES.items() for r in rs}
edges["rtype"] = np.where(edges["in_region"], edges["road_name"].map(name2type).fillna(""), "")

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

# ---------- 8. 유형별 모델 (서울 train_type 그대로, 시군 내부만) ----------
def train_type(rtype, feats, seed=42, verbose=True):
    base = edges[(edges["length"] > 50) & (~edges["is_expwy"]) & (~edges["is_tunnel"]) & edges["in_region"]]
    pos = base[base["rtype"] == rtype]
    use_spd = any(f in feats for f in ["smooth_s", "stable_s", "spd_wk_s"])
    cand = base[base["rtype"] == ""]
    if use_spd:
        cand = cand[cand["has_spd"]]
    if pos["road_name"].nunique() < 6 or len(pos) < 30 or len(cand) < 100:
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

# ---------- 9. 점수 ----------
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
                                     narrow=("narrow_tmp", "mean"))
byname["best"] = byname[list(FEAT_SET)].max(axis=1)
for rt in FEAT_SET:
    print(f"\n[{rt} 상위 15 도로 (총연장 1km 이상, 라벨 제외)]")
    print(byname[(byname["km"] > 1) & (byname["rtype"] == "")].nlargest(15, rt).round(3).to_string())

# speed_est: 실측 → 제한속도×0.7 → 등급 기본값
edges["speed_est"] = np.where(edges["has_spd"], edges["spd_wk"],
                     np.where(edges["max_spd"].notna(), edges["max_spd"] * LIMIT_RATIO,
                              edges["road_rank"].map(DEFAULT_KPH)))
edges["narrow"] = edges["narrow_tmp"].astype(bool)          # 실폭 오면 이 컬럼만 교체

# ---------- 10-2. 분할 엣지에 점수 붙이기 (서울 그대로) ----------
score_cols = ["road_name", "road_rank", "is_expwy", "is_tunnel", "speed_est", "has_spd", "narrow",
              "curve_s", "straight_s", "grade_s", "green_s", "water_s", "river_s", "valley_s", "forest2_s",
              "cafe_s", "rural_s", "smooth_s", "stable_s", "maxspd_s", "spd_wk", "jam", "max_spd",
              "fun", "fun_type", "flower"] + fcols
seg = gpd.read_file(os.path.join(DATA, "gg_segments_base.gpkg"))
seg = seg.merge(edges[["id"] + score_cols], on="id", how="left")
seg["length"] = seg.geometry.length
seg = seg[seg["length"] > 0].reset_index(drop=True)
short = seg["fun"].isna()
if short.any():
    seg.loc[short, "road_name"] = seg.loc[short, "name"].fillna("")
    seg.loc[short, "road_rank"] = seg.loc[short, "highway"].map(HW_RANK).fillna(1)
    seg.loc[short, "is_expwy"] = seg.loc[short, "highway"].isin(DROP_HW)
    seg.loc[short, "is_tunnel"] = seg.loc[short, "tunnel"].notna()
    seg.loc[short, "has_spd"] = False
    seg.loc[short, "speed_est"] = seg.loc[short, "road_rank"].map(DEFAULT_KPH).fillna(25)
    seg.loc[short, "fun_type"] = ""
    seg.loc[short, "flower"] = False
    numc = [c for c in score_cols if c not in ("road_name", "road_rank", "is_expwy", "is_tunnel", "speed_est",
                                                "has_spd", "fun_type", "narrow", "flower")]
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
    fz = [c for c in numc if c.startswith("fun")]
    seg.loc[short & (seg["is_expwy"].astype(bool) | seg["is_tunnel"].astype(bool)), fz] = 0.0
    seg["road_rank"] = seg["road_rank"].astype(int)
for c in ("is_expwy", "is_tunnel", "has_spd", "narrow", "flower"):
    seg[c] = seg[c].fillna(False).astype(bool)
print(f"\n분할 엣지 {len(seg):,}개 (짧은 연결로 {short.sum():,}개 포함)")

# ---------- 11. 저장 ----------
cols = [c for c in ["id", "road_name", "highway", "length", "road_rank", "oneway", "in_region", "is_expwy", "is_tunnel",
                    "narrow", "flower"] + score_cols[7:] + ["speed_est", "has_spd", "geometry"] if c in edges.columns]
cols = list(dict.fromkeys(cols))
edges[cols].to_file(os.path.join(DATA, "gg_edges_final.gpkg"), driver="GPKG")
seg_cols = list(dict.fromkeys([c for c in ["id", "u", "v", "oneway", "highway", "junction", "length"] + score_cols + ["geometry"]
                               if c in seg.columns]))
seg[seg_cols].to_file(os.path.join(DATA, "gg_segments_final.gpkg"), driver="GPKG")
print(f"저장: gg_edges_final.gpkg ({len(edges):,}행) / gg_segments_final.gpkg ({len(seg):,}행) "
      f"({(time.time()-t00)/60:.1f}분)")
