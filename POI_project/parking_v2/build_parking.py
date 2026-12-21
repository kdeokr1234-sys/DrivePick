from pathlib import Path
import pandas as pd, numpy as np,json,re
import sys,zipfile
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parents[2]
D=Path(__file__).resolve().parent/'data';D.mkdir(exist_ok=True)
def load(f):
 for enc in ['utf-8-sig','cp949']:
  try:return pd.read_csv(f,encoding=enc,dtype=str).fillna('')
  except UnicodeError:pass
files=[next((root/'공영주차장').glob('*'+k+'*.csv')) for k in ['남양주시','가평군','강북구','서울시 공영주차장 안내','시간별','월별','강남구','용산구','마포구']]
import geopandas as gp
from collections import defaultdict,Counter
import pyogrio
idx=defaultdict(set)
def key(x):return re.sub(r'\s+','',re.sub(r'-0$','',str(x).strip()))
def register(f):
 for b in pd.read_csv(f,usecols=['지번주소','도로명주소','경도','위도','시군구명'],chunksize=100000):
  b=b[b.시군구명.isin(['남양주시'])] if '남양주시' in b.시군구명.values else b
  for parcel,road,x,y in b[['지번주소','도로명주소','경도','위도']].drop_duplicates().itertuples(index=False,name=None):
   if not (126<x<128 and 37<y<39):continue
   for a in (parcel,road):
    if str(a).startswith(('서울특별시','경기도 남양주시')):idx[key(a)].add((round(x,6),round(y,6)))
z=zipfile.ZipFile(next((root/'gg_east/raw').glob('*20260930.zip')))
register(z.open(next(k for k in z.namelist() if '서울' in k)))
register(next((root/'gg_east/raw/_store').glob('*경기*csv')))
lots=[];skip=[];stats=Counter()
def addr(a,pre):return a if a.startswith(('서울','경기')) else pre+' '+a
def tm(x):return x[:2]+':'+x[2:] if len(x)==4 else x
def norm(a):return re.sub('공영|주차장|[()시구 ]','',a)
for i in [1,6,7,3,0,2,8]:
 f=files[i];a=load(f)
 if i==3:a=a[a.운영구분명.str.startswith('시간제')]
 for k,g in (a.groupby('주차장코드') if i==3 else a.groupby(a.index)):
  r=g.iloc[0];name=r.주차장명.strip()
  if not name:continue
  loc='';fee='';cap='';hours='';price='';mins='';area='서울';points=[]
  if i in [1,6,7]:
   area='가평군' if i==1 else '서울';loc=r.소재지도로명주소 or r.소재지지번주소;fee=r.요금정보;cap=r.주차구획수;hours=r.평일운영시작시각+'–'+r.평일운영종료시각;price=r.주차기본요금;mins=r.주차기본시간
  if i==3:
   loc=addr(r.주소,'서울특별시');fee=r.유무료구분명;cap=r['총 주차면'] if len(g)==1 else '';hours=tm(r.iloc[15])+'–'+tm(r.iloc[16]);price=r['기본 주차 요금'];mins=r['기본 주차 시간(분 단위)']
  if i==0:loc=addr(r.위치,'경기도 남양주시');area='남양주시';cap=r.주차면수
  if i==2:loc=addr(r.소재지,'서울특별시 강북구');cap=r.구획수
  if i==8:loc=addr(r.위치,'서울특별시 마포구');cap=r.주차대수
  if '경도' in g:
   points=sorted(set((round(float(x),7),round(float(y),7)) for x,y in zip(g.경도,g.위도) if x and y and 126.7<float(x)<128 and 37.3<float(y)<38.1))
  approx=not points
  if approx and len(idx[key(loc)])==1:points=list(idx[key(loc)])
  if not points:skip.append([f.name,name,loc,'좌표 미확정']);continue
  if any(o['area']==area and (key(o['address'])==key(loc) or norm(o['name'])==norm(name)) and min(np.hypot((x-u)*88000,(y-v)*111000) for x,y in points for u,v in o['points'])<100 for o in lots):
   skip.append([f.name,name,loc,'중복 후보']);continue
  lot=dict(id=f'p{i}-{k}',name=name,area=area,address=loc,capacity=int(float(cap)) if cap and float(cap)>0 else None,fee=fee or '요금 미확인',weekday=hours if hours not in ['–','00:00–00:00'] else '',base=(mins+'분 '+price+'원') if price and mins and float(mins)>0 and float(price)>0 else '',approx=approx,points=points,source=f.name)
  lots.append(lot);stats[(area,approx)]+=1
print(stats,len(lots),len(skip))
(D/'parking.json').write_text(json.dumps(lots,ensure_ascii=False,allow_nan=False,separators=(',',':')),encoding='utf8')
pd.DataFrame(skip,columns=['자료','이름','주소','사유']).to_csv(D/'parking_review.csv',index=False,encoding='utf-8-sig')
t=pd.DataFrame(lots).explode('points');geo=gp.GeoDataFrame(t.drop(columns='points'),geometry=gp.points_from_xy(t.points.str[0],t.points.str[1]),crs=4326)
pyogrio.write_dataframe(geo,D/'parking.gpkg',layer='parking',driver='GPKG')
print(len(geo))
