"""Build the validated, less-zero-dependent 3-group spherical GMM for DrivePick.
Run in same folder as seoul_segments_final.gpkg:
  python build_verified_gmm3.py
Original GPKG, drivepick.db, seoul_road_gmm.sqlite and 4-group candidate are never overwritten.
"""
from __future__ import annotations
from pathlib import Path
from contextlib import closing
import argparse,hashlib,os,sqlite3
import numpy as np,pandas as pd
from sklearn.mixture import GaussianMixture

ROOT=Path(__file__).resolve().parent
INPUT=('green_s','water_s','curve_s','tree_s','smooth_s','culture_s')
ALL=('green_s','water_s','curve_s','straight_s','smooth_s','tree_s','culture_s')
def main():
    pa=argparse.ArgumentParser(); pa.add_argument('--segments',type=Path,default=ROOT/'seoul_segments_final.gpkg');pa.add_argument('--output',type=Path,default=ROOT/'seoul_road_gmm_verified3.sqlite');pa.add_argument('--train',type=int,default=20000);args=pa.parse_args()
    if not args.segments.is_file(): raise FileNotFoundError(args.segments)
    if args.output.exists(): raise FileExistsError(f'기존 모델 보호: {args.output} 이미 존재합니다. 다른 --output 이름을 지정하세요.')
    if args.output.resolve()==args.segments.resolve():raise ValueError('입출력 경로 같음')
    with closing(sqlite3.connect(f'file:{args.segments.resolve().as_posix()}?mode=ro',uri=True)) as source:
        table=source.execute("SELECT table_name FROM gpkg_contents WHERE data_type='features'").fetchone()[0]
        cols=['id','u','v','length',*ALL]
        df=pd.read_sql_query('SELECT '+','.join('"'+c+'"' for c in cols)+' FROM "'+table+'"',source)
    if df[cols].isna().any().any():raise ValueError('원본에 결측값 존재')
    if df.duplicated(['id','u','v']).any():raise ValueError('도로 식별자 중복')
    if not (df.length>0).all():raise ValueError('길이 오류')
    x=df[list(INPUT)].to_numpy('float64')
    if not np.isfinite(x).all() or ((x<0)|(x>1)).any():raise ValueError('점수 범위/유한성 오류')
    rng=np.random.default_rng(20261120)
    tr=rng.choice(len(df),size=min(args.train,len(df)//2),replace=False)
    model=GaussianMixture(n_components=3,covariance_type='spherical',reg_covar=1e-4,max_iter=180,n_init=8,random_state=42).fit(x[tr]); labels=model.predict(x)
    df['cluster']=labels.astype(int)
    target=args.output;target.parent.mkdir(parents=True,exist_ok=True)
    temp=target.with_name(target.stem+'.building.sqlite')
    if temp.exists():raise FileExistsError('이전 임시 파일이 존재합니다: '+str(temp))
    try:
        with closing(sqlite3.connect(temp)) as db:
            db.execute('PRAGMA journal_mode=OFF')
            db.execute('PRAGMA synchronous=OFF')
            db.execute('''CREATE TABLE road_gmm_segments (
              way_id INTEGER NOT NULL,u INTEGER NOT NULL,v INTEGER NOT NULL,length_m REAL NOT NULL,
              green_score REAL NOT NULL,water_score REAL NOT NULL,curve_score REAL NOT NULL,
              straight_score REAL NOT NULL,calm_score REAL NOT NULL,tree_score REAL NOT NULL,
              culture_score REAL NOT NULL,gmm_cluster INTEGER NOT NULL,
              PRIMARY KEY(way_id,u,v)) WITHOUT ROWID''')
            db.execute('CREATE TABLE info (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
            # Do not derive arbitrary original GMM cluster IDs as semantically comparable to this new model.
            db.executemany('INSERT INTO info VALUES (?,?)',[
                ('source_name',args.segments.name),('n_segments',str(len(df))),('gmm_inputs',','.join(INPUT)),
                ('covariance_type','spherical'),('n_clusters','3'),('n_init','8'),('random_state','42'),
                ('fit_seed','20261120'),('training_size',str(len(tr))),
                ('note','Verified3 model; new cluster IDs differ from old GMM; zero dependence reduced, not eliminated; no geographic truth labels')])
            names=['id','u','v','length','green_s','water_s','curve_s','straight_s','smooth_s','tree_s','culture_s','cluster']
            sql='INSERT INTO road_gmm_segments VALUES ('+','.join(['?']*len(names))+')'
            for a in range(0,len(df),20000):
                items=df.iloc[a:a+20000][names].itertuples(index=False,name=None)
                db.executemany(sql,([int(t[0]),int(t[1]),int(t[2]),*[float(y) for y in t[3:11]],int(t[11])] for t in items))
            db.commit()
            check=db.execute('SELECT count(*),min(gmm_cluster),max(gmm_cluster) FROM road_gmm_segments').fetchone()
            if check!=(len(df),0,2):raise RuntimeError(f'행 수 혹은 군집 오류: {check}')
            print('저장 검사:',check,flush=True)
        os.replace(temp,target)
    finally:
        if temp.exists():temp.unlink()
    print('확정 모델:',target,flush=True)
    print('군집 크기:',dict(zip(*np.unique(labels,return_counts=True))),flush=True)
if __name__=='__main__':main()
