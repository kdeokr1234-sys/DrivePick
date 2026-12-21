from lookup import *
import pyogrio as io,geopandas as gp,shapely as sh,json,math
g=io.read_dataframe(D/'total_poi.gpkg')
gg=pd.read_csv(root/'경기도명소현황.csv',encoding='cp949')
regions=io.read_dataframe(root/'gg_east/data/gg_region.gpkg',layer='sigungu').to_crs(4326)
sel=gg[gg.시군명.isin(regions.name)]
road=io.read_dataframe(root/'공유1/total_segments.gpkg',columns=['highway'])
tree=sh.STRtree(road[~road.highway.isin(['motorway','motorway_link','trunk','trunk_link'])].geometry.values)
from pyproj import Transformer
tf=Transformer.from_crs(4326,5186,always_xy=True)
def norm(t):return re.sub(r'[\W_]+','',t.lower())
old={}
for t in g.itertuples():old.setdefault(norm(t.name),[]).append(t)
adds=[];audit=[]
def add(pid,name,x,y,source,area,addr,kind,cat,url=''):
 if pd.isna(x) or pd.isna(y):return '좌표 없음'
 p=sh.Point(*tf.transform(x,y))
 m=p.distance(tree.geometries[tree.nearest(p)])
 if norm(name) in old:
  near=min(math.hypot((x-t.lon)*88000,(y-t.lat)*111000) for t in old[norm(name)])
  if near<600:return '기존 동명 장소 유지'
  return '동명 위치 확인 필요'
 if m>700:return '일반도로 700m 초과'
 if source=='서울관광' and not (126.76<=x<=127.19 and 37.41<=y<=37.70):return '서울권 범위 밖'
 if source=='경기명소' and not regions.loc[regions.name==area].intersects(sh.Point(x,y)).any():return '시군 경계 확인'
 adds.append(dict(poi_id=pid,name=name,kind=kind,category=cat,source=source,area=area,address=addr,lon=round(x,7),lat=round(y,7),road_m=round(m,1),info_url=url,geometry=sh.Point(x,y)))
 return '추가'
m=a.merge(coords(),on='key',how='left')
for i,t in m.iterrows():
 name=t.상호명.strip()
 if t.buildings!=1:status='좌표 미확정'
 elif not re.search('박물관|미술관|공연장|공방|전시|미술|국악|야구장|극장|예술의전당|문화회관|아트센터|문화공간|갤러리|광장|문화거리|아쿠아리움|한강공원|철길|블루스퀘어|문화원|올림픽주경기장|수목원|전망대|도서관',name) or re.search('폐업|예정|사진관|공사중|폐관|[?]',name):status='주제 선별 보류'
 else:status=add('visitseoul-'+str(t.고유번호),name,t.lon,t.lat,'서울관광','서울권',t.신주소.strip(),'문화·체험','culture',t.콘텐츠URL.split('?')[0])
 audit.append(['서울',name,status])
for i,t in sel.iterrows():
 name=t.명소명.strip()
 if '폐관' in name:status='폐관 표기'
 elif name in ['두물머리','자라섬','미사리경정공원']:status='유사 명칭 기존 장소 유지'
 else:
  nature=bool(re.search('공원|휴양림|수목원|청평호|유명산',name))
  status=add('gg2021-'+str(i),name,t.정제WGS84경도,t.정제WGS84위도,'경기명소',t.시군명,t.정제지번주소,'자연명소' if nature else '관광명소','nature' if nature else 'culture')
 audit.append(['경기',name,status])
q=pd.DataFrame(audit,columns=['자료','장소명','처리'])
print(q.groupby(['자료','처리']).size());print(q[q.자료=='경기'].to_string(index=False))
q.to_csv(D/'review.csv',index=False,encoding='utf-8-sig')
g['info_url']=''
merged=gp.GeoDataFrame(pd.concat([g,gp.GeoDataFrame(adds,crs=4326)],ignore_index=True),crs=4326)
assert merged.poi_id.is_unique
print(len(merged))
io.write_dataframe(merged,D/'poi_plus.gpkg',layer='poi_plus',driver='GPKG')
io.write_dataframe(merged,D/'poi_plus.geojson',driver='GeoJSON')
(D/'places_plus.json').write_text(json.dumps(merged.drop(columns='geometry').to_dict('records'),ensure_ascii=False,separators=(',',':'),allow_nan=False),encoding='utf8')
