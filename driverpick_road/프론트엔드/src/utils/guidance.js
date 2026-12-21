function distanceMeters(a, b) {
  const latitude = (a[0] + b[0]) * Math.PI / 360;
  return Math.hypot((b[0] - a[0]) * 111000, (b[1] - a[1]) * 111000 * Math.cos(latitude));
}

export function buildTrack(coords = []) {
  if (coords.length < 2 || coords.some(point => !Array.isArray(point) || point.length !== 2 || !point.every(Number.isFinite))) return null;
  const cumulative = [0];
  for (let i = 1; i < coords.length; i++) {
    cumulative.push(cumulative[i - 1] + distanceMeters(coords[i - 1], coords[i]));
  }
  return { coords, cumulative, total: cumulative.at(-1) };
}

export function pointAtFraction(track, fraction) {
  if (!track) return null;
  const target = track.total * Math.max(0, Math.min(1, fraction));
  if (target <= 0) return track.coords[0];
  if (target >= track.total) return track.coords.at(-1);
  const end = track.cumulative.findIndex(distance => distance >= target);
  const start = end - 1;
  const span = track.cumulative[end] - track.cumulative[start];
  const t = span ? (target - track.cumulative[start]) / span : 0;
  return track.coords[start].map((value, index) => value + (track.coords[end][index] - value) * t);
}
