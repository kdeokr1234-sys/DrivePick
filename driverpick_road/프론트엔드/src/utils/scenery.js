// Each route has its own representative photo. The home photos are separate.
const routePhotos = {
  fastest: "route-base",
  water: "route-water",
  forest: "route-forest",
  curve: "route-curve",
  straight: "route-straight",
  leisure: "route-leisure",
  quiet: "route-quiet",
  culture: "route-culture",
  loopA: "route-loop-river",
  loopB: "route-loop-park",
  loopC: "route-loop-avenue",
};
const photoPool = [...Object.values(routePhotos), "route-spare"];

// Reserve the matching image for known route IDs first, then assign a photo
// that is still unused to any new or unrecognized route.
export function assignScenery(routes) {
  const images = new Map();
  const used = new Set();
  for (const route of routes) {
    const photo = routePhotos[route.id];
    if (photo && !used.has(photo)) {
      images.set(route.id, "/scenery/" + photo + ".webp");
      used.add(photo);
    }
  }
  for (const route of routes) {
    if (images.has(route.id)) continue;
    const photo = photoPool.find((candidate) => !used.has(candidate));
    images.set(route.id, photo ? "/scenery/" + photo + ".webp" : null);
    if (photo) used.add(photo);
  }
  return images;
}
export function preferenceTrend(delta) {
  if (Math.abs(delta) < 0.005) return '비슷함';
  return delta > 0 ? '더 풍부함' : '조금 적음';
}

