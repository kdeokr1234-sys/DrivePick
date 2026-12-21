"""기존 SQLite 별점 데이터의 RF MAE를 경로 단위 반복 분리로 재검증한다 (읽기 전용)."""
from pathlib import Path
import argparse,json,sqlite3
import numpy as np
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import GroupShuffleSplit

ROOT=Path(__file__).resolve().parent
COLS=['green_score','water_score','curve_score','straight_score','calm_score','tree_score','view_score']

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--db',type=Path,default=ROOT/'drivepick.db')
    ap.add_argument('--user',type=int,default=1)
    ap.add_argument('--splits',type=int,default=20)
    ap.add_argument('--out',type=Path,default=ROOT/'rf_mae_audit.json')
    args=ap.parse_args()
    if not args.db.is_file():raise SystemExit(f'DB가 없습니다: {args.db}')
    if args.out.exists():raise SystemExit('보고서가 이미 있습니다. --out 새이름.json 사용 (보호)')
    with sqlite3.connect(f'file:{args.db.resolve().as_posix()}?mode=ro',uri=True) as con:
        tables={t[0] for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'ratings','routes'}<=tables:raise SystemExit('ratings/routes 테이블이 없습니다')
        available={r[1] for r in con.execute('PRAGMA table_info(routes)')}
        feats=[c for c in COLS if c in available]
        if len(feats)<3:raise SystemExit('도로 점수 컬럼이 부족합니다')
        rows=con.execute('SELECT rt.route_id,rt.stars,'+','.join('r."'+c+'"' for c in feats)+' FROM ratings rt JOIN routes r ON r.route_id=rt.route_id WHERE rt.user_id=?',(args.user,)).fetchall()
    if len(rows)<12 or len({r[0] for r in rows})<5: raise SystemExit('별점 데이터나 서로 다른 경로가 부족합니다.')
    a=np.asarray(rows,dtype=object)
    groups=np.asarray([r[0] for r in rows]);y=np.asarray([float(r[1]) for r in rows]);X=np.asarray([[.5 if val is None else float(val) for val in r[2:]] for r in rows])
    splitter=GroupShuffleSplit(n_splits=args.splits,test_size=.25,random_state=42)
    results=[]
    for i,(tr,te) in enumerate(splitter.split(X,y,groups)):
        reg=RandomForestRegressor(n_estimators=120,min_samples_leaf=2,random_state=42,n_jobs=-1)
        reg.fit(X[tr],y[tr])
        pred=reg.predict(X[te]);mean=np.mean(y[tr]);baseline=np.full(len(te),mean)
        # 그룹 단위 누수를 방지하고 훈련 세트 평균을 기준으로 비교.
        results.append({'split':i+1,'train_routes':len(set(groups[tr])),'test_routes':len(set(groups[te])),
                        'rf_mae':round(float(mean_absolute_error(y[te],pred)),4),'mean_baseline_mae':round(float(mean_absolute_error(y[te],baseline)),4),
                        'rf_better':bool(mean_absolute_error(y[te],pred)<mean_absolute_error(y[te],baseline))})
    r=np.asarray([t['rf_mae'] for t in results]);b=np.asarray([t['mean_baseline_mae'] for t in results]);better=int(sum(t['rf_better'] for t in results))
    report={'user_id':args.user,'rating_count':len(rows),'unique_routes':len(set(groups)),'features':feats,
            'note':'반복 그룹 홀드아웃; 새 실제 사용자 평가를 확보하지 않으면 예측력 검증에 한계. 학습 DB 수정 없음.',
            'splits':args.splits,'rf_mae_mean':round(float(r.mean()),4),'baseline_mae_mean':round(float(b.mean()),4),
            'rf_better_splits':better,'rf_better_share':round(better/args.splits,3),'details':results,
            'caveat':'같은 라벨 경로에 대한 평가 중복 및 가상 데이터의 한계. view_score와 culture_s를 동일시하면 안 됨.'}
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'[RF 재검증] 별점 {len(rows)}개 / 고유 경로 {len(set(groups))}개 / 특징 {len(feats)}개')
    print(f'[RF] 평균 MAE {r.mean():.3f} / 평균값 기준 MAE {b.mean():.3f} / RF가 더 좋은 분할 {better}/{args.splits}')
    print('[저장]',args.out)
if __name__=='__main__':main()
