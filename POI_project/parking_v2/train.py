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
lots=json.loads((D/'parking.json').read_text(encoding='utf8'))
hour=load(files[4]);month=load(files[5])
for df in [hour,month]:
 for k in ['입차대수','출차대수','주차면수']:df[k]=pd.to_numeric(df[k])
hour['date']=pd.to_datetime(hour.시간대)
assert not hour.duplicated(['주차장명','date']).any()
out={};stats=[];check=[]
for name,f in hour.groupby('주차장명'):
 match=[x for x in lots if x['name'].replace(' 공영주차장(시)','').replace('종묘주차장','종묘')==name and x['capacity']]
 if len(match)!=1:continue
 lot=match[0];cap=lot['capacity'];hc=int(f.주차면수.mode()[0])
 if lot['area']!='서울':continue
 if abs(cap/hc-1)>.05:continue
 agg=f.groupby(f.시간대.str[:7])[['입차대수','출차대수']].sum()
 ma=month[month.주차장명==name].set_index('시간대')[['입차대수','출차대수']].reindex(agg.index)
 same=(agg==ma).all(axis=1)
 days=[]
 for dt,g in f.sort_values('date').groupby(f.date.dt.normalize()):
  if len(g)!=24 or g.입차대수.sum()+g.출차대수.sum()==0 or (g.주차면수!=hc).any():continue
  cum=np.r_[0,(g.입차대수-g.출차대수).to_numpy().cumsum()]
  if np.ptp(cum)>hc:continue
  # possible initial occupancy between -min(cum) and capacity-max(cum)
  use=(cum[:-1]+cum[1:])/2
  lo=(cum.max()-use)/hc;hi=(hc+cum.min()-use)/hc
  days.append((dt,lo,hi))
 def get(ds):
  if len(ds)<8:return None
  lo=np.stack([d[1] for d in ds]);hi=np.stack([d[2] for d in ds])
  return np.array([np.quantile(lo,.25,axis=0),np.median((lo+hi)/2,axis=0),np.quantile(hi,.75,axis=0)]).T
 buckets=[]
 for week in range(7):
  ds=[d for d in days if d[0].weekday()==week]
  train=get([d for d in ds if d[0]<pd.Timestamp('2026-06-01')])
  if train is not None:
   for d in ds:
    if d[0]>=pd.Timestamp('2026-06-01'):check.extend(abs(train[:,1]-(d[1]+d[2])/2))
  val=get(ds)
  buckets.extend([None]*24 if val is None else [list(map(int,np.rint(x*cap)))+[len(ds)] for x in val])
 if any(buckets):out[lot['id']]=buckets
 stats.append([name,hc,cap,len(days),int(same.sum()),len(agg),sum(x is not None for x in buckets)])
(D/'forecast.json').write_text(json.dumps(out,separators=(',',':')),encoding='utf8')
pd.DataFrame(stats,columns=['주차장','통계면수','안내면수','유효일','월합계일치','월수','예측시간대']).to_csv(D/'forecast_check.csv',encoding='utf-8-sig',index=False)
print(len(out),len(check),np.mean(check),sum(z[4] for z in stats),sum(z[5] for z in stats))
print(stats)
