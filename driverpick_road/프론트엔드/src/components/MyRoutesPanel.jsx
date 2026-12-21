import { useState } from "react";
import { findPreference, normalizeOptions } from "../config/driveOptions";

// 검색 조건을 짧은 글로: "수변길 · 숲길"
function optionText(item) {
  if (item.mode === "loop") return `${item.durationMin ?? ""}분 한 바퀴`;
  const { prefs } = normalizeOptions(item.options ?? {}); // 예전 형식(shape·scenery)도 취향 이름으로
  const parts = prefs.map((id) => findPreference(id).label);
  return parts.length > 0 ? parts.join(" · ") : "기본";
}

// 서버 시각(UTC, "YYYY-MM-DD HH:MM:SS") → "방금 전", "5분 전", "3시간 전", "12월 3일"
function timeAgo(utcText) {
  const time = new Date(`${utcText.replace(" ", "T")}Z`);
  if (Number.isNaN(time.getTime())) return "";
  const minutes = Math.floor((Date.now() - time.getTime()) / 60000);
  if (minutes < 1) return "방금 전";
  if (minutes < 60) return `${minutes}분 전`;
  if (minutes < 60 * 24) return `${Math.floor(minutes / 60)}시간 전`;
  return `${time.getMonth() + 1}월 ${time.getDate()}일`;
}

const NAME_MAX = 30;

// 내 경로 한 줄: 누르면 지도에서 보기, [이름 바꾸기]로 내가 부를 이름 정하기
function MyRouteItem({ route, onOpen, onUnsave, onRename }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);

  function startEdit() {
    setDraft(route.customName ?? route.name);
    setEditing(true);
  }

  async function save(name) {
    setBusy(true);
    const ok = await onRename(route, name);
    setBusy(false);
    if (ok) setEditing(false);
  }

  if (editing) {
    return (
      <li className="my-route editing">
        <form
          className="my-route-rename"
          onSubmit={(e) => {
            e.preventDefault();
            save(draft);
          }}
        >
          <label className="my-route-rename-label" htmlFor={`rename-${route.routeId}`}>
            경로 이름 <span>{draft.trim().length}/{NAME_MAX}</span>
          </label>
          <input
            id={`rename-${route.routeId}`}
            type="text"
            value={draft}
            maxLength={NAME_MAX}
            placeholder={route.defaultName ?? route.name}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => e.key === "Escape" && setEditing(false)}
            autoFocus
            disabled={busy}
          />
          <div className="my-route-rename-actions">
            <button type="submit" className="primary" disabled={busy}>
              {busy ? "저장 중…" : "저장"}
            </button>
            <button type="button" onClick={() => setEditing(false)} disabled={busy}>
              취소
            </button>
            {route.customName && (
              <button type="button" className="plain" onClick={() => save("")} disabled={busy}>
                원래 이름({route.defaultName})으로
              </button>
            )}
          </div>
        </form>
      </li>
    );
  }

  return (
    <li className="my-route">
      <button type="button" className="my-route-main" onClick={() => onOpen(route)}>
        <span className="my-route-name">{route.name}</span>
        {route.customName && route.defaultName && (
          <span className="my-route-default">
            {route.defaultName}
            {route.localName && " · 이 브라우저에만 저장된 이름"}
          </span>
        )}
        <span className="my-route-places">
          {route.startName} → {route.endName ?? route.startName}
        </span>
        <span className="my-route-stats">
          {route.durationMin != null && `${Math.round(route.durationMin)}분 · `}
          {route.distanceKm}km
          {route.stars != null && <span className="my-route-stars"> · {"★".repeat(route.stars)}</span>}
        </span>
        {route.memo && <span className="my-route-memo">{route.memo}</span>}
      </button>
      <div className="my-route-side">
        <button type="button" className="my-route-rename-button" onClick={startEdit} title="내가 부를 이름 정하기">
          이름 바꾸기
        </button>
        {route.saved && (
          <button type="button" className="my-route-remove" onClick={() => onUnsave(route)} title="저장 취소">
            저장 취소
          </button>
        )}
      </div>
    </li>
  );
}

// 내 경로: [저장·별점] 탭과 [최근 검색] 탭
export default function MyRoutesPanel({
  tab,
  onTab,
  onBack,
  // 저장·별점
  routes,
  loading,
  error,
  onOpen,
  onUnsave,
  onRename, // (route, name) → 성공하면 true
  onRetry,
  // 최근 검색
  history,
  historyLoading,
  historyError,
  onOpenHistory,
  onDeleteHistory,
  onClearHistory,
  onRetryHistory,
}) {
  const [confirmClear, setConfirmClear] = useState(false);

  return (
    <div className="my-routes">
      <button type="button" className="back-to-results" onClick={onBack}>
        ← 돌아가기
      </button>
      <h3 className="settings-title">내 경로</h3>

      <div className="login-tabs my-tabs">
        <button type="button" className={tab === "saved" ? "on" : ""} onClick={() => onTab("saved")}>
          저장·별점
        </button>
        <button type="button" className={tab === "history" ? "on" : ""} onClick={() => onTab("history")}>
          최근 검색
        </button>
      </div>

      {tab === "saved" ? (
        <>
          <p className="settings-desc">저장했거나 별점을 준 경로예요. 누르면 지도에서 다시 볼 수 있고, [이름 바꾸기]로 내가 부를 이름을 정할 수 있어요.</p>
          {loading && <p className="skeleton-text">불러오는 중…</p>}
          {error && (
            <div className="message error error-retry">
              <span>{error}</span>
              <button type="button" onClick={onRetry}>
                다시 시도
              </button>
            </div>
          )}
          {!loading && !error && routes.length === 0 && (
            <div className="my-routes-empty">
              아직 저장한 경로가 없어요.
              <br />
              경로를 검색한 뒤 별점을 주거나 "내 경로에 저장"을 눌러 보세요.
            </div>
          )}
          <ul className="my-routes-list">
            {routes.map((route) => (
              <MyRouteItem key={route.routeId} route={route} onOpen={onOpen} onUnsave={onUnsave} onRename={onRename} />
            ))}
          </ul>
        </>
      ) : (
        <>
          <div className="history-head">
            <p className="settings-desc">로그인한 상태에서 검색한 기록이에요. 누르면 그때 결과를 다시 보여줘요.</p>
            {history.length > 0 &&
              (confirmClear ? (
                <span className="history-confirm">
                  <button
                    type="button"
                    className="history-clear danger"
                    onClick={() => {
                      setConfirmClear(false);
                      onClearHistory();
                    }}
                  >
                    전부 지우기
                  </button>
                  <button type="button" className="history-clear" onClick={() => setConfirmClear(false)}>
                    취소
                  </button>
                </span>
              ) : (
                <button type="button" className="history-clear" onClick={() => setConfirmClear(true)}>
                  전체 삭제
                </button>
              ))}
          </div>
          {historyLoading && <p className="skeleton-text">불러오는 중…</p>}
          {historyError && (
            <div className="message error error-retry">
              <span>{historyError}</span>
              <button type="button" onClick={onRetryHistory}>
                다시 시도
              </button>
            </div>
          )}
          {!historyLoading && !historyError && history.length === 0 && (
            <div className="my-routes-empty">
              최근 검색 기록이 없어요.
              <br />
              로그인한 상태에서 경로를 검색하면 여기에 쌓여요.
            </div>
          )}
          <ul className="my-routes-list">
            {history.map((item) => (
              <li key={item.requestId} className="my-route">
                <button type="button" className="my-route-main" onClick={() => onOpenHistory(item)}>
                  <span className="my-route-name">
                    {item.startName} → {item.endName ?? item.startName}
                  </span>
                  <span className="my-route-stats">
                    {optionText(item)} · 경로 {item.routeCount}개
                  </span>
                  <span className="my-route-memo">{timeAgo(item.searchedAt)}</span>
                </button>
                <button
                  type="button"
                  className="my-route-remove"
                  onClick={() => onDeleteHistory(item)}
                  aria-label={`${item.startName} 검색 기록 삭제`}
                >
                  삭제
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
