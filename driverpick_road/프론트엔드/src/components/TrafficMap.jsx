import { useEffect, useRef, useState } from "react";
import { ROADVIEW_AVAILABLE, loadKakao } from "../api/kakaoRoadview";

// 실시간 교통 보기: 선택한 경로를 카카오 지도 위에 그리고, 카카오 실시간 교통정보 레이어를 겹쳐 보여줌
// - 로드뷰와 같은 카카오 지도 SDK·JavaScript 키(VITE_KAKAO_JS_KEY)를 씀
// - 교통 색은 카카오 기준 (초록 원활 · 노랑 서행 · 빨강 정체)
// - 경로 계산에는 아직 반영하지 않고 "지금 이 길이 막히는지" 보여주기만 함
function timeText(date) {
  return date.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" });
}

export default function TrafficMap({ route }) {
  const box = useRef(null);
  const map = useRef(null); // kakao.maps.Map (한 번만 만듦)
  const line = useRef(null); // 지금 그린 경로 선
  const kakaoRef = useRef(null);
  const [status, setStatus] = useState(ROADVIEW_AVAILABLE ? "loading" : "nokey");
  const [message, setMessage] = useState("");
  const [checkedAt, setCheckedAt] = useState(null);

  useEffect(() => {
    if (!ROADVIEW_AVAILABLE || !route?.coords?.length) return undefined;
    let cancelled = false;
    loadKakao()
      .then((kakao) => {
        if (cancelled) return;
        kakaoRef.current = kakao;
        const path = route.coords.map(([lat, lng]) => new kakao.maps.LatLng(lat, lng));
        if (!map.current) {
          map.current = new kakao.maps.Map(box.current, { center: path[0], level: 7 });
          map.current.addOverlayMapTypeId(kakao.maps.MapTypeId.TRAFFIC);
        }
        line.current?.setMap(null);
        // 교통 색이 보이도록 경로는 조금 투명한 파란 선으로
        line.current = new kakao.maps.Polyline({
          path,
          strokeWeight: 5,
          strokeColor: "#1a73e8",
          strokeOpacity: 0.55,
          strokeStyle: "solid",
        });
        line.current.setMap(map.current);
        const bounds = new kakao.maps.LatLngBounds();
        path.forEach((point) => bounds.extend(point));
        map.current.relayout();
        map.current.setBounds(bounds);
        setCheckedAt(new Date());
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
  }, [route]);

  // 교통 레이어를 다시 받아 최신 상황으로
  function refresh() {
    const kakao = kakaoRef.current;
    if (!kakao || !map.current) return;
    map.current.removeOverlayMapTypeId(kakao.maps.MapTypeId.TRAFFIC);
    map.current.addOverlayMapTypeId(kakao.maps.MapTypeId.TRAFFIC);
    setCheckedAt(new Date());
  }

  return (
    <section className="traffic" aria-label="실시간 교통">
      <div className="traffic-head">
        <b>실시간 교통</b>
        {status === "ready" && checkedAt && (
          <button type="button" className="traffic-refresh" onClick={refresh} title="교통 정보 새로 받기">
            {timeText(checkedAt)} 기준 · 새로고침
          </button>
        )}
      </div>
      <div className="traffic-box">
        <div ref={box} className="traffic-canvas" />
        {status !== "ready" && (
          <div className="roadview-overlay">
            {status === "nokey" && (
              <>
                독립 시연에서는 실시간 교통 연결을 사용하지 않아요.
                <br />
                운영 연결 시 실제 교통정보를 표시합니다.
              </>
            )}
            {status === "loading" && "교통 정보를 불러오는 중…"}
            {status === "error" && message}
          </div>
        )}
      </div>
      <div className="traffic-legend">
        <span>
          <i className="traffic-line" />이 경로
        </span>
        <span>
          <i style={{ background: "#3cb44b" }} />원활
        </span>
        <span>
          <i style={{ background: "#f5a623" }} />서행
        </span>
        <span>
          <i style={{ background: "#e53935" }} />정체
        </span>
      </div>
      <p className="roadview-note">교통정보 © Kakao · 몇 분마다 갱신돼요. 지금은 보여주기만 하고, 경로 계산에는 아직 반영하지 않아요.</p>
    </section>
  );
}
