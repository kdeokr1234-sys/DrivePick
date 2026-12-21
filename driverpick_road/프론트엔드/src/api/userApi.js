// 로그인·별점·내 경로·공유 API (drivepick-server)
import { requestJson } from "./http";

export function signup({ loginId, password, nickname }) {
  return requestJson("POST", "/api/auth/signup", { loginId, password, nickname });
}

export function login({ loginId, password }) {
  return requestJson("POST", "/api/auth/login", { loginId, password });
}

export function fetchMe() {
  return requestJson("GET", "/api/me");
}

// 별점 1~5 (같은 경로에 다시 주면 덮어씀)
export function rateRoute(routeId, stars) {
  return requestJson("POST", "/api/ratings", { routeId, stars });
}

export function saveRoute(routeId) {
  return requestJson("POST", "/api/me/routes", { routeId });
}

export function unsaveRoute(routeId) {
  return requestJson("DELETE", `/api/me/routes/${routeId}`);
}

// 내 경로 이름 정하기 (빈 이름이면 원래 이름으로). 나에게만 보이는 이름
export function renameRoute(routeId, name) {
  return requestJson("PUT", `/api/me/routes/${routeId}/name`, { name });
}

// 내가 저장했거나 별점 준 경로
export function fetchMyRoutes() {
  return requestJson("GET", "/api/me/routes");
}

// 공유 코드 만들기 → { code, path: "/?share=코드" }
export function createShare(routeId) {
  return requestJson("POST", "/api/shares", { routeId });
}

// 공유 코드로 저장된 검색 결과 불러오기
export function openShare(code) {
  return requestJson("GET", `/api/shares/${encodeURIComponent(code)}`);
}

// 최근 검색 기록 (로그인한 상태에서 검색한 것, 최근 30개)
export function fetchHistory() {
  return requestJson("GET", "/api/me/history");
}

// 검색 기록 하나 다시 열기 → 공유 링크와 같은 형식 { request, routes, selectedRouteId }
export function openHistory(requestId) {
  return requestJson("GET", `/api/me/history/${requestId}`);
}

// 검색 기록 지우기 (화면에서만 사라지고, 별점은 학습용으로 남음)
export function deleteHistory(requestId) {
  return requestJson("DELETE", `/api/me/history/${requestId}`);
}

export function clearHistory() {
  return requestJson("DELETE", "/api/me/history");
}
