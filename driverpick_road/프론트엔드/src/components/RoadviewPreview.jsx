import { useEffect, useRef, useState } from "react";
import { ROADVIEW_AVAILABLE, loadKakao, nearestPano } from "../api/kakaoRoadview";

// 풍경 미리보기: 선택한 경로의 지점 몇 곳을 카카오 로드뷰로 보여줌
// viewpoints: utils/viewpoints.js의 pickViewpoints 결과, active: 보고 있는 지점 번호
export default function RoadviewPreview({ viewpoints, active, onActive }) {
  const box = useRef(null);
  const view = useRef(null); // kakao.maps.Roadview (한 번만 만듦)
  const heading = useRef(null); // 지금 지점의 진행 방향 → 로드뷰가 길 앞쪽을 보게
  const [status, setStatus] = useState(ROADVIEW_AVAILABLE ? "loading" : "nokey");
  const [message, setMessage] = useState("");
  const point = viewpoints[active];

  useEffect(() => {
    if (!ROADVIEW_AVAILABLE || !point) return undefined;
    let cancelled = false;
    setStatus("loading");
    loadKakao()
      .then(async (kakao) => {
        // 도로 위 촬영 지점을 가까운 곳부터 찾음 (고속도로·터널·산길은 없을 수 있음)
        let pano = await nearestPano(kakao, point.position, 60);
        if (!pano) pano = await nearestPano(kakao, point.position, 200);
        if (cancelled) return;
        if (!pano) {
          setStatus("none");
          return;
        }
        heading.current = point.heading;
        if (!view.current) {
          view.current = new kakao.maps.Roadview(box.current);
          const look = () => {
            if (heading.current != null) view.current.setViewpoint({ pan: heading.current, tilt: 0, zoom: 0 });
          };
          kakao.maps.event.addListener(view.current, "init", look);
          kakao.maps.event.addListener(view.current, "panoid_changed", look);
        }
        view.current.setPanoId(pano, new kakao.maps.LatLng(point.position[0], point.position[1]));
        setStatus("ready");
      })
      .catch((error) => {
        if (cancelled) return;
        setStatus("error");
        setMessage(error.message);
      });
    return () => {
      cancelled = true;
    };
  }, [point]);

  if (viewpoints.length === 0) {
    return <p className="roadview-empty">경로가 짧아서 미리볼 지점이 없어요.</p>;
  }
  const fromServer = viewpoints[0]?.source === "server";

  return (
    <section className="roadview" aria-label="풍경 미리보기">
      <div className="roadview-head">
        <b>풍경 미리보기</b>
        <span>{fromServer ? "취향 점수가 높은 구간" : "경로를 고르게 나눈 지점"}</span>
      </div>
      <div className="roadview-chips">
        {viewpoints.map((vp, i) => (
          <button
            key={vp.id}
            type="button"
            className={`roadview-chip ${i === active ? "on" : ""}`}
            onClick={() => onActive(i)}
            aria-pressed={i === active}
          >
            <span className="roadview-num">{i + 1}</span>
            {vp.label}
          </button>
        ))}
      </div>
      <div className="roadview-box">
        <div ref={box} className="roadview-canvas" />
        {status !== "ready" && (
          <div className="roadview-overlay">
            {status === "nokey" && (
              <>
                독립 시연에서는 실제 로드뷰 연결을 사용하지 않아요.
                <br />
                지도 위 대표 위치와 카드를 확인할 수 있어요.
              </>
            )}
            {status === "loading" && "로드뷰를 불러오는 중…"}
            {status === "none" && "이 지점 근처에는 로드뷰가 없어요. 다른 번호를 눌러 보세요."}
            {status === "error" && message}
          </div>
        )}
      </div>
      <p className="roadview-note">로드뷰 © Kakao · 촬영 시기에 따라 지금 모습과 다를 수 있어요.</p>
    </section>
  );
}
