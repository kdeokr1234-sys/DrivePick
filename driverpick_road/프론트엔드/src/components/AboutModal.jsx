import { useEffect } from "react";
import { LogoMark } from "./Logo";

// 서비스 소개 창
export default function AboutModal({ onClose }) {
  // ESC 키로 닫기
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="서비스 소개" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="modal-close" onClick={onClose} aria-label="닫기">
          ×
        </button>

        <div className="modal-head">
          <LogoMark size={40} />
          <div>
            <h2>DrivePick</h2>
            <p>내 취향에 맞는 드라이브 코스로!</p>
          </div>
        </div>

        <section>
          <h3>어떤 서비스인가요?</h3>
          <p>
            가장 빠른 길만 알려주는 내비게이션과 달리, 녹지·수변·가로수길·볼거리, 정체가 적은 길, 굽은 길처럼
            <b> 드라이브 취향에 맞는 경로</b>를 여러 개 추천하고 지도에서 비교해 고를 수 있게 해줘요.
          </p>
        </section>

        <section>
          <h3>경로는 어떻게 고르나요?</h3>
          <ul>
            <li>서울과 경기 동부(구리·남양주·하남·광주·가평·양평·여주)의 도로 구간마다 녹지, 수변, 곡선, 정체 등 특징 점수(0~1)를 매겨요.</li>
            <li>고른 옵션의 점수가 높은 도로일수록 지나가기 쉽게 비용을 계산해서 경로를 찾아요.</li>
            <li>너무 돌아가지 않도록 가장 짧은 경로의 1.3배까지만 우회해요.</li>
            <li>고른 경로를 학습해서 사용자 취향에 맞는 경로를 먼저 추천해요.</li>
          </ul>
        </section>

        <section>
          <h3>데이터 출처</h3>
          <p>OpenStreetMap, 서울시 공공데이터(교통·신호교차로·가로수 등), 카카오 로컬 API(장소 검색·주유소)</p>
        </section>

        <p className="modal-foot">전기전자심화설계 및 소프트웨어 실습 2조 · 교육용 프로젝트</p>
      </div>
    </div>
  );
}
