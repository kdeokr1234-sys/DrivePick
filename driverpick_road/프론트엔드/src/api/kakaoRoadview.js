export const ROADVIEW_AVAILABLE = false;
export function loadKakao() { return Promise.reject(new Error("독립 시연에서는 로드뷰 연결이 꺼져 있어요.")); }
export async function nearestPano() { return null; }
