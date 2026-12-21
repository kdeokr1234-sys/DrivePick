// 실시간 교통: 우리 Vercel 서버 함수(/api/traffic)에 경로 좌표를 보내 구간별 원활·서행·정체를 받음
// (ITS 인증키는 서버 함수에만 있음 — api/traffic.js 참고)
import { requestJson } from "./http";

export async function fetchLiveTraffic(routes) {
  const body = {
    routes: routes
      .filter((route) => route.coords?.length >= 2)
      .map((route) => ({ id: route.id, coords: route.coords })),
  };
  if (!body.routes.length) return {};
  const data = await requestJson("POST", "/api/traffic", body, { timeoutMs: 40_000 });
  return data.routes ?? {};
}
