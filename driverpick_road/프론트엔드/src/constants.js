// 경로 후보 색상 (순서대로 사용)
export const ROUTE_COLORS = ["#2563eb", "#0891b2", "#dc2626", "#9333ea", "#16a34a", "#ea580c"];

export function getRouteColor(index) {
  return ROUTE_COLORS[index % ROUTE_COLORS.length];
}