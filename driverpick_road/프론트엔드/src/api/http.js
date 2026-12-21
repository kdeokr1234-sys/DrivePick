// 서버 요청 공통 코드 + 로그인 정보(토큰) 보관
// - 로그인하면 토큰을 브라우저(localStorage)에 저장하고, 모든 요청에 자동으로 붙여요.
// - 서버가 "로그인 만료"(401)라고 하면 저장된 로그인 정보를 지우고 화면에 알려요.

const SESSION_KEY = "drivepick_isolated_preview_session";
export const AUTH_EXPIRED_EVENT = "drivepick-auth-expired";

export function getSession() {
  try {
    const saved = JSON.parse(localStorage.getItem(SESSION_KEY) ?? "null");
    return saved?.token && saved?.user ? saved : null;
  } catch {
    return null;
  }
}

export function setSession(session) {
  try {
    localStorage.setItem(SESSION_KEY, JSON.stringify(session));
  } catch {
    // 저장이 막힌 브라우저에서는 새로고침하면 로그아웃돼요
  }
}

export function clearSession() {
  try {
    localStorage.removeItem(SESSION_KEY);
  } catch {
    // 무시
  }
}

// timeoutMs: 이 시간 안에 응답이 없으면 기다리기를 멈춤 (서버 계산은 이미 진행됐을 수 있어서 다시 보내지는 않음)
export async function requestJson(method, url, body, { timeoutMs } = {}) {
  if (import.meta.env.DRIVEPICK_ISOLATED === "true") throw new Error("독립 시연에서는 서버 API가 연결되지 않아요.");
  const session = getSession();
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (session) headers.Authorization = `Bearer ${session.token}`;

  const controller = timeoutMs ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
  let response;
  let data;
  try {
    response = await fetch(url, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller?.signal,
    });
    // 헤더 수신뿐 아니라 JSON 본문 수신에도 timeout 적용.
    data = await response.json().catch((error) => {
      if (controller?.signal.aborted) throw error;
      return null;
    });
  } catch {
    if (controller?.signal.aborted) {
      throw new Error(`서버 응답이 ${Math.round(timeoutMs / 1000)}초 넘게 없어요. 잠시 뒤 다시 시도해 주세요.`);
    }
    throw new Error("서버에 연결할 수 없어요. 서버가 켜져 있는지 확인해 주세요.");
  } finally {
    if (timer) clearTimeout(timer);
  }
  if (response.status === 401 && session) {
    clearSession();
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
  }
  if (!response.ok) {
    const error = new Error(data?.error ?? `서버 오류 (${response.status})`);
    error.status = response.status;
    // 서버에 이 주소 자체가 없음 (예: 이름 바꾸기 API가 없는 서버) — 우리 서버 오류는 항상 {"error": ...}
    error.missingApi = response.status === 405 || (response.status === 404 && !data?.error);
    throw error;
  }
  if (!data) throw new Error("서버 응답을 읽을 수 없어요.");
  return data;
}
