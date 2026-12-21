import { useState } from "react";
import PlaceField from "./PlaceField";
import PrefGrid from "./PrefGrid";
import {
  AUTO_WAYPOINT,
  DURATION_CHOICES,
  DURATION_RANGE,
  LOOP_FLAGS,
  LOOP_PLACES,
  MAX_PREFS,
  findPreference,
  formatMinutes,
  isInArea,
} from "../config/driveOptions";

// 한 바퀴 돌기 4단계 (용진님 시안)
// 01 출발지와 시간 → 02 어디를 둘러볼까요? → 03 어떤 길이 좋아요? → 04 추천 코스(결과 화면)
const STEPS = [
  { id: 1, title: "출발지·시간" },
  { id: 2, title: "경유지" },
  { id: 3, title: "길 취향" },
];

// 경유지 카드 그림 (라이브러리 없이 SVG)
function PlaceIcon({ kind }) {
  const common = { viewBox: "0 0 24 24", width: 22, height: 22, fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round" };
  if (kind === "auto")
    return (
      <svg {...common}>
        <circle cx="12" cy="12" r="9" />
        <path d="M15.5 8.5l-2 5-5 2 2-5z" />
      </svg>
    );
  if (kind === "city")
    return (
      <svg {...common}>
        <path d="M3 21h18M5 21V9l5-3v15M10 21V4l6 3v14M16 21v-9l3 1.5V21" />
      </svg>
    );
  if (kind === "mountain")
    return (
      <svg {...common}>
        <path d="M2 20l7-12 4 6 3-4 6 10z" />
        <path d="M7.5 11l1.5 1.5L10.5 11" />
      </svg>
    );
  if (kind === "river")
    return (
      <svg {...common}>
        <path d="M2 9c2.5-2 4.5-2 7 0s4.5 2 7 0 4.5-2 6 0M2 15c2.5-2 4.5-2 7 0s4.5 2 7 0 4.5-2 6 0" />
      </svg>
    );
  return (
    <svg {...common}>
      <path d="M2 19c4-6 8-6 10-3s6 3 10-2" />
      <path d="M17 13V8M14.5 10.5L17 8l2.5 2.5" />
    </svg>
  );
}

function StepHeader({ step, onStep, maxStep }) {
  return (
    <ol className="wizard-steps">
      {STEPS.map((item) => (
        <li key={item.id}>
          <button
            type="button"
            className={`wizard-step ${item.id === step ? "on" : ""} ${item.id < step ? "done" : ""}`}
            onClick={() => onStep(item.id)}
            disabled={item.id > maxStep}
          >
            <span className="wizard-step-num">{String(item.id).padStart(2, "0")}</span>
            <span className="wizard-step-title">{item.title}</span>
          </button>
        </li>
      ))}
    </ol>
  );
}

export default function LoopWizard({
  step,
  onStep,
  start,
  onStartChange,
  pickTarget,
  onPickTarget,
  durationMin,
  onDuration,
  waypoint,
  onWaypoint,
  loopOptions,
  onLoopOptions,
  serverLoop, // 서버가 4단계를 계산하면 { prefs, options, coverage }, 아니면 null
  durationChoices = null, // 서버가 정한 시간만 받으면 [30, 60, 90, 120] → 슬라이더 대신 버튼만
  backend, // 서버를 쓰는 배포인지 (아니면 전부 예시)
  loading,
  error,
  onSearch,
}) {
  const [showCustom, setShowCustom] = useState(Boolean(waypoint?.custom));
  const coverage = serverLoop?.coverage ?? null;
  const wizardMock = backend && !serverLoop; // 서버가 경유지·취향을 아직 못 함 → 고르면 예시
  const realPrefs = backend ? serverLoop?.prefs ?? [] : null;
  const flagSupported = (id) => !serverLoop || (serverLoop.options ?? []).includes(id);
  const prefs = loopOptions.prefs ?? [];

  function pickPlace(place) {
    setShowCustom(false);
    onWaypoint(place.kind === "auto" ? null : { name: place.name, position: place.position });
  }

  const summary = [
    start ? `${start.name} 출발` : "출발지 미정",
    formatMinutes(durationMin),
    waypoint ? `${waypoint.name} 경유` : "경유지 알아서",
    ...prefs.map((id) => findPreference(id)?.label),
  ].filter(Boolean);

  return (
    <div className="loop-wizard">
      <StepHeader step={step} onStep={onStep} maxStep={start ? 3 : 1} />

      {step === 1 && (
        <section className="settings-section">
          <h3 className="settings-title">
            <span className="wizard-num">01</span> 출발지와 시간
          </h3>
          <div className="place-box">
            <PlaceField
              type="start"
              label="출발지 (도착지와 같음)"
              place={start}
              isPicking={pickTarget === "start"}
              onChange={onStartChange}
              onPick={() => onPickTarget(pickTarget === "start" ? null : "start")}
              allowMyLocation
            />
          </div>

          <div className="duration-box">
            <div className="duration-head">
              <span>왕복 시간</span>
              <b>{formatMinutes(durationMin)}</b>
            </div>
            {!durationChoices && (
              <>
                <input
                  className="duration-slider"
                  type="range"
                  min={DURATION_RANGE.min}
                  max={DURATION_RANGE.max}
                  step={DURATION_RANGE.step}
                  value={durationMin}
                  onChange={(e) => onDuration(Number(e.target.value))}
                  aria-label="왕복 시간"
                />
                <div className="duration-ends">
                  <span>{formatMinutes(DURATION_RANGE.min)}</span>
                  <span>{formatMinutes(DURATION_RANGE.max)}</span>
                </div>
              </>
            )}
            {durationChoices && <p className="duration-note">지금 서버는 이 시간들 중에서 골라요.</p>}
            <div className="duration-grid">
              {(durationChoices ?? DURATION_CHOICES).map((minutes) => (
                <button
                  key={minutes}
                  type="button"
                  className={`chip duration-chip ${durationMin === minutes ? "on" : ""}`}
                  onClick={() => onDuration(minutes)}
                  aria-pressed={durationMin === minutes}
                >
                  {minutes % 60 === 0 ? formatMinutes(minutes) : `${minutes}분`}
                </button>
              ))}
            </div>
          </div>
        </section>
      )}

      {step === 2 && (
        <section className="settings-section">
          <h3 className="settings-title">
            <span className="wizard-num">02</span> 어디를 둘러볼까요?
          </h3>
          <p className="settings-desc">고른 곳에 들렀다가 출발지로 돌아와요. 알아서 추천은 고른 취향에 맞는 방향을 찾아요.</p>
          <div className="waypoint-grid">
            {[AUTO_WAYPOINT, ...LOOP_PLACES].map((place) => {
              const inArea = place.kind === "auto" || isInArea(place.position, coverage);
              const on = place.kind === "auto" ? !waypoint : !showCustom && waypoint?.name === place.name;
              return (
                <button
                  key={place.id}
                  type="button"
                  className={`waypoint-card kind-${place.kind} ${on ? "on" : ""}`}
                  onClick={() => pickPlace(place)}
                  disabled={!inArea}
                  aria-pressed={on}
                  title={inArea ? place.hint : "서버 도로 데이터 범위 밖이에요"}
                >
                  <span className="waypoint-icon">
                    <PlaceIcon kind={place.kind} />
                  </span>
                  <span className="waypoint-text">
                    <span className="waypoint-name">
                      {on && <span className="chip-check">✓</span>}
                      {place.name}
                    </span>
                    <span className="waypoint-hint">
                      {!inArea ? "데이터 준비 중" : wizardMock && place.kind !== "auto" ? "예시 코스" : place.hint}
                    </span>
                  </span>
                </button>
              );
            })}
          </div>

          <button
            type="button"
            className={`waypoint-custom-toggle ${showCustom ? "on" : ""}`}
            onClick={() => setShowCustom(!showCustom)}
          >
            {showCustom ? "직접 선택 닫기 ▴" : "직접 선택하기 (검색·지도) ▾"}
          </button>
          {showCustom && (
            <div className="place-box">
              <PlaceField
                type="waypoint"
                label="경유지"
                place={waypoint?.custom ? waypoint : null}
                isPicking={pickTarget === "waypoint"}
                onChange={(place) => onWaypoint({ ...place, custom: true })}
                onPick={() => onPickTarget(pickTarget === "waypoint" ? null : "waypoint")}
                searchArea={coverage}
                areaName={coverage ? "도로 데이터 범위" : "서울"}
                showQuick={false}
              />
            </div>
          )}
        </section>
      )}

      {step === 3 && (
        <section className="settings-section">
          <h3 className="settings-title">
            <span className="wizard-num">03</span> 어떤 길이 좋아요?
          </h3>
          <p className="settings-desc">최대 {MAX_PREFS}개 · 고르지 않으면 빠르고 편한 길로 돌아요.</p>
          <PrefGrid picked={prefs} realPrefs={realPrefs} onChange={(next) => onLoopOptions({ ...loopOptions, prefs: next })} />

          <div className="loop-flags">
            {LOOP_FLAGS.map((flag) => {
              const supported = flagSupported(flag.id);
              return (
                <label key={flag.id} className={`loop-flag ${supported ? "" : "off"}`} title={supported ? flag.hint : "서버가 아직 지원하지 않아요"}>
                  <input
                    type="checkbox"
                    checked={supported && Boolean(loopOptions[flag.id])}
                    disabled={!supported}
                    onChange={(e) => onLoopOptions({ ...loopOptions, [flag.id]: e.target.checked })}
                  />
                  <span className="loop-flag-text">
                    <b>{flag.label}</b>
                    <span>{supported ? flag.hint : "준비 중"}</span>
                  </span>
                </label>
              );
            })}
          </div>

          <div className="loop-summary">
            {summary.map((text) => (
              <span key={text} className="condition-chip">
                {text}
              </span>
            ))}
          </div>
        </section>
      )}

      <div className="settings-actions">
        {error && (
          <div className="message error error-retry">
            <span>{error}</span>
            {error.startsWith("경로를 불러오지") && step === 3 && (
              <button type="button" onClick={onSearch} disabled={loading}>
                다시 시도
              </button>
            )}
          </div>
        )}
        <div className="wizard-actions">
          {step > 1 && (
            <button type="button" className="wizard-back" onClick={() => onStep(step - 1)}>
              이전
            </button>
          )}
          {step < 3 ? (
            <button type="button" className="search-button" onClick={() => onStep(step + 1)} disabled={!start}>
              다음
            </button>
          ) : (
            <button type="button" className="search-button" onClick={onSearch} disabled={loading}>
              {loading ? "찾는 중…" : "코스 추천받기"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
