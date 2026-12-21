// 실시간 교통을 우리 경로 선에 칠하기 위한 도구
//
// 서버가 경로마다 아래처럼 주면 그대로 씀 (승진님·용진님 서버 작업):
//   traffic: {
//     checkedAt: "2026-12-19T12:40:00+09:00",   // 교통 정보 기준 시각
//     source: "서울시 TOPIS",                    // 출처 (화면 아래에 표시)
//     segments: [ { from: 0, to: 37, level: "smooth", speedKmh: 42 }, ... ]
//   }
//   - from·to: route.coords의 좌표 번호 (to 포함), 구간이 이어지도록
//   - level: "smooth"(원활) | "slow"(서행) | "jam"(정체) | "unknown"(데이터 없음)
//
// 데이터가 아직 없을 때 발표 시연용으로 주소에 ?trafficDemo=1을 붙이면 "예시" 표시를 단 샘플 색을 만듦

export const TRAFFIC_LEVELS = {
  smooth: { label: "원활", color: "#2e9e44" },
  slow: { label: "서행", color: "#f2a516" },
  jam: { label: "정체", color: "#e0403a" },
  unknown: { label: "정보 없음", color: "#9aa5b1" },
};

export const TRAFFIC_DEMO = typeof window !== "undefined" && new URLSearchParams(window.location.search).has("trafficDemo");

function distanceKm([lat1, lng1], [lat2, lng2]) {
  const dy = (lat2 - lat1) * 111;
  const dx = (lng2 - lng1) * 111 * Math.cos((lat1 * Math.PI) / 180);
  return Math.hypot(dx, dy);
}

// 구간마다 길이(km)를 붙이고, 등급별 합계를 냄
export function summarizeTraffic(route, traffic) {
  const coords = route?.coords ?? [];
  const km = { smooth: 0, slow: 0, jam: 0, unknown: 0 };
  const parts = (traffic?.segments ?? [])
    .filter((seg) => seg.to > seg.from && seg.from >= 0 && seg.to < coords.length)
    .map((seg) => {
      let length = 0;
      for (let i = seg.from; i < seg.to; i += 1) length += distanceKm(coords[i], coords[i + 1]);
      const level = TRAFFIC_LEVELS[seg.level] ? seg.level : "unknown";
      km[level] += length;
      return { ...seg, level, km: length, positions: coords.slice(seg.from, seg.to + 1) };
    });
  const total = Object.values(km).reduce((a, b) => a + b, 0);
  return { parts, km, total };
}

// 발표 시연용 샘플: 경로를 약 1km씩 나눠 좌표로 정해지는 등급을 붙임 (새로고침해도 같은 색)
function demoTraffic(route) {
  const coords = route.coords ?? [];
  if (coords.length < 2) return null;
  const segments = [];
  let from = 0;
  let run = 0;
  for (let i = 1; i < coords.length; i += 1) {
    run += distanceKm(coords[i - 1], coords[i]);
    if (run >= 1 || i === coords.length - 1) {
      const [lat, lng] = coords[i];
      const r = Math.abs(Math.sin(lat * 12.9898 + lng * 78.233) * 43758.5453) % 1;
      const level = r < 0.55 ? "smooth" : r < 0.8 ? "slow" : "jam";
      const last = segments[segments.length - 1];
      if (last && last.level === level) last.to = i;
      else segments.push({ from, to: i, level });
      from = i;
      run = 0;
    }
  }
  return { checkedAt: new Date().toISOString(), source: "예시 데이터", demo: true, segments };
}

// 경로의 교통 정보: 서버가 준 것 → (시연 모드면) 샘플 → 없으면 null
export function trafficOf(route) {
  if (route?.traffic?.segments?.length) return route.traffic;
  if (TRAFFIC_DEMO) return demoTraffic(route);
  return null;
}
