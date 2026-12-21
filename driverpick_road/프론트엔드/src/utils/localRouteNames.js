// 내 경로 이름을 이 브라우저에 저장 (서버에 이름 바꾸기 API가 없을 때 대신 씀)
// - 로그인한 사람마다 따로: drivepick_route_names_<loginId> = { routeId: "내가 정한 이름" }
// - 다른 기기·브라우저에서는 보이지 않아요

function key(user) {
  return `drivepick_route_names_${user?.loginId ?? user?.id ?? "guest"}`;
}

export function readLocalNames(user) {
  try {
    return JSON.parse(localStorage.getItem(key(user)) ?? "{}") ?? {};
  } catch {
    return {};
  }
}

export function writeLocalName(user, routeId, name) {
  const names = readLocalNames(user);
  if (name) names[routeId] = name;
  else delete names[routeId];
  try {
    localStorage.setItem(key(user), JSON.stringify(names));
  } catch {
    // 저장이 막힌 브라우저
  }
}

// 서버 목록에 브라우저에 저장한 이름을 덮어씀 (서버에 정한 이름이 있으면 그걸 우선)
export function applyLocalNames(user, routes) {
  const names = readLocalNames(user);
  return routes.map((route) => {
    const local = names[route.routeId];
    if (!local || route.customName) return route;
    return { ...route, name: local, customName: local, defaultName: route.defaultName ?? route.name, localName: true };
  });
}
