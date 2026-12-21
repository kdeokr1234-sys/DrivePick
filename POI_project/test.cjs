const fs=require('node:fs'),assert=require('node:assert/strict'),routes=require('./data/routes.json'),places=require('./data/places_plus.json'),find=require('./poi.js')(places);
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

