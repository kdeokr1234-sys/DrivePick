import { useState } from "react";
import { SAMPLE_PLACES } from "../config/driveOptions";
import { searchPlaces, PLACE_PROVIDER, getSearchAreaLabel, isInServiceArea } from "../api/placeApi";

// 출발지/목적지 입력 칸
// - 이름으로 검색하거나, [지도에서 선택]을 누른 뒤 지도를 클릭하거나, 빠른 선택에서 고르기
export default function PlaceField({
  type,
  label,
  place,
  isPicking,
  onChange,
  onPick,
  allowMyLocation = false,
  searchArea = null, // 검색 범위 (없으면 서울)
  areaName = null, // 없으면 지금 검색 범위 이름 (서울 또는 서비스 지역)
  showQuick = true,
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [message, setMessage] = useState("");
  const [locating, setLocating] = useState(false);

  async function handleSearch(e) {
    e.preventDefault(); // 엔터를 눌러도 페이지가 새로고침되지 않게
    if (!query.trim()) return;
    setSearching(true);
    setMessage("");
    setResults([]);
    try {
      const found = await searchPlaces(query, searchArea ?? undefined);
      setResults(found);
      if (found.length === 0) setMessage(`${areaName ?? getSearchAreaLabel()} 안에서 검색 결과가 없어요.`);
    } catch (err) {
      setMessage(err.message || "검색하지 못했어요.");
    } finally {
      setSearching(false);
    }
  }

  function choose(nextPlace) {
    onChange({ name: nextPlace.name, position: nextPlace.position });
    setResults([]);
    setMessage("");
    setQuery("");
  }

  // 브라우저 위치 기능으로 현재 위치 가져오기 (처음 한 번 허용 여부를 물어봐요)
  function useMyLocation() {
    if (!navigator.geolocation) {
      setMessage("이 브라우저는 위치 기능을 지원하지 않아요.");
      return;
    }
    setLocating(true);
    setMessage("");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        const position = [pos.coords.latitude, pos.coords.longitude];
        choose({ name: "내 위치", position });
        if (!isInServiceArea(position)) {
          setMessage(`현재 위치가 ${getSearchAreaLabel()} 밖이에요. 경로는 이 지역 안에서만 찾을 수 있어요.`);
        }
      },
      (err) => {
        setLocating(false);
        setMessage(
          err.code === 1
            ? "위치 권한이 거부됐어요. 주소창 왼쪽 아이콘에서 위치를 허용해 주세요."
            : "현재 위치를 가져오지 못했어요. 잠시 뒤 다시 시도해 주세요."
        );
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
    );
  }

  return (
    <div className={`place-field place-field-${type}`}>
      <div className="place-field-head">
        <span className={`dot dot-${type}`} />
        <span className="place-field-label">{label}</span>
      </div>

      {/* 지금 정해진 장소 */}
      <div className={`place-current ${place ? "" : "empty"}`}>{place ? place.name : "아직 정하지 않았어요"}</div>

      <form className="place-field-row" onSubmit={handleSearch}>
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="장소 이름 검색 (예: 강남역)"
        />
        <button type="submit" className="search-small" disabled={searching}>
          {searching ? "…" : "검색"}
        </button>
      </form>

      {results.length > 0 && (
        <ul className="place-results">
          {results.map((result) => (
            <li key={result.id} onClick={() => choose(result)}>
              <div className="place-result-name">{result.name}</div>
              <div className="place-result-address">{result.address}</div>
            </li>
          ))}
          <li className="place-results-source">검색: {PLACE_PROVIDER}</li>
        </ul>
      )}
      {message && <div className="place-message">{message}</div>}

      <div className="place-tools">
        <button
          type="button"
          className={`pick-button ${isPicking ? "active" : ""}`}
          onClick={onPick}
        >
          {isPicking ? "지도를 클릭하세요" : "지도에서 선택"}
        </button>
        {allowMyLocation && (
          <button type="button" className="pick-button" onClick={useMyLocation} disabled={locating}>
            {locating ? "찾는 중…" : "내 위치"}
          </button>
        )}
      </div>

      {showQuick && (
      <div className="place-quick">
        <span className="place-quick-label">빠른 선택</span>
        {SAMPLE_PLACES.slice(0, 3).map((sample) => (
          <button key={sample.id} type="button" className="quick-chip" onClick={() => choose(sample)}>
            {sample.name}
          </button>
        ))}
      </div>
      )}
    </div>
  );
}
