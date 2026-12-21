// 모바일 결과 화면: 결과 패널을 지도 위에 떠 있는 "끌어올리는 시트"로 씀 (화면 폭 750px 이하에서만)
// - 손잡이를 위아래로 끌면 높이가 따라오고, 놓으면 가까운 높이(작게·중간·크게)로 붙음
// - 손잡이를 탭(또는 Enter)하면 중간 ↔ 크게로 바뀜
import { useEffect, useRef, useState } from "react";

const SNAPS = [0.2, 0.46, 0.88];        // 화면(지도 영역) 높이 대비
const DEFAULT_SNAP = 1;
const MOBILE = "(max-width: 750px)";

export function useBottomSheet(panelRef, active) {
  const [mobile, setMobile] = useState(() => typeof matchMedia === "function" && matchMedia(MOBILE).matches);
  const [snap, setSnap] = useState(DEFAULT_SNAP);
  const drag = useRef(null);
  const enabled = active && mobile;

  useEffect(() => {
    if (typeof matchMedia !== "function") return undefined;
    const mq = matchMedia(MOBILE), on = () => setMobile(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);

  const areaHeight = () => panelRef.current?.parentElement?.clientHeight || window.innerHeight;
  const apply = (px) => panelRef.current?.style.setProperty("--sheet-h", `${Math.round(px)}px`);

  useEffect(() => { if (enabled) setSnap(DEFAULT_SNAP); }, [enabled]);   // 결과 화면에 들어올 때마다 중간 높이
  useEffect(() => {
    const el = panelRef.current;
    if (!enabled) { el?.style.removeProperty("--sheet-h"); return undefined; }
    const fit = () => apply(areaHeight() * SNAPS[snap]);
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [enabled, snap]);   // eslint-disable-line react-hooks/exhaustive-deps

  const goTo = (i) => { setSnap(i); apply(areaHeight() * SNAPS[i]); };
  const toggle = () => goTo(snap === 2 ? 1 : 2);

  const handleProps = {
    role: "button",
    tabIndex: 0,
    "aria-label": snap === 2 ? "목록 줄이기" : "목록 크게 보기",
    onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } },
    onPointerDown: (e) => {
      const el = panelRef.current;
      if (!el) return;
      e.currentTarget.setPointerCapture?.(e.pointerId);
      drag.current = { y: e.clientY, h: el.getBoundingClientRect().height, moved: false, t: performance.now() };
      el.classList.add("dragging");
    },
    onPointerMove: (e) => {
      const d = drag.current;
      if (!d) return;
      const dy = d.y - e.clientY, H = areaHeight();
      if (Math.abs(dy) > 5) d.moved = true;
      apply(Math.min(H * 0.94, Math.max(H * 0.12, d.h + dy)));
    },
    onPointerUp: (e) => {
      const d = drag.current, el = panelRef.current;
      drag.current = null;
      el?.classList.remove("dragging");
      if (!d || !el) return;
      if (!d.moved) { toggle(); return; }
      const H = areaHeight(), h = el.getBoundingClientRect().height;
      const speed = (d.y - e.clientY) / Math.max(1, performance.now() - d.t);   // px/ms, 위로 빠르게 튕기면 한 칸 더
      let i = SNAPS.reduce((best, f, k) => (Math.abs(f * H - h) < Math.abs(SNAPS[best] * H - h) ? k : best), 0);
      if (speed > 0.6) i = Math.min(2, Math.max(i, SNAPS.findIndex((f) => f * H > h)));
      if (speed < -0.6) i = Math.max(0, SNAPS.reduce((best, f, k) => (f * H < h ? k : best), 0));
      goTo(i);
    },
  };
  handleProps.onPointerCancel = handleProps.onPointerUp;

  return { enabled, snap, handleProps };
}
