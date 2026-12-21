const fs=require('node:fs'),assert=require('node:assert/strict'),routes=require('./data/routes.json'),places=require('./data/places_plus.json'),find=require('./parking.js')(require('./data/places_plus.json'),require('./data/parking.json'),require('./data/forecast.json'));
assert.equal(routes.length,50);assert.equal(new Set(places.map(p=>p.poi_id)).size,places.length);
const report=[],cases=[[],['water','forest'],['leisure'],['quiet','curve'],['straight']];
for(const trip of routes){
 for(const preferences of cases){
 const result=find({route:trip.route,preferences});
 const list=result.places;
 assert.ok(list.length<=5&&list.every((p,i)=>p.distance_from_route_m<=500&&p.along_route_m<=result.route_m&&(!i||p.along_route_m>=list[i-1].along_route_m)));
 assert.equal(new Set(list.map(p=>p.name)).size,list.length);
 report.push({dest:trip.dest,leg:trip.leg,mode:trip.mode,preferences,...result});
 }}
for(const r of [[],[[37,127],[38,127]],[[127,37],[127,37]]])assert.throws(()=>find({route:r}));
assert.throws(()=>find({...routes[0],preferences:['straight','curve']}));
assert.equal(find({...routes[0],categories:[]}).places.length,0);
const api=require('./server.cjs');
api.listen(0,'127.0.0.1',async()=>{try{
 const call=body=>fetch('http://127.0.0.1:'+api.address().port+'/api/poi',{method:'POST',body:JSON.stringify(body)});
 const res=await call(routes[0]);assert.equal(res.status,200);assert.deepEqual(await res.json(),find(routes[0]));
 assert.equal((await call({route:[]})).status,400);
 const page=fs.readFileSync(__dirname+'/demo.html','utf8');new Function(page.split('<script>')[1].split('</script>')[0]);
 console.log('API 200/400 OK, routes',routes.length,'tests',report.length,'total',report.reduce((s,r)=>s+r.places.length,0),'min',Math.min(...report.map(r=>r.places.length)));
 if(process.argv[2])fs.writeFileSync(process.argv[2],JSON.stringify(report));
}finally{api.close()}});
const lots=require('./data/parking.json'),model=require('./data/forecast.json');
for(const lot of lots){
 if(lot.area!=='서울')assert(!model[lot.id]);
 for(const v of model[lot.id]||[])if(v)assert(v[0]>=0&&v[0]<=v[1]&&v[1]<=v[2]&&v[2]<=lot.capacity)
}
for(const lot of lots.filter(l=>l.area!=='서울'||model[l.id])){
 const [x,y]=lot.points[0],r=find({route:[[x,y],[x+.001,y]],radius_m:100},Date.parse('2026-12-20T15:01Z'));
 if(lot.area!=='서울')assert(!JSON.stringify(r).includes('forecast'));
 else if(r.parking_on_route.some(p=>p.id===lot.id))assert.equal(r.parking_on_route.find(p=>p.id===lot.id).forecast.hour_kst,0)
}
