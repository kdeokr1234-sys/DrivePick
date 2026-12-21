function createDrivePick(places,lots,model){
 const factory=typeof module==='undefined'?createPOI:require('./poi.js');
 const points=lots.filter(l=>!l.name.includes('거주자우선')).flatMap(({points,...lot})=>points.map(([lon,lat])=>({...lot,lon,lat,category:'parking',kind:'공영주차장',road_m:0,poi_id:lot.id})));
 const find=factory(places),search=factory(points);
 return (opts,now=Date.now())=>{
 const result=find(opts);
 const d=new Date(+now+32400000),hour=d.getUTCHours(),slot=((d.getUTCDay()+6)%7)*24+hour;
 function decorate(p){
 const v=p.area==='서울'?model[p.id]?.[slot]:null;
 return v?{...p,forecast:{hour_kst:hour,low:v[0],estimated_free:v[1],high:v[2],samples:v[3],live:false}}:p
 }
 result.parking_on_route=search({route:opts.route,radius_m:opts.radius_m,categories:['parking']}).places.map(decorate);
 for(const p of result.places){
 const seen=new Set();
 p.nearby_parking=points.filter(q=>q.area!=='서울'||p.area==='서울권').map(q=>({...q,straight_m:Math.round(Math.hypot((q.lon-p.lon)*88000,(q.lat-p.lat)*111000))})).filter(q=>q.straight_m<=500).sort((a,b)=>a.straight_m-b.straight_m).filter(q=>!seen.has(q.id)&&seen.add(q.id)).slice(0,2).map(decorate)
 }
 return result
 }
}
if(typeof module!=='undefined')module.exports=createDrivePick;
