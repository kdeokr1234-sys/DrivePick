"""기존 실도로 후보 경로 JSON의 GMM 군집 구성만 4군집 후보 DB로 다시 계산.
기존 JSON/기존 SQLite/RF 예상 별점을 수정하지 않음.
사용법: python integrate_gmm4_routes.py
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sqlite3

ROOT=Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--routes',type=Path,default=ROOT/'real_route_recommendations.json')
    p.add_argument('--gmm-db',type=Path,default=ROOT/'seoul_road_gmm_spherical4_candidate.sqlite')
    p.add_argument('--output',type=Path,default=ROOT/'real_route_recommendations_gmm4.json')
    p.add_argument('--allow-unmatched',action='store_true',help='도로 매칭 실패 구간을 리포트만 하고 결과에서 제외 (기본: 실패 시 중단)')
    args=p.parse_args()
    if args.output.resolve()==args.routes.resolve(): raise SystemExit('원본 JSON을 덮어쓸 수 없습니다. --output을 다르게 지정하세요.')
    if args.output.exists(): raise SystemExit(f'출력 파일이 이미 있습니다: {args.output} (기존 결과 보호)')
    if not args.routes.is_file() or not args.gmm_db.is_file(): raise SystemExit('경로 JSON 또는 4군집 DB가 없습니다. 같은 폴더에 복사했는지 확인하세요.')
    data=json.loads(args.routes.read_text(encoding='utf-8'))
    if not data.get('routes'): raise SystemExit('경로 JSON에 routes 목록이 없습니다.')
    url=f'file:{args.gmm_db.resolve().as_posix()}?mode=ro'
    with sqlite3.connect(url,uri=True) as db:
        info=dict(db.execute('SELECT key,value FROM info'))
        if info.get('n_clusters')!='4' or info.get('covariance_type')!='spherical':
            raise SystemExit(f'잘못된 GMM DB입니다 (n_clusters={info.get("n_clusters")}, covariance_type={info.get("covariance_type")})')
        total=db.execute('SELECT COUNT(*) FROM road_gmm_segments').fetchone()[0]
        missing=[]; out=[]
        for route in data['routes']:
            weight=defaultdict(float); length_sum=0.; segments=[]
            for seg in route['segments']:
                key=seg['road_id'].split(':')
                if len(key)!=3: raise SystemExit(f'잘못된 road_id: {seg["road_id"]}')
                way,u,v=map(int,key)
                row=db.execute('SELECT gmm_cluster FROM road_gmm_segments WHERE way_id=? AND u=? AND v=?',(way,u,v)).fetchone()
                if row is None: row=db.execute('SELECT gmm_cluster FROM road_gmm_segments WHERE way_id=? AND u=? AND v=?',(way,v,u)).fetchone()
                if row is None:
                    missing.append({'route':route.get('preset'),'road_id':seg['road_id']});continue
                cluster=int(row[0]);ll=float(seg['length_m']);length_sum+=ll
                weight[cluster]+=ll
                segments.append({**seg,'cluster':cluster})
            if length_sum<=0:raise SystemExit('일치하는 경로 구간이 없습니다. 도로망 버전을 확인하세요.')
            new=dict(route)
            new['gmm_cluster_shares']={str(k):round(weight.get(k,0)/length_sum,5) for k in range(4)}
            new['segments']=segments
            new['gmm_matched_length_m']=round(length_sum,2)
            out.append(new)
        if missing and not args.allow_unmatched:
            print('매칭 실패 구간 예시:',missing[:5]);raise SystemExit(f'{len(missing)}개 구간의 DB 매칭 실패. 4군집 DB와 경로 JSON의 도로망 버전 확인 필요. 출력하지 않았습니다.')
    result={**data,'routes':out,'gmm_model':{'name':'spherical4','database':args.gmm_db.name,'n_clusters':4,'db_road_count':total,'source_sha256':info.get('source_sha256'),'note':'RF 점수와 경로는 기존 그대로 유지. GMM 군집 비율만 4군집 DB로 재계산.'},'unmatched_segments':missing}
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'[완료] 4군집 GMM 연동: {len(out)}개 경로 / DB 도로 {total:,}개')
    for route in out:
        print(f"  {route.get('preset')}: {route['gmm_cluster_shares']} / RF 예상 별점(기존)={route.get('estimated_stars')}")
    print(f'[저장] {args.output}')
    print('[주의] RF 별점은 재학습되지 않았으며 GMM 군집 비율은 현재 RF 입력에 포함되지 않습니다.')
if __name__=='__main__':main()
