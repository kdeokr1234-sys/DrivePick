const paths = {
  arrow: ["M4 12h15", "m13 6 6 6-6 6"],
  link: ["m10 13 4-4", "M8 16H6a4 4 0 0 1 0-8h5", "M13 8h5a4 4 0 0 1 0 8h-5"],
  user: ["M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z", "M4 20v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2"],
  mapPin: ["M20 10c0 6-8 11-8 11S4 16 4 10a8 8 0 1 1 16 0Z", "M12 13a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z"],
  gas: ["M3 21h12", "M5 21V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v17", "M5 10h8", "M13 14h2a2 2 0 0 1 2 2v2a1.5 1.5 0 0 0 3 0V9l-3-3", "M20 10h-2a1 1 0 0 1-1-1V6"],
  traffic: ["m4 10 2-5h12l2 5", "M4 10h16l1 2v6H3v-6Z", "M5 18v2m14-2v2M7 14h2m6 0h2"],
  parking: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M10 16V8h3a2.5 2.5 0 1 1 0 5h-3"],
  coffee: ["M4 9h13v5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5Z", "M17 10h2a2 2 0 0 1 0 4h-2", "M2 21h19M8 3v3m4-3v3"],
  forest: ["m12 2 6 8h-3l5 7H4l5-7H6Z", "M12 17v5"],
  water: ["M2 7c2.5 0 2.5-2 5-2s2.5 2 5 2 2.5-2 5-2 2.5 2 5 2", "M2 13c2.5 0 2.5-2 5-2s2.5 2 5 2 2.5-2 5-2 2.5 2 5 2", "M2 19c2.5 0 2.5-2 5-2s2.5 2 5 2 2.5-2 5-2 2.5 2 5 2"],
  culture: ["m3 8 9-5 9 5H3Z", "M5 11v7m5-7v7m4-7v7m5-7v7M3 21h18"],
  curve: ["M3 21c0-9 15-5 15-11a4 4 0 0 0-8 0", "M13 3h6v6"],
  straight: ["M5 21 19 3M11 3h8v8"],
  quiet: ["M4 19c5-1 5-11 16-15-1 10-5 16-12 16H4Z", "m4 20 9-9"],
  view: ["M3 18 9 9l4 5 3-4 5 8H3Z", "M16 3h4v4"],
  route: ["M5 17a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M19 2a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M8 20h6a4 4 0 0 0 0-8h-4a4 4 0 0 1 0-8h6"],
  camera: ["M4 7h4l2-3h4l2 3h4a1 1 0 0 1 1 1v12H3V8a1 1 0 0 1 1-1Z", "M12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z"],
  bookmark: ["M6 3h12v18l-6-4-6 4Z"],
  download: ["M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"],
  chevron: ["m9 5 7 7-7 7"],
  mouse: ["M9 3h6a5 5 0 0 1 5 5v7a8 8 0 0 1-16 0V8a5 5 0 0 1 5-5Z", "M12 7v4"],
};

const preferenceIcons = {
  water: "water", forest: "forest", curve: "curve", straight: "straight",
  leisure: "coffee", quiet: "quiet", culture: "culture",
  loopA: "water", loopB: "forest", loopC: "quiet",
};

export function preferenceIcon(id) {
  return preferenceIcons[id] ?? "route";
}

export default function UiIcon({ name, size = 18, className = "" }) {
  return (
    <svg className={className} viewBox="0 0 24 24" width={size} height={size} fill="none"
      stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {(paths[name] ?? paths.mapPin).map((d, index) => <path key={index} d={d} />)}
    </svg>
  );
}

// Leaflet's custom marker takes markup. Only paths defined above are used.
export function iconMarkup(name, size = 20) {
  const body = (paths[name] ?? paths.mapPin).map(d => `<path d="${d}"/>`).join("");
  return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
}
