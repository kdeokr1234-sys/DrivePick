// 풍경 미리보기(로드뷰)에 쓸 지점 고르기
// - 서버(덕렬님 대표 구간)가 경로마다 viewpoints를 주면 그걸 씀:
//     viewpoints: [{ lat, lng, heading, pref, score, roadName, label }]
//     heading = 진행 방향(도, 북쪽 0·시계 방향), pref = 취향 id("water" 등), score = 그 구간 취향 점수(0~1)
// - 없으면 경로를 고르게 나눈 지점 (출발·도착 바로 옆은 빼고)
import { findPreference } from "../config/driveOptions";

function distanceM([lat1, lng1], [lat2, lng2]) {
  const dy = (lat2 - lat1) * 111000;
  const dx = (lng2 - lng1) * 111000 * Math.cos((lat1 * Math.PI) / 180);
  return Math.hypot(dx, dy);
}

// a → b 방향 (도, 북쪽 0, 시계 방향)
export function bearing([lat1, lng1], [lat2, lng2]) {
  const toRad = Math.PI / 180;
  const y = Math.sin((lng2 - lng1) * toRad) * Math.cos(lat2 * toRad);
  const x =
    Math.cos(lat1 * toRad) * Math.sin(lat2 * toRad) -
    Math.sin(lat1 * toRad) * Math.cos(lat2 * toRad) * Math.cos((lng2 - lng1) * toRad);
  return (Math.atan2(y, x) / toRad + 360) % 360;
}

function serverLabel(vp) {
  const pref = findPreference(vp.pref);
  const parts = [];
  if (pref && typeof vp.score === "number") parts.push(`${pref.label} ${vp.score.toFixed(2)}`);
  if (vp.roadName) parts.push(vp.roadName);
  return parts.join(" · ") || "대표 구간";
}

export function pickViewpoints(route, count = 4) {
  const coords = route?.coords ?? [];
  if (coords.length < 2) return [];

  if (Array.isArray(route.viewpoints) && route.viewpoints.length > 0) {
    return route.viewpoints
      .filter((vp) => Number.isFinite(vp.lat) && Number.isFinite(vp.lng))
      .slice(0, 8)
      .map((vp, i) => ({
        id: `${route.id}-vp${i}`,
        position: [vp.lat, vp.lng],
        heading: Number.isFinite(vp.heading) ? vp.heading : null,
        label: vp.label ?? serverLabel(vp),
        source: "server",
      }));
  }

  // 경로를 따라 누적 거리
  const cum = [0];
  for (let i = 1; i < coords.length; i += 1) cum.push(cum[i - 1] + distanceM(coords[i - 1], coords[i]));
  const total = cum[cum.length - 1];
  if (total < 1000) return [];

  const points = [];
  let j = 1;
  for (let k = 1; k <= count; k += 1) {
    const target = (total * k) / (count + 1);
    while (j < coords.length - 1 && cum[j] < target) j += 1;
    const seg = cum[j] - cum[j - 1] || 1;
    const t = Math.min(Math.max((target - cum[j - 1]) / seg, 0), 1);
    const [a, b] = [coords[j - 1], coords[j]];
    points.push({
      id: `${route.id}-even${k}`,
      position: [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t],
      heading: bearing(a, b),
      label: `출발 후 약 ${(target / 1000).toFixed(1)}km`,
      source: "even",
    });
  }
  return points;
}
