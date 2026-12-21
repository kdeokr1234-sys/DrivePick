// 실시간 교통: 국가교통정보센터(ITS) 링크 속도 → 우리 경로 구간별 원활·서행·정체
//
// 1) api/_data/links.json.gz : 표준노드링크(MOCT_LINK)에서 서비스 지역만 잘라 만든 도로 구간 위치
//    { links: { 링크ID: [도로등급, 제한속도, 도로이름, 구글 polyline(위도·경도)] } }
//    다시 만들기: scripts/build-traffic-links.py (README 참고)
// 2) ITS trafficInfo API : 지도 범위 안 링크ID별 현재 속도
// 3) 경로 좌표를 약 40m마다 찍어 같은 방향의 가장 가까운 링크를 찾고, 그 링크 속도로 등급을 정함

import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { promisify } from "node:util";
import { gunzip, gunzipSync } from "node:zlib";

const gunzipAsync = promisify(gunzip);

const CELL = 0.002; // 격자 한 칸 ≈ 200m
const MATCH_M = 25; // 경로 점과 링크 사이 최대 거리(m)
const MAX_ANGLE = 50; // 경로 방향과 링크 방향 차이 허용(도) — 반대 차로 링크를 피함
const STEP_M = 40;

// 도로 등급별 기준 (km/h): 이 속도 미만이면 정체 / 서행
// 일반도로는 서울시 TOPIS 기준(정체 15 미만, 서행 15~25, 원활 25 이상)을 따름
const LEVEL_RULES = {
  101: [40, 70], // 고속도로
  102: [30, 60], // 도시고속도로
  103: [25, 45], // 일반국도
};
const DEFAULT_RULE = [15, 25];

export function levelFor(speed, rank, maxSpd) {
  if (!(speed >= 0)) return "unknown";
  let [jam, slow] = LEVEL_RULES[rank] ?? DEFAULT_RULE;
  // 제한속도가 낮은 길(어린이보호구역 등)은 기준도 낮춤
  if (maxSpd > 0) {
    jam = Math.min(jam, maxSpd * 0.35);
    slow = Math.min(slow, maxSpd * 0.6);
  }
  return speed < jam ? "jam" : speed < slow ? "slow" : "smooth";
}

function decodePolyline(str) {
  const pts = [];
  let i = 0, lat = 0, lng = 0;
  while (i < str.length) {
    for (const which of [0, 1]) {
      let shift = 0, result = 0, b;
      do {
        b = str.charCodeAt(i++) - 63;
        result |= (b & 0x1f) << shift;
        shift += 5;
      } while (b >= 0x20);
      const d = result & 1 ? ~(result >> 1) : result >> 1;
      if (which === 0) lat += d;
      else lng += d;
    }
    pts.push([lat / 1e5, lng / 1e5]);
  }
  return pts;
}

// 위도 37.5 근처라 평면 근사로 충분 (m 단위)
const M_LAT = 111_320;
const M_LNG = 111_320 * Math.cos((37.5 * Math.PI) / 180);

function bearing(a, b) {
  const deg = (Math.atan2((b[1] - a[1]) * M_LNG, (b[0] - a[0]) * M_LAT) * 180) / Math.PI;
  return (deg + 360) % 360;
}

function angleDiff(a, b) {
  const d = Math.abs(a - b) % 360;
  return d > 180 ? 360 - d : d;
}

function distToSegment(p, a, b) {
  const px = p[1] * M_LNG, py = p[0] * M_LAT;
  const ax = a[1] * M_LNG, ay = a[0] * M_LAT;
  const bx = b[1] * M_LNG, by = b[0] * M_LAT;
  const dx = bx - ax, dy = by - ay;
  const len2 = dx * dx + dy * dy;
  const t = len2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2)) : 0;
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

function distM(a, b) {
  return Math.hypot((b[0] - a[0]) * M_LAT, (b[1] - a[1]) * M_LNG);
}

// 링크 파일을 읽어 격자 색인을 만듦 (서버가 켜질 때 한 번, 메모리를 아끼려고 숫자 배열 사용)
export function loadLinkIndex(filePath) {
  const raw = readFileSync(filePath);
  const text = filePath.endsWith(".gz") ? gunzipSync(raw).toString("utf8") : raw.toString("utf8");
  return buildLinkIndex(JSON.parse(text));
}

// 같은 일을 하되 파일 읽기·압축 풀기는 뒤에서 (그동안 스냅샷/ITS 다운로드가 멈추지 않고 진행됨)
export async function loadLinkIndexAsync(filePath) {
  const raw = await readFile(filePath);
  const buf = filePath.endsWith(".gz") ? await gunzipAsync(raw) : raw;
  return buildLinkIndex(JSON.parse(buf.toString("utf8")));
}

const gridKey = (y, x) => y * 200_000 + x;

export function buildLinkIndex(data) {
  const entries = Object.entries(data.links);
  const ids = new Array(entries.length);
  const rank = new Int16Array(entries.length);
  const maxSpd = new Int16Array(entries.length);
  const names = new Array(entries.length);
  const polys = entries.map(([id, [r, m, name, poly]], li) => {
    ids[li] = id;
    rank[li] = r;
    maxSpd[li] = m;
    names[li] = name;
    return decodePolyline(poly);
  });
  let nSeg = 0;
  for (const pts of polys) nSeg += Math.max(0, pts.length - 1);
  const segLink = new Int32Array(nSeg);
  const segPts = new Float64Array(nSeg * 4); // aLat, aLng, bLat, bLng
  const segBrg = new Float32Array(nSeg);
  const grid = new Map();
  let si = 0;
  polys.forEach((pts, li) => {
    for (let i = 0; i + 1 < pts.length; i += 1) {
      const a = pts[i], b = pts[i + 1];
      if (a[0] === b[0] && a[1] === b[1]) continue;
      segLink[si] = li;
      segPts.set([a[0], a[1], b[0], b[1]], si * 4);
      segBrg[si] = bearing(a, b);
      const la0 = Math.floor(Math.min(a[0], b[0]) / CELL), la1 = Math.floor(Math.max(a[0], b[0]) / CELL);
      const ln0 = Math.floor(Math.min(a[1], b[1]) / CELL), ln1 = Math.floor(Math.max(a[1], b[1]) / CELL);
      for (let y = la0; y <= la1; y += 1) {
        for (let x = ln0; x <= ln1; x += 1) {
          const key = gridKey(y, x);
          const list = grid.get(key);
          if (list) list.push(si);
          else grid.set(key, [si]);
        }
      }
      si += 1;
    }
  });
  const meta = {
    get(id) {
      const li = idPos.get(id);
      return li == null ? undefined : { rank: rank[li], maxSpd: maxSpd[li], name: names[li] };
    },
  };
  const idPos = new Map(ids.map((id, li) => [id, li]));
  return { ids, segLink, segPts, segBrg, segCount: si, grid, meta, version: data.version };
}

// 한 점에서 같은 방향으로 가장 가까운 링크ID
function nearestLink(index, p, heading) {
  const cy = Math.floor(p[0] / CELL), cx = Math.floor(p[1] / CELL);
  const { segPts, segBrg, segLink } = index;
  let best = -1, bestD = MATCH_M;
  for (let y = cy - 1; y <= cy + 1; y += 1) {
    for (let x = cx - 1; x <= cx + 1; x += 1) {
      const list = index.grid.get(gridKey(y, x));
      if (!list) continue;
      for (const si of list) {
        if (angleDiff(segBrg[si], heading) > MAX_ANGLE) continue;
        const o = si * 4;
        const d = distToSegment(p, [segPts[o], segPts[o + 1]], [segPts[o + 2], segPts[o + 3]]);
        if (d < bestD) {
          bestD = d;
          best = segLink[si];
        }
      }
    }
  }
  return best >= 0 ? index.ids[best] : null;
}

// 경로 좌표가 지나는 링크들 (지도 범위 계산과 결과 만들기에 씀)
// 반환: coords 구간 i(i→i+1)마다 [{ linkId, m }] (그 구간에서 각 링크가 차지한 길이)
export function matchRoute(index, coords) {
  const perSeg = [];
  for (let i = 0; i + 1 < coords.length; i += 1) {
    const a = coords[i], b = coords[i + 1];
    const len = distM(a, b);
    const found = new Map();
    if (len >= 1) {
      const heading = bearing(a, b);
      const n = Math.max(1, Math.round(len / STEP_M));
      const piece = len / n;
      for (let k = 0; k < n; k += 1) {
        const t = (k + 0.5) / n;
        const p = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
        const id = nearestLink(index, p, heading);
        const key = id ?? "";
        found.set(key, (found.get(key) ?? 0) + piece);
      }
    }
    perSeg.push(found);
  }
  return perSeg;
}

// 매칭 결과 + 링크 속도 → traffic.segments (화면의 src/utils/traffic.js 형식)
export function buildSegments(index, coords, matched, speeds) {
  const levels = matched.map((found) => {
    // 구간 안에서 길이 비율로 평균 속도를 내고, 등급은 가장 긴 링크 기준
    let sum = 0, known = 0, total = 0, mainId = null, mainM = 0;
    for (const [id, m] of found) {
      total += m;
      const speed = id ? speeds.get(id) : undefined;
      if (speed >= 0) {
        sum += speed * m;
        known += m;
        if (m > mainM) {
          mainM = m;
          mainId = id;
        }
      }
    }
    if (!total || known < total * 0.5) return { level: "unknown", speed: null, m: total };
    const speed = sum / known;
    const info = index.meta.get(mainId) ?? {};
    return { level: levelFor(speed, info.rank, info.maxSpd), speed, m: total };
  });

  const segments = [];
  let cur = null;
  levels.forEach(({ level, speed, m }, i) => {
    if (cur && cur.level === level) {
      cur.to = i + 1;
      if (speed != null) {
        cur.sum += speed * m;
        cur.m += m;
      }
    } else {
      cur = { from: i, to: i + 1, level, sum: speed != null ? speed * m : 0, m: speed != null ? m : 0 };
      segments.push(cur);
    }
  });
  // 아주 짧은 조각(50m 미만)은 앞 구간에 붙여 선이 너무 잘게 끊기지 않게
  const merged = [];
  for (const seg of segments) {
    let len = 0;
    for (let i = seg.from; i < seg.to; i += 1) len += distM(coords[i], coords[i + 1]);
    const prev = merged[merged.length - 1];
    if (prev && len < 50) {
      prev.to = seg.to;
      prev.sum += seg.sum;
      prev.m += seg.m;
    } else if (prev && prev.level === seg.level) {
      prev.to = seg.to;
      prev.sum += seg.sum;
      prev.m += seg.m;
    } else merged.push({ ...seg });
  }
  return merged.map(({ from, to, level, sum, m }) => ({
    from,
    to,
    level,
    speedKmh: level !== "unknown" && m > 0 ? Math.round(sum / m) : null,
  }));
}

// 경로 좌표들을 감싸는 범위 (ITS 요청용, 약 500m 여유)
export function boundsOf(coordLists, pad = 0.005) {
  let minY = 90, maxY = -90, minX = 180, maxX = -180;
  for (const coords of coordLists) {
    for (const [lat, lng] of coords) {
      if (lat < minY) minY = lat;
      if (lat > maxY) maxY = lat;
      if (lng < minX) minX = lng;
      if (lng > maxX) maxX = lng;
    }
  }
  return { minX: minX - pad, maxX: maxX + pad, minY: minY - pad, maxY: maxY + pad };
}

// ITS 응답(JSON 또는 XML) → Map(링크ID → 속도)
export function parseItsSpeeds(text) {
  const speeds = new Map();
  let items = null;
  try {
    const data = JSON.parse(text);
    const body = data?.body ?? data?.response?.body ?? data;
    items = body?.items?.item ?? body?.items ?? body?.item ?? null;
    if (items && !Array.isArray(items)) items = [items];
    const code = data?.header?.resultCode ?? data?.response?.header?.resultCode;
    if (code != null && String(code) !== "0" && String(code) !== "00" && !items?.length) {
      const msg = data?.header?.resultMsg ?? data?.response?.header?.resultMsg ?? "";
      throw Object.assign(new Error(`ITS 오류 ${code} ${msg}`.trim()), { its: true });
    }
  } catch (error) {
    if (error.its) throw error;
    items = null;
  }
  if (items) {
    for (const item of items) {
      const id = String(item.linkId ?? item.linkID ?? item.LINK_ID ?? "");
      const speed = Number(item.speed ?? item.spd ?? item.SPEED);
      if (id && Number.isFinite(speed)) speeds.set(id, speed);
    }
    return speeds;
  }
  // XML
  const errCode = text.match(/<resultCode>\s*([^<\s]+)\s*<\/resultCode>/);
  for (const block of text.match(/<(?:data|item)>[\s\S]*?<\/(?:data|item)>/g) ?? []) {
    const id = block.match(/<linkId>\s*([^<\s]+)\s*<\/linkId>/i)?.[1];
    const speed = Number(block.match(/<speed>\s*([^<\s]+)\s*<\/speed>/i)?.[1]);
    if (id && Number.isFinite(speed)) speeds.set(id, speed);
  }
  if (!speeds.size && errCode && errCode[1] !== "0" && errCode[1] !== "00") {
    const msg = text.match(/<resultMsg>([^<]*)<\/resultMsg>/)?.[1] ?? "";
    throw Object.assign(new Error(`ITS 오류 ${errCode[1]} ${msg}`.trim()), { its: true });
  }
  return speeds;
}
