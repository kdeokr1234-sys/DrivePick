// 선택한 경로를 밖으로 내보내기
// - GPX 파일: 경로 좌표를 그대로 담은 표준 파일 (OsmAnd, 가민 등 GPX를 지원하는 내비·앱에서 사용)
// - 구글 지도 / 카카오맵 링크: 경로 중간 지점을 경유지로 넣은 '근사 경로'
//   (국내 내비·지도 앱은 외부 경로를 그대로 받지 못하고 경유지 몇 개만 받을 수 있음)
// 좌표 형식은 [위도, 경도]

function escapeXml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmt(value) {
  return Number(value).toFixed(6);
}

// GPX 1.1 문서 만들기
export function buildGpx(route, { startName, endName }) {
  const coords = route.coords;
  const first = coords[0];
  const last = coords[coords.length - 1];
  const desc = [
    `${route.distanceKm}km`,
    route.durationMin != null ? `약 ${Math.round(route.durationMin)}분` : null,
    route.isMock ? "예시(Mock) 데이터" : null,
  ]
    .filter(Boolean)
    .join(" · ");

  const points = coords.map(([lat, lng]) => `      <trkpt lat="${fmt(lat)}" lon="${fmt(lng)}"/>`).join("\n");

  return `<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="DrivePick" xmlns="http://www.topografix.com/GPX/1/1">
  <metadata>
    <name>${escapeXml(`DrivePick - ${route.name}`)}</name>
    <desc>${escapeXml(desc)}</desc>
    <time>${new Date().toISOString()}</time>
  </metadata>
  <wpt lat="${fmt(first[0])}" lon="${fmt(first[1])}"><name>${escapeXml(`출발: ${startName}`)}</name></wpt>
  <wpt lat="${fmt(last[0])}" lon="${fmt(last[1])}"><name>${escapeXml(`도착: ${endName}`)}</name></wpt>
  <trk>
    <name>${escapeXml(route.name)}</name>
    <desc>${escapeXml(desc)}</desc>
    <trkseg>
${points}
    </trkseg>
  </trk>
</gpx>
`;
}

// GPX 파일 내려받기
export function downloadGpx(route, names) {
  const gpx = buildGpx(route, names);
  const blob = new Blob([gpx], { type: "application/gpx+xml" });
  const url = URL.createObjectURL(blob);
  // 파일 이름은 영문으로 (한글 파일 이름은 일부 브라우저에서 "download"로 바뀌는 경우가 있음)
  // 경로 이름·출발·도착 같은 한글 정보는 파일 안(name, desc)에 들어 있음
  const date = new Date().toISOString().slice(0, 10).replace(/-/g, "");
  const id = String(route.id).replace(/[^A-Za-z0-9_-]/g, "") || "route";
  const link = document.createElement("a");
  link.href = url;
  link.download = `DrivePick_${id}_${date}.gpx`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// 경로를 길이 기준으로 n+1등분한 지점 n개 (경유지용)
export function sampleWaypoints(coords, count) {
  const dist = (a, b) => {
    const dy = (b[0] - a[0]) * 111000;
    const dx = (b[1] - a[1]) * 111000 * Math.cos((a[0] * Math.PI) / 180);
    return Math.hypot(dx, dy);
  };
  const cumulative = [0];
  for (let i = 1; i < coords.length; i++) cumulative.push(cumulative[i - 1] + dist(coords[i - 1], coords[i]));
  const total = cumulative[cumulative.length - 1];
  const result = [];
  let j = 0;
  for (let k = 1; k <= count; k++) {
    const target = (total * k) / (count + 1);
    while (j < cumulative.length - 1 && cumulative[j] < target) j++;
    result.push(coords[j]);
  }
  return result;
}

const pair = ([lat, lng]) => `${fmt(lat)},${fmt(lng)}`;

// 구글 지도 길찾기 링크 (모바일 브라우저는 경유지 3개까지 지원)
export function googleMapsUrl(route) {
  const coords = route.coords;
  const params = new URLSearchParams({
    api: "1",
    origin: pair(coords[0]),
    destination: pair(coords[coords.length - 1]),
    waypoints: sampleWaypoints(coords, 3).map(pair).join("|"),
    travelmode: "driving",
  });
  return `https://www.google.com/maps/dir/?${params}`;
}

// 카카오맵 길찾기 링크 (출발·경유지 2개·도착, 자동차)
export function kakaoMapUrl(route) {
  const coords = route.coords;
  const [vp, vp2] = sampleWaypoints(coords, 2);
  const params = new URLSearchParams({
    sp: pair(coords[0]),
    vp: pair(vp),
    vp2: pair(vp2),
    ep: pair(coords[coords.length - 1]),
    by: "car",
  });
  return `https://m.map.kakao.com/scheme/route?${params}`;
}
