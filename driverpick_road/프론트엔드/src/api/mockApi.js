// 백엔드가 없는 동안 쓰는 가짜(Mock) 경로 응답
// routeApi.js가 USE_MOCK = true일 때 이 함수를 불러요.

import { MOCK_DESTINATION, MOCK_LOOP } from "../data/mockRoutes";
import { findPreference, normalizeOptions } from "../config/driveOptions";

const DURATION_NOTE = "평균 속도 기준"; // 소요시간은 도로별 평균 속도로 계산한 값 (실시간 교통 아님)

// 두 좌표 사이 거리(m), 입력 위치가 Mock 위치와 다른지 확인할 때 사용
function distanceMeters([lat1, lng1], [lat2, lng2]) {
  const dy = (lat2 - lat1) * 111000;
  const dx = (lng2 - lng1) * 111000 * Math.cos((lat1 * Math.PI) / 180);
  return Math.hypot(dx, dy);
}

function makeRoute(id, name, reason, raw) {
  const features = [...raw.features];
  const prefScores = {};
  const baseScores = {forest:0.43,water:0.15,culture:0.34};
  const labels = {'녹지':'forest','수변':'water','볼거리':'culture'};
  if (id === 'fastest') Object.assign(prefScores,baseScores);
  else for (const feature of features) {
    const m = feature.match(/^(녹지|수변|볼거리) 점수 [0-9.]+ → ([0-9.]+)$/);
    if(m) prefScores[labels[m[1]]] = Number(m[2]);
  }
  if (id !== "fastest") {
    features.push(`최단 거리 대비 ${raw.detourRatio.toFixed(2)}배`);
    if (raw.overlap >= 0.8) features.push(`기본 경로와 ${Math.round(raw.overlap * 100)}% 겹침`);
  }
  return {
    id,
    prefScores,
    name,
    distanceKm: raw.distanceKm,
    durationMin: raw.durationMin,
    durationNote: DURATION_NOTE,
    isMock: true,
    features,
    reason,
    roads: raw.roads,
    coords: raw.coords,
  };
}

// 예시 데이터에서 취향마다 보여줄 경로 (예시 데이터에 없는 여유길·조용한길은 비슷한 경로로 대신)
const MOCK_BY_PREF = {
  curve: { key: "curve", reason: "굽은 길과 오르내리는 길을 우선했어요." },
  straight: { key: "straight", reason: "곧게 뻗은 도로를 우선했어요." },
  forest: { key: "scenery:green", reason: "녹지·숲 점수가 높은 도로를 우선했어요." },
  water: { key: "scenery:water", reason: "강·호수 가까운 도로를 우선했어요." },
  leisure: { key: "scenery:tree", reason: "쉴 곳이 많은 길을 우선했어요. (예시: 가로수길 데이터로 대신 보여줘요)" },
  quiet: { key: "relaxed", reason: "교차로가 적고 조용한 길을 우선했어요. (예시: 정체가 적은 경로 데이터로 대신 보여줘요)" },
  culture: { key: "scenery:culture", reason: "문화시설 근처 도로를 우선했어요." },
};

function buildDestination(request) {
  const options = normalizeOptions(request.options);
  const all = MOCK_DESTINATION.routes;
  const routes = [
    makeRoute("fastest", "기본 경로", "거리가 가장 짧은 경로예요. 다른 경로와 비교하는 기준이에요.", all.fastest),
  ];
  // 서버처럼 고른 취향마다 경로 카드 하나
  for (const id of options.prefs) {
    const mock = MOCK_BY_PREF[id];
    if (mock && all[mock.key]) routes.push(makeRoute(id, `${findPreference(id).label} 경로`, mock.reason, all[mock.key]));
  }

  const notices = [];
  const far =
    distanceMeters(request.start.position, MOCK_DESTINATION.start) > 300 ||
    distanceMeters(request.end.position, MOCK_DESTINATION.end) > 300;
  if (far) {
    notices.push(
      `Mock 데이터라서 입력한 위치와 관계없이 '${MOCK_DESTINATION.startName} → ${MOCK_DESTINATION.endName}' 예시 경로를 보여줘요.`
    );
  }
  return { routes, notices };
}

// 순환 코스를 출발지에서 가장 먼 지점에서 나눠 가는 길·오는 길로 (지도에 두 색으로 그림)
function splitLegs(coords) {
  let far = 0;
  let best = -1;
  coords.forEach((point, index) => {
    const d = distanceMeters(coords[0], point);
    if (d > best) {
      best = d;
      far = index;
    }
  });
  return [
    { label: "가는 길", coords: coords.slice(0, far + 1) },
    { label: "오는 길", coords: coords.slice(far) },
  ];
}

function buildLoop(request) {
  const prefs = request.loopOptions?.prefs ?? [];
  const tags = prefs.map((id) => findPreference(id)?.label).filter(Boolean);
  const routes = MOCK_LOOP.routes.map((raw, index) => ({
    legs: splitLegs(raw.coords),
    tags,
    id: raw.id,
    name: `코스 ${"ABC"[index]} · ${raw.name}`,
    distanceKm: raw.distanceKm,
    durationMin: raw.durationMin,
    durationNote: DURATION_NOTE,
    isMock: true,
    features: raw.features,
    reason: `${MOCK_LOOP.startName}에서 출발해 여러 도로를 지나 출발지로 돌아오는 순환 코스예요.`,
    roads: raw.roads,
    coords: raw.coords,
  }));

  const notices = [
    `희망시간 ${request.durationMin}분은 Mock 데이터에 반영되지 않아요. 실제로는 알고리즘이 ${request.durationMin}분 내외 코스를 계산해요.`,
  ];
  if (request.waypoint) {
    notices.unshift(`예시 코스라서 고른 경유지(${request.waypoint.name})를 지나지 않아요.`);
  }
  if (distanceMeters(request.start.position, MOCK_LOOP.start) > 300) {
    notices.unshift(`Mock 데이터라서 입력한 위치와 관계없이 '${MOCK_LOOP.startName}' 출발 예시 코스를 보여줘요.`);
  }
  return { routes, notices };
}

export function buildMockResponse(request) {
  return request.mode === "loop" ? buildLoop(request) : buildDestination(request);
}
