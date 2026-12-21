// WGS84 [longitude, latitude]. Approximate local metric projection.
function createPOI(places) {
 const tags=['water','forest','straight','curve','leisure','quiet'];
 const valid=p=>Array.isArray(p)&&p.length===2&&p.every(Number.isFinite)&&p[0]>=124&&p[0]<=132&&p[1]>=33&&p[1]<=39;
 function recommend({route,preferences=[],radius_m=500,limit=5,categories=['cafe','culture','nature','view']}={}){
 if(!Array.isArray(route)||route.length<2||route.length>10000||!route.every(valid))throw Error('경로는 경도, 위도 순서의 한국 좌표 2~10000개가 필요합니다.');
 if(!Array.isArray(preferences)||preferences.length>2||preferences.some(x=>!tags.includes(x))||new Set(preferences).size!==preferences.length||['straight','curve'].every(x=>preferences.includes(x)))throw Error('취향은 최대 2개이며 직선길과 와인딩은 함께 선택할 수 없습니다.');
 if(!Number.isInteger(limit)||limit<1||limit>10||!Number.isFinite(radius_m)||radius_m<50||radius_m>2000||!Array.isArray(categories)||categories.some(x=>!['cafe','culture','nature','view','parking'].includes(x)))throw Error('반경 50~2000m, 결과 1~10개 및 올바른 분류가 필요합니다.');
 const [ox,oy]=route[0],k=111320*Math.cos(oy*Math.PI/180);
 const project=([x,y])=>[(x-ox)*k,(y-oy)*111000],line=route.map(project);
 let total=0,grid=new Map(),cell=x=>Math.floor(x/1000);
 for(let i=1;i<line.length;i++){
 const [x,y]=line[i-1],[u,v]=line[i],dx=u-x,dy=v-y,l=Math.hypot(dx,dy);
 if(!l)continue;
 if(l>5000||total+l>600000)throw Error('실제 도로의 상세 좌표를 사용해 주세요. 구간 최대 5km, 전체 최대 600km입니다.');
 const seg={x,y,dx,dy,l,start:total};total+=l;
 for(let a=cell(Math.min(x,u)-radius_m);a<=cell(Math.max(x,u)+radius_m);a++)
 for(let b=cell(Math.min(y,v)-radius_m);b<=cell(Math.max(y,v)+radius_m);b++){
 const key=a+','+b;if(!grid.has(key))grid.set(key,[]);grid.get(key).push(seg)
 }}
 if(!total)throw Error('길이가 0인 경로입니다.');
 const pool=[];
 for(const p of places){
 if(!categories.includes(p.category))continue;
 const [x,y]=project([p.lon,p.lat]);const nearby=grid.get(cell(x)+','+cell(y));if(!nearby)continue;
 let best=Infinity,at=0;
 for(const s of nearby){
 const a=x-s.x,b=y-s.y,t=Math.max(0,Math.min(1,(a*s.dx+b*s.dy)/(s.l*s.l))),d=(a-t*s.dx)**2+(b-t*s.dy)**2;
 if(d<best){best=d;at=s.start+t*s.l}
 }
 const dist=Math.sqrt(best);if(dist>radius_m)continue;
 const {name,category:c}=p;
 const water=/강변|수변|호수|폭포|한강|두물머리|물의정원|팔당|강공원|나루|강길/.test(name);
 const forest=/숲|산림|수목|휴양림|생태|자연|산성|둘레길/.test(name);
 const value={water:water?1:c==='view'?.45:0,forest:forest?1:c==='nature'?.58:0,leisure:c==='culture'?1:c==='cafe'?.82:.1,quiet:c==='nature'?.85:c==='view'?.6:0,straight:c==='view'?.85:c==='cafe'?.4:0,curve:c==='view'?1:forest?.75:c==='cafe'?.35:0};
 const affinity=preferences.length?preferences.reduce((t,f)=>t+value[f],0)/preferences.length:0;
 const score=affinity*.48+.26*(1-dist/radius_m)+.12*(1-Math.min(1,p.road_m/300))+(c==='cafe'?0:.12)+(water||forest?.08:0);
 pool.push({p,dist,at,score})
 }
 const chosen=[],names=new Set(),counts={};let spacing=Math.min(1800,total/(limit*1.8));
 for(const gap of [spacing,Math.min(spacing,250)]){
 while(chosen.length<limit){
 let win=null,best=-Infinity;
 for(const o of pool){
 const {p,at,score}=o;
 if(names.has(p.name)||chosen.some(q=>Math.abs(q.at-at)<gap||Math.hypot((q.p.lon-p.lon)*k,(q.p.lat-p.lat)*111000)<150))continue;
 const spacingBonus=chosen.length?Math.min(1,Math.min(...chosen.map(q=>Math.abs(q.at-at)))*limit/total):0;
 const adjusted=score+spacingBonus*.15-(counts[p.category]||0)*.13;
 if(adjusted>best){best=adjusted;win=o}
 }
 if(!win)break;
 chosen.push(win);names.add(win.p.name);counts[win.p.category]=(counts[win.p.category]||0)+1;
 }}
 return {route_m:Math.round(total),candidate_count:pool.length,places:chosen.sort((a,b)=>a.at-b.at).map(({p,dist,at})=>({...p,distance_from_route_m:Math.round(dist),along_route_m:Math.round(at),parking:null,vehicle_access:null,map_url:'https://map.kakao.com/link/map/'+encodeURIComponent(p.name)+','+p.lat+','+p.lon}))}
 }
 return recommend
}
if(typeof module!=='undefined')module.exports=createPOI;
