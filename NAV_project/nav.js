/* DrivePick 길안내 MVP — 의존성 없음. Node 18+ (require) 또는 브라우저 일반 script (window.createNav).
 * 경로 입력: coords [[위도,경도]] (경로 API·프론트 형식) 또는 route [[경도,위도]] (POI 형식).
 * 회전 안내는 segments(도로명·등급)가 바뀌는 지점에서만 만든다. 자료로 확인 못 하는 회전은 만들지 않음. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.createNav = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  const C = {
    ARM_M: 30,            // 회전 각도 계산용 앞뒤 길이
    LINK_ARM_M: 10,       // 램프(*_link) 드나들 때 나가는 쪽 길이
    MIN_ARM_M: 5,         // 앞뒤 길이가 이보다 짧으면(경로 시작·끝) 각도를 모르니 안내 안 함
    STRAIGHT_DEG: 30,     // 이 각도 미만이면 직진
    SAME_ROAD_DEG: 60,    // 같은 이름 길이 이어질 때(등급만 바뀜 등)는 이보다 크게 꺾을 때만 안내
    UTURN_DEG: 150,       // 이 각도 넘으면 유턴
    SHORT_RUN_M: 40,      // A→B→A 에서 B가 이보다 짧으면 같은 길로 봄 (도로명 깜빡임)
    MERGE_M: 20,          // 이 거리 안 안내 두 개는 하나로
    WEAK_ACC_M: 60,       // GPS 정확도가 이보다 나쁘면 진행 거리 갱신 안 함
    MAX_SPEED_MPS: 60,    // 이전 위치에서 이보다 빠르게 움직였으면 튀는 값
    OFF_MIN_M: 40, OFF_MAX_M: 100, OFF_COUNT: 3,   // 경로 이탈 기준·연속 횟수
    BACK_M: 50,           // 매칭 창: 마지막 진행 지점 뒤로
    AHEAD_MIN_M: 300,     // 매칭 창: 앞으로 최소
    EXPECT_W: 0.2,        // 매칭 점수 = 경로까지 거리 + 0.2 × |진행 거리 − 예상 진행 거리| (램프·왕복처럼 접힌 곳)
    ARRIVE_M: 30,         // 도착 반경 (정확도 나쁘면 최대 50m)
    ARRIVE_ALONG_M: 150,  // 경로 위에 있으면 남은 거리가 이 안일 때만 도착 (목적지 옆 반대 차로를 지날 때 이른 도착 방지)
    LOOP_START_M: 100,    // 시작·끝이 이 안이면 순환 경로
    LOOP_MIN_SHARE: 0.5,  // 순환: 이만큼 진행(또는 주행)한 뒤에만 경로 밖 재도착 인정
    TTL_MS: 12 * 3600e3,  // 갱신 없는 세션 정리
    MAX_SESSIONS: 5000,   // 넘으면 가장 오래 갱신 안 된 세션부터 정리
    MAX_POINTS: 10000, MAX_GAP_M: 5000, MAX_TOTAL_M: 600000
  };
  const NO_NAME = new Set(['', 'nan', 'none', 'null', 'undefined', '(이름없음)', '이름없음']);   // 경로 API roads는 이름 없는 길을 (이름없음)으로 줌

  function fail(msg, status = 400) { const e = new Error(msg); e.status = status; return e; }
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const round7 = v => Math.round(v * 1e7) / 1e7;
  const ll = (lon, lat) => ({ lat: round7(lat), lon: round7(lon) });

  // 입력 경로 → [[경도,위도]] (요청에 route 객체(프론트 경로 카드)가 통째로 와도 받음)
  function readRoute(body) {
    if (!body || typeof body !== 'object') throw fail('요청 본문이 JSON 객체가 아님');
    const src = body.route && !Array.isArray(body.route) && typeof body.route === 'object' ? body.route : body;
    let pts, order;
    if (Array.isArray(src.coords)) { pts = src.coords; order = 'latlon'; }
    else if (Array.isArray(src.route)) { pts = src.route; order = 'lonlat'; }
    else throw fail('coords([위도,경도] 배열) 또는 route([경도,위도] 배열) 필요');
    if (pts.length < 2 || pts.length > C.MAX_POINTS) throw fail(`경로는 2~${C.MAX_POINTS}점`);
    const out = pts.map((p, i) => {
      if (!Array.isArray(p) || p.length < 2 || !num(p[0]) || !num(p[1])) throw fail(`${i}번 좌표 형식 오류`);
      const [lon, lat] = order === 'latlon' ? [p[1], p[0]] : [p[0], p[1]];
      if (Math.abs(lat) > 90 || Math.abs(lon) > 180) throw fail(order === 'latlon' ? 'coords는 [위도, 경도] 순서' : 'route는 [경도, 위도] 순서');
      return [lon, lat];
    });
    return { src, pts: out };
  }

  function prepare(body) {
    const { src, pts: route } = readRoute(body);
    let latMin = Infinity, latMax = -Infinity;
    for (const p of route) { latMin = Math.min(latMin, p[1]); latMax = Math.max(latMax, p[1]); }
    const lon0 = route[0][0], lat0 = (latMin + latMax) / 2;
    const kx = Math.cos(lat0 * Math.PI / 180) * 111320, ky = 110574;
    const P = { xy: (lon, lat) => [(lon - lon0) * kx, (lat - lat0) * ky], ll: (x, y) => [x / kx + lon0, y / ky + lat0] };
    const xy = route.map(p => P.xy(p[0], p[1]));
    const cum = [0];
    for (let i = 1; i < xy.length; i++) {
      const d = Math.hypot(xy[i][0] - xy[i - 1][0], xy[i][1] - xy[i - 1][1]);
      if (d > C.MAX_GAP_M) throw fail(`${i - 1}→${i}번 점 사이가 ${C.MAX_GAP_M / 1000}km 초과 (도로를 따라 이어진 좌표가 아님)`);
      cum.push(cum[i - 1] + d);
    }
    const total = cum.at(-1);
    if (total < 1 || total > C.MAX_TOTAL_M) throw fail('경로 총길이 1m~600km');

    // segments (선택): 경로 조각별 도로 정보. 없으면 회전 안내 없음.
    const rawSegs = src.segments ?? body.segments;
    let segs = null;
    if (rawSegs != null) {
      if (!Array.isArray(rawSegs) || !rawSegs.length) throw fail('segments는 비어 있지 않은 배열');
      let at = 0;
      segs = rawSegs.map((s, k) => {
        if (!s || typeof s !== 'object') throw fail(`segments[${k}] 형식 오류`);
        const a = s.from_index, b = s.to_index;
        if (!Number.isInteger(a) || !Number.isInteger(b) || a !== at || b <= a || b >= route.length) throw fail(`segments[${k}]: from_index는 앞 조각의 to_index와 같고 to_index > from_index여야 함`);
        at = b;
        if (s.duration_s != null && !(num(s.duration_s) && s.duration_s >= 0)) throw fail(`segments[${k}].duration_s는 0 이상 숫자`);
        const name = String(s.road_name ?? '').trim();
        return { a, b, name: NO_NAME.has(name.toLowerCase()) ? '' : name, hw: String(s.highway ?? '').trim(),
                 way: s.way_id ?? null, sec: s.duration_s ?? null, known: s.matched !== false, k };
      });
      if (at !== route.length - 1) throw fail('segments가 경로 끝까지 덮지 않음');
    }

    // 계획 시간 (segments.duration_s 전부 있으면 그것, 아니면 duration_s 또는 durationMin을 거리 비율로)
    let tcum = null;
    const durS = num(src.duration_s) ? src.duration_s : num(body.duration_s) ? body.duration_s
      : num(src.durationMin) ? src.durationMin * 60 : num(body.durationMin) ? body.durationMin * 60 : null;
    if (segs && segs.every(s => s.sec != null)) {
      tcum = new Array(route.length).fill(0);
      for (const s of segs) {
        const L = cum[s.b] - cum[s.a];
        for (let i = s.a + 1; i <= s.b; i++) tcum[i] = tcum[s.a] + (L > 0 ? s.sec * (cum[i] - cum[s.a]) / L : 0);
      }
    } else if (durS != null && durS > 0) {
      tcum = cum.map(c => durS * c / total);
    }

    const loopHint = typeof body.loop === 'boolean' ? body.loop : typeof src.loop === 'boolean' ? src.loop
      : (body.mode === 'loop' || src.mode === 'loop') ? true : null;
    const loop = loopHint != null ? loopHint : Math.hypot(xy[0][0] - xy.at(-1)[0], xy[0][1] - xy.at(-1)[1]) <= C.LOOP_START_M;
    const man = segs ? maneuvers(segs, xy, cum) : [];
    const unknown = segs ? segs.filter(s => !s.known).reduce((t, s) => t + cum[s.b] - cum[s.a], 0) : null;
    return { route, xy, cum, total, tcum, loop, P, maneuvers: man, turnInfo: segs ? 'road' : 'unavailable',
             unknownShare: unknown == null ? null : unknown / total, routeId: src.id ?? body.route_id ?? null };
  }

  // 경로 위 거리 s 의 좌표
  function at(xy, cum, s) {
    s = Math.max(0, Math.min(cum.at(-1), s));
    let lo = 0, hi = cum.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (cum[m] <= s) lo = m; else hi = m; }
    const L = cum[hi] - cum[lo], t = L > 0 ? (s - cum[lo]) / L : 0;
    return [xy[lo][0] + t * (xy[hi][0] - xy[lo][0]), xy[lo][1] + t * (xy[hi][1] - xy[lo][1])];
  }

  function maneuvers(segs, xy, cum) {
    // 같은 길 = 도로명+등급 (way_id는 쓰지 않음: OSM way는 같은 길 중간에서도 나뉘어 굽은 곳이 회전으로 잡힘)
    const key = s => !s.known ? 'u' + s.k : s.name + '|' + s.hw;
    const names = n => new Set(n.split(/[\/;,]/).map(x => x.trim()).filter(Boolean));   // "백범교/백범로" → {백범교, 백범로}
    const share = (a, b) => [...a.names].some(x => b.names.has(x));
    let runs = [];
    for (const s of segs) {                                               // 같은 길끼리 묶음
      const last = runs.at(-1), cur = { key: key(s), name: s.name, names: names(s.name), hw: s.hw, a: s.a, b: s.b, known: s.known };
      if (last && (last.key === cur.key || (last.known && cur.known && last.hw === cur.hw && share(last, cur)))) {
        last.b = s.b; if (cur.names.size > last.names.size) { last.names = cur.names; }
      } else runs.push(cur);
    }
    for (let i = 1; i < runs.length - 1; i++) {                           // A→B→A, B 짧으면 A로 (도로명 깜빡임)
      const r = runs[i];
      if (r.known && cum[r.b] - cum[r.a] < C.SHORT_RUN_M && runs[i - 1].key === runs[i + 1].key) {
        runs[i - 1].b = runs[i + 1].b; runs.splice(i, 2); i--;
      }
    }
    const out = [];
    for (let i = 1; i < runs.length; i++) {
      const prev = runs[i - 1], next = runs[i], k = next.a, s = cum[k];
      if (!prev.known || !next.known) continue;                           // 도로 정보 모르는 구간 앞뒤는 안내 안 함
      const link = /_link$/.test(prev.hw) || /_link$/.test(next.hw);      // 램프: 고리 모양이라 나가는 쪽을 짧게 봄
      const p0 = at(xy, cum, s - C.ARM_M), p1 = xy[k], p2 = at(xy, cum, s + (link ? C.LINK_ARM_M : C.ARM_M));
      if (Math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < C.MIN_ARM_M || Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < C.MIN_ARM_M) continue;
      const h1 = Math.atan2(p1[1] - p0[1], p1[0] - p0[0]), h2 = Math.atan2(p2[1] - p1[1], p2[0] - p1[0]);
      let d = (h2 - h1) * 180 / Math.PI; d = ((d + 540) % 360) - 180;     // +왼쪽(반시계) / -오른쪽
      const ad = Math.abs(d), same = share(prev, next);
      if (same && ad < C.SAME_ROAD_DEG) continue;                         // 같은 이름 길: 등급만 바뀌며 굽는 곳은 안내 안 함
      let type;
      if (ad >= C.UTURN_DEG && !link) type = 'uturn';
      else if (ad >= C.STRAIGHT_DEG) type = d > 0 ? 'left' : 'right';
      else if (next.name && !same) type = 'straight';
      else continue;                                                      // 각도도 이름도 안 바뀜 → 안내 안 함
      const m = { index: k, at_m: s, type, angle_deg: Math.round(-d), road_name: next.name || null, highway: next.hw || null };
      const last = out.at(-1);
      if (last && s - last.at_m < C.MERGE_M) { if (rank(type) >= rank(last.type)) out[out.length - 1] = m; continue; }
      out.push(m);
    }
    return out;
  }
  const rank = t => ({ straight: 0, left: 1, right: 1, uturn: 2 })[t];
  const LABEL = { left: '좌회전', right: '우회전', straight: '직진', uturn: '유턴' };

  // 창 [s0, s1] 안 선분에 투영. sExp 가 있으면 예상 진행 거리에 가까운 쪽을 고름
  function match(r, x, y, s0, s1, sExp) {
    const { xy, cum } = r;
    let lo = 0, hi = cum.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (cum[m] <= s0) lo = m; else hi = m; }
    let best = null;
    for (let i = lo; i < cum.length - 1 && cum[i] <= s1; i++) {
      const ax = xy[i][0], ay = xy[i][1], dx = xy[i + 1][0] - ax, dy = xy[i + 1][1] - ay, L2 = dx * dx + dy * dy;
      const t = L2 > 0 ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / L2)) : 0;
      const px = ax + t * dx, py = ay + t * dy, d = Math.hypot(x - px, y - py), s = cum[i] + t * (cum[i + 1] - cum[i]);
      if (s < s0 - 1 || s > s1 + 1) continue;
      const score = d + (sExp == null ? 0 : C.EXPECT_W * Math.abs(s - sExp));
      if (!best || score < best.score - 0.01) best = { d, s, px, py, score };
    }
    return best;
  }

  function interp(cum, val, s) {
    let lo = 0, hi = cum.length - 1;
    if (s <= 0) return val[0];
    if (s >= cum[hi]) return val[hi];
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (cum[m] <= s) lo = m; else hi = m; }
    const L = cum[hi] - cum[lo];
    return val[lo] + (L > 0 ? (s - cum[lo]) / L : 0) * (val[hi] - val[lo]);
  }
  const fmt = d => d >= 1000 ? (d / 1000).toFixed(1) + 'km' : d + 'm';

  function createNav(opts = {}) {
    const store = opts.store || new Map();
    const now = opts.now || (() => Date.now());
    const maxSessions = Number.isInteger(opts.maxSessions) && opts.maxSessions > 0 ? opts.maxSessions : C.MAX_SESSIONS;
    let uuid = globalThis.crypto && globalThis.crypto.randomUUID ? () => globalThis.crypto.randomUUID() : null;
    if (!uuid && typeof require === 'function') { try { const c = require('node:crypto'); uuid = () => c.randomUUID(); } catch (e) { /* 브라우저 */ } }
    const newId = opts.newId || uuid || (() => 'nav-' + now().toString(36) + Math.random().toString(36).slice(2, 12));

    function sweep() {
      const t = now();
      for (const [id, s] of store) if (t - s.touched > C.TTL_MS) store.delete(id);
      if (store.size >= maxSessions) {
        const old = [...store.values()].sort((a, b) => a.touched - b.touched);
        for (const s of old.slice(0, store.size - maxSessions + 1)) store.delete(s.id);
      }
    }

    // ctx.owner: 백엔드가 로그인 정보로 넣는 값 (요청 본문이 아니라). 다른 사용자의 세션은 404.
    function get(id, ctx) {
      const ses = typeof id === 'string' ? store.get(id) : null;
      if (!ses || (ses.owner != null && ses.owner !== (ctx && ctx.owner != null ? ctx.owner : null))) throw fail('session_id 없음 또는 만료', 404);
      return ses;
    }

    function nextOf(r, s) {
      const m = r.maneuvers.find(m => m.at_m > s + 5);
      if (m) {
        const d = Math.round(m.at_m - s), p = r.route[m.index];
        return { type: m.type, road_name: m.road_name, distance_m: d, location: ll(p[0], p[1]),
                 text: `${fmt(d)} 앞 ${LABEL[m.type]}${m.road_name ? ' · ' + m.road_name : ''}` };
      }
      const d = Math.round(r.total - s), p = r.route.at(-1);
      return { type: 'arrive', road_name: null, distance_m: d, location: ll(p[0], p[1]), text: `${fmt(d)} 앞 ${r.loop ? '출발지 도착' : '목적지 도착'}` };
    }

    function start(body, ctx = {}) {
      const r = prepare(body);
      sweep();
      const id = newId(), t = now();
      store.set(id, { id, r, owner: ctx.owner ?? null, started: t, touched: t, s: 0, last: null, v: null, offCount: 0,
                      offS: 0, offOdo: 0, status: 'started', odo: 0, fixes: 0, rejected: 0, arrivedAt: null });
      return {
        session_id: id, route_id: r.routeId, total_m: Math.round(r.total), duration_s: r.tcum ? Math.round(r.tcum.at(-1)) : null,
        loop: r.loop, turn_info: r.turnInfo, unknown_road_share: r.unknownShare == null ? null : Math.round(r.unknownShare * 1000) / 1000,
        maneuvers: r.maneuvers.map(m => ({ type: m.type, road_name: m.road_name, at_m: Math.round(m.at_m), angle_deg: m.angle_deg,
                                           location: ll(r.route[m.index][0], r.route[m.index][1]) })),
        next: nextOf(r, 0)
      };
    }

    function update(body, ctx = {}) {
      if (!body || typeof body !== 'object') throw fail('요청 본문이 JSON 객체가 아님');
      const ses = get(body.session_id, ctx), r = ses.r;
      const lat = body.lat, lon = body.lon;
      if (!num(lat) || !num(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) throw fail('lat, lon은 숫자(위도, 경도)');
      const acc = num(body.accuracy_m) && body.accuracy_m >= 0 ? body.accuracy_m : null;
      let t = num(body.timestamp) ? body.timestamp : now();
      if (t < 1e11) t *= 1000;                                             // 초 단위로 와도 ms로
      ses.touched = now();
      if (ses.status === 'arrived') return report(ses, null, 'arrived', {});

      const [x, y] = r.P.xy(lon, lat);
      const flags = {};
      // 1) GPS 품질: 같은 시각 중복은 무시만, 정확도 나쁨·튀는 값은 진행 거리 갱신 안 함
      const prevStatus = ses.status === 'started' ? 'on_route' : ses.status;
      if (ses.last && t <= ses.last.t) { ses.rejected++; return report(ses, null, ses.status === 'started' ? 'gps_weak' : prevStatus, { gps: 'stale' }); }
      if (acc != null && acc > C.WEAK_ACC_M) flags.gps = 'weak';
      else if (ses.last) {
        const dt = (t - ses.last.t) / 1000, dd = Math.hypot(x - ses.last.x, y - ses.last.y);
        if (dd / dt > C.MAX_SPEED_MPS && dd > (acc || 0) + 30) flags.gps = 'jump';
      }
      if (flags.gps) { ses.rejected++; return report(ses, null, ses.status === 'off_route' ? 'off_route' : 'gps_weak', flags); }

      // 2) 경로에 맞추기 — 마지막 진행 지점 근처 창에서, 예상 진행 거리에 가까운 쪽 (왕복 겹친 길·램프)
      const dt = ses.last ? (t - ses.last.t) / 1000 : 0;
      const dd = ses.last ? Math.hypot(x - ses.last.x, y - ses.last.y) : 0;
      const v = num(body.speed_mps) && body.speed_mps >= 0 ? body.speed_mps : (ses.v != null ? ses.v : 15);
      const reach = Math.max(C.AHEAD_MIN_M, Math.max(v, 15) * Math.max(dt, 5) * 2 + 100);
      const offM = Math.min(C.OFF_MAX_M, Math.max(C.OFF_MIN_M, 1.5 * (acc || 0)));
      let m = match(r, x, y, ses.s - C.BACK_M, ses.s + reach, ses.s + v * dt);
      if ((!m || m.d > offM) && ses.status === 'off_route') {           // 이탈 중: 앞쪽 전체에서 합류 지점 찾기 (이탈 뒤 달린 거리 기준)
        const g = match(r, x, y, ses.s - C.BACK_M, r.total, ses.offS + (ses.odo + dd - ses.offOdo));
        if (g && g.d <= offM) m = g;
      }
      ses.odo += dd;
      if (dt > 0 && ses.last) ses.v = ses.v == null ? dd / dt : 0.5 * ses.v + 0.5 * dd / dt;
      ses.last = { x, y, t }; ses.fixes++;

      let status;
      if (m && m.d <= offM) {
        ses.offCount = 0;
        if (m.s > ses.s) ses.s = m.s;                                     // 진행 거리는 뒤로 안 감
        status = 'on_route';
      } else {
        if (ses.offCount === 0) { ses.offS = ses.s; ses.offOdo = ses.odo; }
        ses.offCount++;
        status = ses.offCount >= C.OFF_COUNT || ses.status === 'off_route' ? 'off_route' : 'on_route';
        if (status === 'on_route') flags.off_candidate = ses.offCount;
      }

      // 3) 도착 / 순환 경로 출발지 재도착
      const end = r.xy.at(-1), dEnd = Math.hypot(x - end[0], y - end[1]);
      const arriveR = Math.max(C.ARRIVE_M, Math.min(acc || 0, 50));
      const enough = !r.loop || ses.s >= C.LOOP_MIN_SHARE * r.total || ses.odo >= C.LOOP_MIN_SHARE * r.total;
      const close = r.total - ses.s <= C.ARRIVE_ALONG_M || (status === 'off_route' && enough);
      if (dEnd <= arriveR && close) { status = 'arrived'; ses.s = r.total; ses.arrivedAt = t; }
      ses.status = status;
      return report(ses, m && m.d <= offM ? m : null, status, flags, m ? m.d : null);
    }

    function report(ses, m, status, flags, dist = null) {
      const r = ses.r, s = ses.s;
      const out = {
        session_id: ses.id, status, loop: r.loop,
        progress_m: Math.round(s), remaining_m: Math.round(Math.max(0, r.total - s)),
        remaining_s: r.tcum ? Math.max(0, Math.round(r.tcum.at(-1) - interp(r.cum, r.tcum, s))) : null,
        distance_from_route_m: m ? Math.round(m.d * 10) / 10 : (dist != null ? Math.round(dist * 10) / 10 : null),
        matched: m ? (p => ll(p[0], p[1]))(r.P.ll(m.px, m.py)) : null,
        next: status === 'arrived' || status === 'off_route' ? null : nextOf(r, s),
        reroute_suggested: status === 'off_route'
      };
      if (flags.gps) out.gps = flags.gps;
      if (flags.off_candidate) out.off_candidate = flags.off_candidate;
      if (status === 'arrived') out.arrived_at = ses.arrivedAt;
      return out;
    }

    function end(body, ctx = {}) {
      if (!body || typeof body !== 'object') throw fail('요청 본문이 JSON 객체가 아님');
      const ses = get(body.session_id, ctx);
      store.delete(ses.id);
      return {
        session_id: ses.id, status: 'ended', arrived: ses.arrivedAt != null, loop: ses.r.loop,
        progress_m: Math.round(ses.s), total_m: Math.round(ses.r.total), driven_m: Math.round(ses.odo),
        elapsed_s: Math.round((now() - ses.started) / 1000), fixes: ses.fixes, rejected_fixes: ses.rejected
      };
    }
    return { start, update, end, config: Object.freeze({ ...C, MAX_SESSIONS: maxSessions }) };
  }
  return createNav;
});
