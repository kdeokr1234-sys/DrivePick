from pathlib import Path
import os,sys,re,json,osmium,pyogrio as io,shapely as sh,geopandas as gp,numpy as np
from scipy.spatial import cKDTree
D=Path(__file__).resolve().parent/'data';D.mkdir(exist_ok=True)
os.chdir(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else D.parent.parent)
def save(file,data):(D/file).write_text(json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False),encoding='utf8')
region=io.read_dataframe('gg_east/data/gg_region.gpkg',layer='sigungu').to_crs(4326)
rules={'tourism':{'museum':'박물관','gallery':'미술관','attraction':'관광명소','viewpoint':'전망대','theme_park':'테마파크','zoo':'동물원','aquarium':'수족관'},'historic':{'castle':'성곽','palace':'궁궐','archaeological_site':'유적지','city_gate':'성문','ruins':'유적지'},'leisure':{'park':'공원','nature_reserve':'자연보호구역','garden':'정원'},'natural':{'waterfall':'폭포','beach':'해변'},'waterway':{'waterfall':'폭포'},'amenity':{'cafe':'카페'}}
tags=[(k,t) for k,v in rules.items() for t in v]
pbf='south-korea-261104.osm.pbf'
data=[]
for o in osmium.FileProcessor(pbf).with_locations('sparse_mem_array').with_filter(osmium.filter.TagFilter(*tags)):
 if o.is_relation() or o.tags.get('access') in ('no','private','military'):continue
 name=(o.tags.get('name:ko') or o.tags.get('name') or '').strip()
 if not name or re.search('예정|공사중|공사 중|폐업|폐관|폐점|폐쇄|화장실|어린이공원|소공원|놀이터|아파트단지',name):continue
 if o.is_node():p=sh.Point(o.location.lon,o.location.lat);typ='node'
 else:
  if not o.is_closed() or len(o.nodes)<4 or not all(i.location.valid() for i in o.nodes):continue
  p=sh.Polygon([(i.lon,i.lat) for i in o.nodes]).representative_point();typ='way'
 if not(126.76<=p.x<=127.96 and 37.1<=p.y<=38.02):continue
 cat=next(v[o.tags[k]] for k,v in rules.items() if o.tags.get(k) in v)
 data.append((f'osm-{typ}-{o.id}',name,cat,'OSM',o.tags.get('addr:full',''),p))
print('osm',len(data),flush=True)
for row in io.read_dataframe('gg_east/data/gg_cafes.gpkg',fid_as_index=True).to_crs(4326).itertuples():
 if isinstance(row.상호명,str) and row.상호명.strip():
  data.append((f'sbiz-{row.Index}',row.상호명.strip(),'카페','상가정보',row.도로명주소,row.geometry))
g=gp.GeoDataFrame(data,columns=['poi_id','name','kind','source','address','geometry'],crs=4326)
g['area']=''
g.loc[g.geometry.x.between(126.76,127.19)&g.geometry.y.between(37.41,37.70),'area']='서울권'
for row in region.itertuples():g.loc[g.intersects(row.geometry),'area']=row.name
g=g[(g['area']!='')&~((g['area']=='서울권')&(g.source=='상가정보'))].copy()
g['category']=g.kind.map(lambda k:'cafe' if k=='카페' else 'view' if k=='전망대' else 'nature' if k in ['공원','정원','폭포','자연보호구역','해변'] else 'culture')
g['address']=g.address.fillna('')
g['lon']=g.geometry.x.round(7);g['lat']=g.geometry.y.round(7)
g=g.sort_values(['source','poi_id'],ascending=[False,True]).reset_index(drop=True)
roads=io.read_dataframe('공유1/total_segments.gpkg',columns=['highway'])
assert roads.crs.to_epsg()==5186
road=roads[~roads.highway.isin(['motorway','motorway_link','trunk','trunk_link'])]
pts=g.to_crs(5186).geometry.values
ii,dd=sh.STRtree(road.geometry.values).query_nearest(pts,return_distance=True,all_matches=False)
g['road_m']=np.nan;g.loc[ii[0],'road_m']=np.round(dd,1)
drop=set(g.index[g.road_m>700])
norm=g.name.str.lower().str.replace(r'[\W_]+','',regex=True).tolist()
for i,j in sorted(cKDTree(sh.get_coordinates(pts)).query_pairs(100)):
 if norm[i]==norm[j] and i not in drop:drop.add(j)
g=g.drop(index=list(drop)).reset_index(drop=True)
assert g.poi_id.is_unique and not g.isna().any().any()
print(g.groupby(['category','source']).size(),g['area'].value_counts(),flush=True)
io.write_dataframe(g,D/'total_poi.gpkg',layer='total_poi',driver='GPKG')
io.write_dataframe(g,D/'total_poi.geojson',driver='GeoJSON')
save('places.json',g.drop(columns='geometry').to_dict('records'))
f=io.read_dataframe('gg_east/data/route_jamsil_5.gpkg',layer='route').to_crs(4326)
routes=[]
for (dest,mode,leg),part in f.groupby(['dest','preset','leg']):
 part=part.sort_values('step')
 lines=part.geometry.to_list()
 pts=[]
 for line in lines:
  xy=list(line.coords)
  if pts and sh.Point(pts[-1]).distance(sh.Point(xy[-1]))<sh.Point(pts[-1]).distance(sh.Point(xy[0])):xy.reverse()
  pts.extend(xy)
 xy=sh.get_coordinates(sh.LineString(pts).simplify(.00001)).round(7)
 routes.append(dict(dest=dest,mode=mode,leg=leg,route=xy.tolist(),km=round(part.length_m.sum()/1000,2)))
save('routes.json',routes)
from shapely.geometry import box
bbox=box(127.065,37.39,127.71,37.86)
def geom(frame,tol):
 a=frame.to_crs(4326).geometry
 a=a[a.intersects(bbox)].simplify(tol)
 return [sh.get_coordinates(v).round(5).tolist() for v in a if len(sh.get_coordinates(v))>1]
main=roads[roads.highway.isin(['primary','secondary','motorway','trunk'])]
major=sh.line_merge(sh.MultiLineString(main.geometry.tolist()))
rd=gp.GeoDataFrame(geometry=list(sh.get_parts(major)),crs=5186)
water=io.read_dataframe('gg_east/data/gg_water.gpkg');water=water[water['area']>15000]
save('context.json',dict(roads=geom(rd,.00014),water=geom(water,.00008)))



