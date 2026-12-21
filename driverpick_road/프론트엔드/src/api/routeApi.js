// 경로 요청을 보내고 결과를 받는 곳
// - 백엔드 서버를 켜고 쓸 때: 프로젝트 폴더의 .env.local에 VITE_USE_BACKEND=true 를 넣고 npm run dev 재시작
// - 넣지 않으면 전부 Mock(테스트) 데이터로 동작

import { buildMockResponse } from "./mockApi";
import { requestJson } from "./http";
import { setSearchArea } from "./placeApi";
import { findPreference, legacyToPrefs, normalizeOptions } from "../config/driveOptions";

export const USE_BACKEND = import.meta.env.VITE_USE_BACKEND === "true";

/*
  서버 종류는 지원 목록을 성공적으로 받아온 뒤에만 결정.
  v2: /api/routes/options, v1: /api/route-prefs.
  일시적인 연결 실패·502·잘못된 응답을 구버전 서버로 해석하지 않음.
*/
let serverKind = "unknown";
let serverPrefs = null;
let serverDurations = null;
let serverAreas = null;
let serverLoop = null;
let serverStatus = USE_BACKEND ? "idle" : "mock";
let serverError = null;

// 실제 데이터 범위. 도로 스냅과 최종 지원 여부는 서버가 검증.
export const SERVICE_AREA = { minLat: 37.1, maxLat: 38.07, minLng: 126.75, maxLng: 127.89 };

export function getServerPrefs() {
  return serverPrefs;
}

export function getServerLoop() {
  return serverLoop;
}

export function getServerInfo() {
  return {
    kind: serverKind, prefs: serverPrefs, durations: serverDurations,
    areas: serverAreas, loop: serverLoop, status: serverStatus, error: serverError,
  };
}

// 재시도 후 성공/실패 상태도 화면에 전달. 구독 해제 가능.
const listeners = new Set();

export function subscribeServerInfo(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function publishServerInfo() {
  const info = getServerInfo();
  for (const listener of listeners) listener(info);
}

let loading = null;
const DISCOVERY_TIMEOUT_MS = 4000;
const RETRY_DELAYS_MS = [300, 800];
const DISCOVERY_ERROR = "경로 서버의 지원 목록을 확인하지 못했어요. 잠시 뒤 다시 시도해 주세요.";

export function loadServerPrefs() {
  if (!USE_BACKEND || serverStatus === "ready") return Promise.resolve(serverPrefs);
  if (loading) return loading; // 화면 초기화·검색·공유 링크의 동시 조회를 한 번으로 합침
  serverStatus = "loading";
  serverError = null;
  loading = askServer().then((info) => {
    serverKind = info.kind;
    serverPrefs = info.prefs;
    serverDurations = info.durations ?? null;
    serverAreas = info.areas ?? null;
    serverLoop = info.loop ?? null;
    if (serverKind === "v2") {
      setSearchArea(SERVICE_AREA, serverAreas ? `서비스 지역(${serverAreas.join("·")})` : "서비스 지역");
    }
    serverStatus = "ready";
    publishServerInfo();
    return serverPrefs;
  }).catch((cause) => {
    serverStatus = "error";
    serverError = DISCOVERY_ERROR;
    publishServerInfo();
    throw new Error(DISCOVERY_ERROR, { cause });
  }).finally(() => {
    loading = null; // 실패한 Promise를 캐시하지 않음: 다음 검색/다시 시도에서 새로 조회
  });
  publishServerInfo();
  return loading;
}

// 실제 API 경로가 없다는 응답에 한해서만 v1 조회. 502 등은 재시도 후 오류.
function missingEndpoint(error) {
  return error?.status === 404 || error?.status === 405;
}

async function readCapabilities(path, parse) {
  for (let attempt = 0; ; attempt++) {
    try {
      const data = await requestJson("GET", path, undefined, { timeoutMs: DISCOVERY_TIMEOUT_MS });
      const info = parse(data);
      if (!info) throw new Error("지원 목록 응답 형식이 올바르지 않아요.");
      return info;
    } catch (error) {
      if (missingEndpoint(error) || attempt >= RETRY_DELAYS_MS.length) throw error;
      await new Promise((resolve) => setTimeout(resolve, RETRY_DELAYS_MS[attempt]));
    }
  }
}

async function askServer() {
  try {
    return await readCapabilities("/api/routes/options", (data) => {
      if (!Array.isArray(data?.preferences) ||
          !data.preferences.every((item) => typeof item?.id === "string")) return null;
      const ids = data.preferences.map((item) => item.id);
      if (typeof data.outing?.id === "string") ids.push(data.outing.id);
      return {
        kind: "v2",
        prefs: [...new Set(ids.filter((id) => findPreference(id)))],
        durations: Array.isArray(data.durationsMin) && data.durationsMin.length > 0 ? data.durationsMin : null,
        areas: Array.isArray(data.areas) ? data.areas : null,
      };
    });
  } catch (error) {
    if (!missingEndpoint(error)) throw error;
  }
  return readCapabilities("/api/route-prefs", (data) => {
    if (!Array.isArray(data?.prefs) || !data.prefs.every((id) => typeof id === "string")) return null;
    const V1 = { winding: "curve", leisure: "culture" };
    return {
      kind: "v1",
      prefs: [...new Set(data.prefs.map((id) => V1[id] ?? id).filter((id) => findPreference(id)))],
      loop: data.loop && Array.isArray(data.loop.prefs)
        ? { ...data.loop, prefs: data.loop.prefs.map((id) => V1[id] ?? id) }
        : null,
    };
  });
}

// 한 바퀴 돌기에서 경유지·취향을 골랐는지 (지금 서버들은 출발지·시간만 계산)
function usesLoopWizard(request) {
  return Boolean(request.waypoint) || (request.loopOptions?.prefs ?? []).length > 0;
}

// 한 바퀴 돌기 요청을 서버가 실제로 계산할 수 있는지
function loopSupported(request) {
  if (!usesLoopWizard(request)) return true; // 출발지·시간만: 서버가 계산
  if (!serverLoop) return false;
  return (request.loopOptions?.prefs ?? []).every((id) => serverLoop.prefs.includes(id));
}

// 백엔드가 실제 계산을 지원하는지. 지원 목록이 확인된 이후에만 판단.
// - 목적지: 선택한 취향 모두 지원할 때 (미지원이면 오류, Mock 금지)
// - 한 바퀴: 출발지·시간만 또는 서버가 지원하는 경유지·취향
export function isBackendRequest(request) {
  if (!USE_BACKEND || serverStatus !== "ready") return false;
  if (request.mode === "loop") return loopSupported(request);
  if (request.mode !== "destination") return false;
  return legacyToPrefs(request.options ?? {}).every((id) => serverPrefs.includes(id));
}

/*
  화면 안에서 쓰는 요청 형식 (좌표는 [위도, 경도])
  목적지: { mode: "destination", start: { name, position }, end: { name, position },
           options: { prefs: ["water", "curve"] 최대 3개, compare: true(기본·숲길 선호 비교) } }
  한 바퀴: { mode: "loop", start, durationMin, waypoint: { name, position } | null, loopOptions }
  서버마다 실제로 보내는 모양은 toServerBody에서 바꿈
*/
export function buildRouteRequest({ mode, start, end, options, durationMin, waypoint = null, loopOptions = null }) {
  if (mode === "loop") {
    return { mode, start, durationMin, waypoint, loopOptions };
  }
  return { mode, start, end, options };
}

// 가장 가까운 허용 시간 (예: 80분 → 90분)
function nearestDuration(minutes) {
  if (!serverDurations) return minutes;
  return serverDurations.reduce((best, d) => (Math.abs(d - minutes) < Math.abs(best - minutes) ? d : best));
}

// 실제로 서버에 보낼 본문
function toServerBody(request) {
  if (request.mode === "loop") {
    const { loopOptions, waypoint, ...rest } = request;
    if (!serverLoop) return { mode: rest.mode, start: rest.start, durationMin: nearestDuration(rest.durationMin) };
    const allowed = serverLoop.options ?? [];
    const V1 = { curve: "winding", culture: "leisure" };
    const options = { prefs: (loopOptions?.prefs ?? []).map((id) => V1[id] ?? id) };
    for (const flag of ["avoidAlleys", "differentReturn"]) {
      if (allowed.includes(flag)) options[flag] = Boolean(loopOptions?.[flag]);
    }
    return { ...rest, waypoint: waypoint ?? null, options };
  }

  const { mode, start, end } = request;
  const { prefs, shape, scenery } = normalizeOptions(request.options ?? {});
  if (request.options?.compare) {
    // 기본·숲길(녹지) 선호 비교: 서버가 comparison을 주는 예전 형식 그대로 (카드 id fastest / scenery)
    return { mode, start, end, options: { shape: null, scenery: ["green"] } };
  }
  if (serverKind === "v2") return { mode, start, end, options: { preferences: prefs } };
  if (serverKind === "v1") {
    const V1 = { curve: "winding", culture: "leisure" };
    return { mode, start, end, options: { relaxed: false, prefs: prefs.map((id) => V1[id] ?? id), shape, scenery } };
  }
  throw new Error(DISCOVERY_ERROR);
}

// 서버 오류 중 영어로 오는 것 → 화면 문구
function friendlyError(message) {
  if (/No eligible road/i.test(message)) {
    const where = serverAreas ? ` (${serverAreas.join("·")})` : "";
    return `출발지·목적지 1km 안에 갈 수 있는 도로가 없어요. 서비스 지역${where} 안의 큰길 근처로 골라 주세요.`;
  }
  return message;
}

/*
  프론트엔드가 쓰는 응답 형식
  { routes: [ { id, name, distanceKm, durationMin, isMock, routeId,
                features: [문자열], reason, roads: [도로명], coords: [[lat, lng], ...],
                prefScores: { curve, straight, forest, water, leisure, quiet, culture } (0~1, 없으면 null) } ],
    notices: [안내 문구],
    comparison: { id, routeIds: ["fastest", "scenery"] } | null,   // 선호 저장용 (로그인했을 때)
    recommendedRouteId: string | null,                              // 추천 카드 id (숫자 routeId와 다름)
    personalizationApplied: boolean,                                // RF가 실제로 추천에 반영됐는지
    requestId }
*/
export async function fetchRoutes(request) {
  // 첫 조회 중이면 기다리고, 실패 상태면 다시 조회. 실패 시 Mock으로 가지 않고 오류 전달.
  if (USE_BACKEND) await loadServerPrefs();

  if (USE_BACKEND && request.mode === "destination" && !isBackendRequest(request)) {
    const unsupported = legacyToPrefs(request.options ?? {}).filter((id) => !serverPrefs.includes(id));
    const labels = unsupported.map((id) => findPreference(id)?.label ?? id);
    throw new Error(`아직 서버가 지원하지 않는 취향이에요: ${labels.join(" · ")}. 해당 옵션을 해제한 후 다시 찾아 주세요.`);
  }

  if (isBackendRequest(request)) {
    try {
      // 경로 POST는 자동 재전송하지 않음 (DB 검색 기록 중복 방지).
      const data = await requestJson("POST", "/api/routes", toServerBody(request), { timeoutMs: 30000 });
      if (request.mode === "destination" &&
          (!Array.isArray(data.routes) || data.routes.some((route) => route?.isMock !== false))) {
        throw new Error("서버에서 실제 도로 경로를 확인하지 못했어요. 다시 시도해 주세요.");
      }
      return normalizeResponse(data);
    } catch (error) {
      throw new Error(friendlyError(error.message));
    }
  }

  // 명시적으로 Mock 모드이거나, 아직 미구현인 순환 경유지·취향의 예시만 유지.
  await new Promise((resolve) => setTimeout(resolve, 400));
  const mock = buildMockResponse(request);
  if (USE_BACKEND && request.mode === "loop") {
    mock.notices = [
      serverLoop
        ? "고른 취향 중 아직 서버가 계산하지 않는 것이 있어 예시 코스를 보여줘요."
        : "지금 서버는 경유지·취향 순환 코스를 아직 계산하지 않아 예시 코스를 보여줘요.",
      ...mock.notices,
    ];
  }
  return { comparison: null, recommendedRouteId: null, personalizationApplied: false, ...mock };
}

// 백엔드 응답을 화면에서 쓰는 형식으로 정리
// - 빠진 필드는 기본값으로 채우고, 직선·곡선 점수(shapeScore)는 경로 특징에 보여줌
// - 취향 점수: v2는 preferenceScores(+ 나들이는 scores.culture), v1은 prefScores
const SHAPE_LABEL = { straight: "직선", curve: "곡선" };
// 예전 서버가 보내는 경로 이름 → 화면의 취향 이름
const LEGACY_ROUTE_NAME = {
  "곡선 위주 경로": "곡선길 경로",
  "직선 위주 경로": "직선길 경로",
  "녹지 경로": "숲길 경로",
  "와인딩 경로": "곡선길 경로",
};

function prefScoresOf(route) {
  if (route.preferenceScores) {
    // 나들이(culture)는 경로 일부라도 데이터가 없으면 null (0점으로 바꾸지 않음)
    return { ...route.preferenceScores, culture: route.scores?.culture ?? null };
  }
  if (route.prefScores) {
    const { winding, leisure, ...rest } = route.prefScores; // v1 이름 → 지금 이름
    return { ...rest, curve: rest.curve ?? winding ?? null, culture: rest.culture ?? leisure ?? null };
  }
  return undefined;
}

export function normalizeResponse(data) {
  const routes = (data.routes ?? []).map((route) => {
    const features = [...(route.features ?? [])];
    const label = SHAPE_LABEL[route.id];
    if (label && typeof route.shapeScore === "number" && !features.some((text) => text.includes(label))) {
      features.push(`${label} 점수 ${route.shapeScore.toFixed(2)}`);
    }
    return {
      ...route,
      name: LEGACY_ROUTE_NAME[route.name] ?? route.name ?? route.id,
      features,
      roads: route.roads ?? [],
      isMock: route.isMock ?? false,
      prefScores: prefScoresOf(route),
    };
  });
  return {
    ...data,
    routes,
    notices: data.notices ?? [],
    comparison: data.comparison ?? null,
    recommendedRouteId: data.recommendedRouteId ?? null,
    // 승진님 문서: 최상위 personalizationApplied가 true일 때만 "내 취향 반영" (mlReady만으로 켜지 않음)
    personalizationApplied: data.personalizationApplied === true || (serverKind === "v1" && Boolean(data.personalization?.mlReady)),
  };
}

// 사용자가 고른 선호 경로 저장 (백엔드가 로그인한 사용자의 가중치를 갱신)
export function saveRouteChoice(comparisonId, selectedRouteId) {
  return requestJson("POST", "/api/route-choices", { comparisonId, selectedRouteId });
}
