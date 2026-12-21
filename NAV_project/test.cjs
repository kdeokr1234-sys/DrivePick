// node test.cjs — 길안내 핵심 기능 시험 (잠실 왕복 50개 경로 + 프론트 시안 저장 경로 + 인공 경로)
const assert = require('node:assert/strict'), createNav = require('./nav.js'), routes = require('./data/test_routes.json');
const preview = require('./data/preview_routes.json'), rebuilt = require('./data/test_routes_rebuilt.json');   // python check_nav_segments.py 로 만듦
let T = 1_700_000_000_000; const nav = createNav({ now: () => T });

// 경로 위 거리 s 지점 (+수직 오프셋 m) 의 [경도, 위도]
function walker(route) {
  const lats = route.map(p => p[1]), lon0 = route[0][0], lat0 = (Math.min(...lats) + Math.max(...lats)) / 2, kx = Math.cos(lat0 * Math.PI / 180) * 111320, ky = 110574;
  const xy = route.map(p => [(p[0] - lon0) * kx, (p[1] - lat0) * ky]), cum = [0];
  for (let i = 1; i < xy.length; i++) cum.push(cum[i - 1] + Math.hypot(xy[i][0] - xy[i - 1][0], xy[i][1] - xy[i - 1][1]));
  return {
    total: cum.at(-1), cum,
    at(s, off = 0, nx = 0, ny = 0) {
      let i = 1; while (i < cum.length - 1 && cum[i] < s) i++;
      const L = cum[i] - cum[i - 1] || 1, t = Math.max(0, Math.min(1, (s - cum[i - 1]) / L));
      const dx = (xy[i][0] - xy[i - 1][0]) / L, dy = (xy[i][1] - xy[i - 1][1]) / L;
      const x = xy[i - 1][0] + t * (xy[i][0] - xy[i - 1][0]) - dy * off + nx, y = xy[i - 1][1] + t * (xy[i][1] - xy[i - 1][1]) + dx * off + ny;
      return { lon: x / kx + lon0, lat: y / ky + lat0 };
    }
  };
}
let seed = 1; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const gauss = s => s * Math.sqrt(-2 * Math.log(rnd() + 1e-12)) * Math.cos(2 * Math.PI * rnd());

// 왕복(순환) 경로 = 가는 길 + 오는 길
const loops = [];
for (const go of routes.filter(r => r.leg === '가는 길')) {
  const back = routes.find(r => r.dest === go.dest && r.preset === go.preset && r.leg === '오는 길');
  const n = go.route.length - 1;
  loops.push({ name: `${go.dest} ${go.preset} 왕복`, route: go.route.concat(back.route.slice(1)),
    segments: go.segments.concat(back.segments.map(s => ({ ...s, from_index: s.from_index + n, to_index: s.to_index + n }))) });
}

const stat = { trips: 0, fixes: 0, off: 0, maxLag: 0, lags: [], turns: {}, arrivedEarly: 0 };
// 1. 50개 편도 + 25개 왕복 + 프론트 시안 저장 경로 22개(coords [위도,경도] 경로 카드 그대로)를 GPS 오차(σ 8m)로 시속 54km 주행
const trips = [...routes.map(r => ({ name: `${r.dest} ${r.preset} ${r.leg}`, route: r.route, body: { route: r.route, segments: r.segments }, loop: false })),
  ...loops.map(l => ({ ...l, body: { route: l.route, segments: l.segments }, loop: true })),
  ...preview.map(p => ({ name: '시안 ' + p.id, route: p.coords.map(([a, b]) => [b, a]), body: { route: p }, loop: p.mode === 'loop' }))];
for (const trip of trips) {
  const st = nav.start(trip.body);
  assert.equal(st.turn_info, 'road');
  if (trip.name.startsWith('시안')) assert.equal(st.route_id, trip.body.route.id);
  for (const m of st.maneuvers) { stat.turns[m.type] = (stat.turns[m.type] || 0) + 1; assert.ok(m.at_m > 0 && m.at_m < st.total_m + 1); }
  assert.equal(st.loop, trip.loop, trip.name + ' 순환 판정');
  assert.ok(st.duration_s > 0);
  const w = walker(trip.route); let prev = null, s = 0, arrived = false;
  for (s = 0; s <= w.total + 25; s += 25) {
    T += 25 / 15 * 1000;
    const p = w.at(Math.min(s, w.total), 0, gauss(8), gauss(8));
    const u = nav.update({ session_id: st.session_id, ...p, accuracy_m: 10, speed_mps: 15 });
    stat.fixes++;
    if (u.status === 'off_route') { stat.off++; console.log('  이탈 오판:', trip.name, Math.round(s), 'm 지점, 경로까지', u.distance_from_route_m, 'm, 진행', u.progress_m); }
    if (u.status === 'arrived') { arrived = true; if (s < w.total - 150) { stat.arrivedEarly++; console.log('  이른 도착:', trip.name, Math.round(s), '/', Math.round(w.total), 'm, 진행', prev && prev.progress_m); } break; }
    assert.ok(!prev || u.progress_m >= prev.progress_m, '진행 거리는 뒤로 안 감');
    assert.ok(!prev || u.remaining_m <= prev.remaining_m);
    assert.ok(u.remaining_s == null || u.remaining_s >= 0);
    const lag = Math.abs(u.progress_m - Math.min(s, w.total)); stat.lags.push(lag); if (lag > stat.maxLag) { stat.maxLag = lag; stat.worst = `${trip.name} ${Math.round(s)}m 지점`; }
    if (u.next && u.next.type !== 'arrive') assert.ok(u.next.distance_m > 0);
    prev = u;
  }
  assert.ok(arrived, trip.name + ' 도착 판정');
  const e = nav.end({ session_id: st.session_id });
  assert.equal(e.arrived, true);
  assert.throws(() => nav.update({ session_id: st.session_id, lat: 37.5, lon: 127 }), /session_id/);
  stat.trips++;
}
assert.equal(stat.off, 0, '오차 8m 주행에서 이탈 오판 없음');
assert.equal(stat.arrivedEarly, 0, '도착 전에 도착 판정 없음');
stat.lags.sort((a, b) => a - b); stat.p99 = stat.lags[Math.floor(stat.lags.length * 0.99)];
assert.ok(stat.p99 < 30 && stat.maxLag < 100, `진행 거리 오차 99% ${stat.p99}m · 최대 ${stat.maxLag}m`);

// 2. 왕복: 출발 직후(출발지=도착지 근처)에는 도착 아님
const L = loops[0], w = walker(L.route);
let st = nav.start({ route: L.route, segments: L.segments });
let u = nav.update({ session_id: st.session_id, ...w.at(5), accuracy_m: 8 });
assert.equal(u.status, 'on_route'); assert.ok(u.remaining_m > w.total - 50);

// 3. 튀는 GPS(2km 순간이동)·정확도 나쁨은 무시
T += 1000; u = nav.update({ session_id: st.session_id, ...w.at(200, 2000), accuracy_m: 8 });
assert.equal(u.gps, 'jump'); assert.ok(u.progress_m < 20);
T += 1000; u = nav.update({ session_id: st.session_id, ...w.at(300), accuracy_m: 150 });
assert.equal(u.gps, 'weak'); assert.ok(u.progress_m < 20);

// 4. 경로 이탈: 옆으로 점점 벗어나(45→120m) 기준(40m) 밖 3번 연속 → off_route, 돌아오면 on_route
let s = 0;
for (; s <= 1000; s += 25) { T += 1700; nav.update({ session_id: st.session_id, ...w.at(s), accuracy_m: 8 }); }
const seq = [];
[45, 70, 95, 120].forEach((off, k) => { T += 1700; seq.push(nav.update({ session_id: st.session_id, ...w.at(s + 20 * (k + 1), off), accuracy_m: 8 })); });
assert.deepEqual(seq.map(x => x.status), ['on_route', 'on_route', 'off_route', 'off_route']);
assert.equal(seq[2].reroute_suggested, true);
T += 8000; u = nav.update({ session_id: st.session_id, ...w.at(s + 120), accuracy_m: 8 });
assert.equal(u.status, 'on_route');

// 5. 왕복: 오는 길을 경로 밖(다른 길)으로 와도 출발지에 오면 재도착
for (s += 120; s <= w.total * 0.6; s += 200) { T += 13000; nav.update({ session_id: st.session_id, ...w.at(s), accuracy_m: 8 }); }
let last = s;   // 시속 54km로 다른 길(경로 옆 400m)을 달려 돌아옴
for (const f of [0.75, 0.9, 0.97]) { T += (w.total * f - last) / 15 * 1000; last = w.total * f; u = nav.update({ session_id: st.session_id, ...w.at(last, 400), accuracy_m: 8 }); }
assert.equal(u.status, 'off_route');
T += 120000; u = nav.update({ session_id: st.session_id, ...w.at(w.total - 10, 5), accuracy_m: 8 });
assert.equal(u.status, 'arrived'); assert.equal(u.remaining_m, 0);
nav.end({ session_id: st.session_id });

// 6. 인공 경로로 회전 방향 확인: 북쪽 → 동쪽 = 우회전, 동쪽 → 북쪽 = 좌회전, 이름만 바뀌면 직진, 이름 깜빡임은 무시
const d = 0.001; // 약 90~110m
const R = [[127, 37.5], [127, 37.5 + d], [127 + d, 37.5 + d], [127 + d, 37.5 + 2 * d], [127 + d, 37.5 + 2 * d + 0.0002], [127 + d, 37.5 + 3 * d], [127 + d, 37.5 + 4 * d]];
const S = [['가로', 0, 1], ['나로', 1, 2], ['다로', 2, 3], ['라로', 3, 4], ['다로', 4, 5], ['마로', 5, 6]].map(([n, a, b]) => ({ road_name: n, highway: 'residential', from_index: a, to_index: b, duration_s: 10 }));
st = nav.start({ route: R, segments: S });
assert.deepEqual(st.maneuvers.map(m => [m.type, m.road_name]), [['right', '나로'], ['left', '다로'], ['straight', '마로']]);
assert.equal(st.duration_s, 60); assert.equal(st.next.text, `${st.next.distance_m}m 앞 우회전 · 나로`);
// segments 없으면 회전 안내 없음 (임의 생성 안 함), 남은 시간은 duration_s 있을 때만
st = nav.start({ route: R }); assert.equal(st.turn_info, 'unavailable'); assert.equal(st.maneuvers.length, 0); assert.equal(st.duration_s, null);
assert.equal(st.next.type, 'arrive');
st = nav.start({ route: R, duration_s: 120 }); assert.equal(st.duration_s, 120);
// 입력 오류
assert.throws(() => nav.start({ route: [[127, 37.5]] }), /경로는 2/);
assert.throws(() => nav.start({ route: R, segments: [{ from_index: 0, to_index: 3 }] }), /segments/);


// 8. 좌표만으로 붙인 segments(nav_segments.py)로 만든 회전 안내 = 원래 조각 정보로 만든 것과 비교
let same8 = 0, all8 = 0;
for (let i = 0; i < routes.length; i++) {
  const a = nav.start({ route: routes[i].route, segments: routes[i].segments }).maneuvers;
  const b = nav.start({ route: rebuilt[i].route, segments: rebuilt[i].segments }).maneuvers;
  const key = m => m.type + '@' + m.at_m;
  const B = new Set(b.map(key)); same8 += a.filter(m => B.has(key(m))).length; all8 += Math.max(a.length, b.length);
}
const share8 = same8 / all8;
assert.ok(share8 > 0.9, '좌표만으로 붙인 회전 안내 일치 ' + share8);

// 9. 입력·세션 안전장치
const R2 = routes[0], w9 = walker(R2.route);
assert.throws(() => nav.start({ coords: R2.route }), /\[위도, 경도\]/);                  // 좌표 순서 뒤집힘
st = nav.start({ coords: R2.route.map(([a, b]) => [b, a]), durationMin: 60 });           // durationMin(분)만 있을 때
assert.equal(st.duration_s, 3600); assert.equal(st.turn_info, 'unavailable'); nav.end({ session_id: st.session_id });
// 도로 정보 못 붙인 구간(matched:false) 앞뒤에는 회전 안내 없음, 시간은 durationMin 비율
const K = R2.segments.findIndex((s, k) => k > 0 && s.road_name !== R2.segments[k - 1].road_name);
const segU = R2.segments.map((s, k) => k === K ? { ...s, matched: false, road_name: '', highway: '', duration_s: null } : s);
st = nav.start({ route: R2.route, segments: segU, durationMin: 50 });
const edges = [w9.cum[R2.segments[K].from_index], w9.cum[R2.segments[K].to_index]];
assert.ok(st.maneuvers.every(m => edges.every(e => Math.abs(m.at_m - e) > 1)), '모르는 구간 앞뒤 안내 없음');
assert.equal(st.duration_s, 3000); assert.ok(Math.abs(st.unknown_road_share - (edges[1] - edges[0]) / w9.total) < 0.002, '모르는 구간 비율 ' + st.unknown_road_share);
nav.end({ session_id: st.session_id });
// 소유자: 다른 사용자(또는 로그인 없음)는 남의 세션을 못 씀
st = nav.start({ route: R2.route, segments: R2.segments }, { owner: 'user-1' });
assert.throws(() => nav.update({ session_id: st.session_id, lat: 37.5, lon: 127 }, { owner: 'user-2' }), e => e.status === 404);
assert.throws(() => nav.update({ session_id: st.session_id, lat: 37.5, lon: 127 }), e => e.status === 404);
// timestamp 초 단위도 받음, 같은 시각 중복은 stale로 무시(상태 유지)
const ts = Math.floor(T / 1000);
u = nav.update({ session_id: st.session_id, ...w9.at(30), accuracy_m: 5, timestamp: ts }, { owner: 'user-1' }); assert.equal(u.status, 'on_route');
u = nav.update({ session_id: st.session_id, ...w9.at(31), accuracy_m: 5, timestamp: ts }, { owner: 'user-1' }); assert.equal(u.gps, 'stale'); assert.equal(u.status, 'on_route');
u = nav.update({ session_id: st.session_id, ...w9.at(60), accuracy_m: 5, timestamp: ts + 2 }, { owner: 'user-1' }); assert.equal(u.status, 'on_route'); assert.ok(u.progress_m > 40 && u.progress_m < 80);
assert.equal(nav.end({ session_id: st.session_id }, { owner: 'user-1' }).status, 'ended');
// 이탈 중에는 다음 안내(next) 없음
st = nav.start({ route: R2.route, segments: R2.segments });
for (let k = 1; k <= 3; k++) { T += 2000; u = nav.update({ session_id: st.session_id, ...w9.at(0, 0, 500 + 20 * k, 0), accuracy_m: 5 }); }   // 출발점 동쪽 500m
assert.equal(u.status, 'off_route'); assert.equal(u.next, null); assert.equal(u.reroute_suggested, true);
nav.end({ session_id: st.session_id });
// 세션 수 상한: 넘치면 가장 오래 안 쓴 것부터 정리
const small = createNav({ now: () => T, maxSessions: 3 });
const ids = [1, 2, 3, 4].map(() => { T += 10; return small.start({ route: R }).session_id; });
assert.throws(() => small.update({ session_id: ids[0], lat: 37.5, lon: 127 }), e => e.status === 404);
assert.doesNotThrow(() => small.end({ session_id: ids[3] }));
// 잘못된 본문
assert.throws(() => nav.start(null), /JSON/); assert.throws(() => nav.update(null), /JSON/);
assert.throws(() => nav.start({ route: R, segments: [{ from_index: 0, to_index: 6, road_name: 'x', duration_s: -1 }] }), /duration_s/);

// 7. HTTP
const server = require('./server.cjs');
server.listen(0, '127.0.0.1', async () => {
  const base = 'http://127.0.0.1:' + server.address().port, post = (p, b) => fetch(base + p, { method: 'POST', body: JSON.stringify(b) }).then(async r => [r.status, await r.json()]);
  const [s1, a] = await post('/api/nav/start', { route: routes[0].route, segments: routes[0].segments });
  assert.equal(s1, 200);
  const p = walker(routes[0].route).at(500);
  const [s2, b] = await post('/api/nav/update', { session_id: a.session_id, lat: p.lat, lon: p.lon, accuracy_m: 10 });
  assert.equal(s2, 200); assert.equal(b.status, 'on_route');
  const [s3, c] = await post('/api/nav/end', { session_id: a.session_id }); assert.equal(s3, 200); assert.equal(c.status, 'ended');
  assert.equal((await post('/api/nav/update', { session_id: a.session_id, lat: 37.5, lon: 127 }))[0], 404);
  assert.equal((await post('/api/nav/start', { route: 'x' }))[0], 400);
  server.close();
  console.log(`✓ 모두 통과 — 경로 ${stat.trips}개(편도 50 · 왕복 25 · 시안 ${preview.length}), GPS ${stat.fixes.toLocaleString()}번, 이탈 오판 0, 진행 거리 오차 99% ${stat.p99}m 이내 · 최대 ${stat.maxLag}m (${stat.worst})`);
  console.log('  회전 안내 수:', stat.turns, `· 좌표만으로 붙인 도로 정보로 만든 안내 일치 ${(share8 * 100).toFixed(1)}%`);
});
