import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import MapView, { LEG_COLORS } from "./components/MapView";
import ResultsPanel from "./components/ResultsPanel";
import { ModeChooser, ModeTabs } from "./components/ModeSelector";
import PlaceField from "./components/PlaceField";
import OptionSelector from "./components/OptionSelector";
import LoopWizard from "./components/LoopWizard";
import Logo from "./components/Logo";
import UiIcon from "./components/UiIcon";
import { useBottomSheet } from "./utils/useBottomSheet";
import Toast from "./components/Toast";
import AboutModal from "./components/AboutModal";
import LoginModal from "./components/LoginModal";
import MyRoutesPanel from "./components/MyRoutesPanel";
import { applyLocalNames, writeLocalName } from "./utils/localRouteNames";
import { pickViewpoints } from "./utils/viewpoints";
import { buildShareUrl, clearShareUrl, copyText, readShareCode, readShareUrl, shareCodeUrl } from "./utils/shareLink";
import { AUTH_EXPIRED_EVENT, clearSession, getSession, setSession } from "./api/http";
import {
  clearHistory,
  createShare,
  deleteHistory,
  fetchHistory,
  fetchMyRoutes,
  openHistory,
  openShare,
  rateRoute,
  renameRoute,
  saveRoute,
  unsaveRoute,
} from "./api/userApi";
import { DEFAULT_LOOP_OPTIONS, DEFAULT_OPTIONS, DEFAULT_DURATION, findPlace, normalizeOptions } from "./config/driveOptions";
import {
  buildRouteRequest,
  fetchRoutes,
  getServerInfo,
  loadServerPrefs,
  subscribeServerInfo,
  normalizeResponse,
  saveRouteChoice,
  USE_BACKEND,
} from "./api/routeApi";
import { findGasStationsAlongRoute, GAS_SEARCH_AVAILABLE } from "./api/gasStationApi";
import "./App.css";
import "./preview.css";
import "./polished.css";
import { findRoutePlaces } from "./preview-data";

// 기본·숲길(녹지) 선호 비교에 쓰는 옵션 (백엔드 개인화 추천)
const PREFERENCE_OPTIONS = { ...normalizeOptions({ prefs: ["forest"] }), compare: true }; // 기본·숲길(녹지) 선호 비교

export default function App() {
  // 입력 상태
  const [mode, setMode] = useState(null); // null(처음 화면) | "destination" | "loop"
  const [view, setView] = useState("settings"); // 왼쪽 패널: "settings"(조건 설정) | "results"(검색 결과) | "my"(내 경로)
  const [start, setStart] = useState(null);
  const [end, setEnd] = useState(null);
  const [pickTarget, setPickTarget] = useState(null); // 지도 클릭으로 정할 칸: "start" | "end" | null
  const [options, setOptions] = useState(DEFAULT_OPTIONS);
  const [durationMin, setDurationMin] = useState(DEFAULT_DURATION);
  // 한 바퀴 돌기 4단계: 지금 단계(1~3, 4단계는 결과 화면), 경유지(null = 알아서 추천), 길 취향·옵션
  const [loopStep, setLoopStep] = useState(1);
  const [waypoint, setWaypoint] = useState(null);
  const [loopOptions, setLoopOptions] = useState(DEFAULT_LOOP_OPTIONS);

  // 결과 상태
  const [routes, setRoutes] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [hoveredId, setHoveredId] = useState(null); // 카드에 마우스를 올린 경로 (지도 미리 보기)
  const [notices, setNotices] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  // 개인화 추천 상태 (백엔드가 기본·녹지 비교를 보내줄 때만 사용)
  const [comparison, setComparison] = useState(null); // { id, routeIds }
  const [recommendedId, setRecommendedId] = useState(null);
  const [personalized, setPersonalized] = useState(false); // 덕렬님 RF가 예상 별점으로 추천했는지
  const [savedId, setSavedId] = useState(null);
  const [saving, setSaving] = useState(false);
  const resultVersion = useRef(0); // 검색 도중 입력이 바뀌면 늦게 온 응답을 버리기 위한 번호
  const preferencePanel = useRef(null);
  const panelRef = useRef(null);

  // 화면 알림과 서비스 소개 창
  const [toast, setToast] = useState(null); // { id, text }
  const [showAbout, setShowAbout] = useState(false);
  const showToast = useCallback((text) => setToast({ id: Date.now(), text }), []);
  const hideToast = useCallback(() => setToast(null), []);

  // 로그인 상태 (서버에 연결했을 때만 씀)
  const [user, setUser] = useState(() => getSession()?.user ?? null);
  // 서버 지원 목록은 조회에 성공한 뒤 확정. 재시도 결과도 구독해 화면을 갱신.
  const [serverInfo, setServerInfo] = useState(getServerInfo);
  const realPrefs = serverInfo.prefs;
  const serverLoop = serverInfo.loop;
  useEffect(() => {
    const unsubscribe = subscribeServerInfo(setServerInfo);
    setServerInfo(getServerInfo());
    loadServerPrefs().catch(() => {}); // 오류는 serverInfo로 표시
    return unsubscribe;
  }, []);
  useEffect(() => {
    const choices = serverInfo.durations;
    if (choices) {
      setDurationMin((current) =>
        choices.includes(current)
          ? current
          : choices.reduce((best, d) => (Math.abs(d - current) < Math.abs(best - current) ? d : best))
      );
    }
  }, [serverInfo.durations]);
  const [loginPrompt, setLoginPrompt] = useState(null); // 로그인 창: null(닫힘) | { reason }
  const [myStars, setMyStars] = useState({}); // routeId → 내가 준 별점
  const [mySaved, setMySaved] = useState({}); // routeId → 저장했는지
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const [myRoutes, setMyRoutes] = useState([]);
  const [myLoading, setMyLoading] = useState(false);
  const [myError, setMyError] = useState("");
  const viewBeforeMy = useRef("settings");
  const [myTab, setMyTab] = useState("saved"); // 내 경로 탭: "saved"(저장·별점) | "history"(최근 검색)
  const [history, setHistory] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");

  // 서버가 "로그인 만료"라고 하면 로그아웃 상태로
  useEffect(() => {
    const onExpired = () => {
      setUser(null);
      setMyStars({});
      setMySaved({});
      showToast("로그인이 만료됐어요. 다시 로그인해 주세요.");
    };
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, [showToast]);

  // 내 경로 목록을 불러와서 별점·저장 표시에도 씀
  const loadMyRoutes = useCallback(async () => {
    if (!USE_BACKEND) return;
    setMyLoading(true);
    setMyError("");
    try {
      const result = await fetchMyRoutes();
      setMyRoutes(applyLocalNames(getSession()?.user, result.routes)); // 브라우저에 저장한 이름 반영
      setMyStars(Object.fromEntries(result.routes.filter((r) => r.stars != null).map((r) => [r.routeId, r.stars])));
      setMySaved(Object.fromEntries(result.routes.filter((r) => r.saved).map((r) => [r.routeId, true])));
    } catch (err) {
      setMyError(`내 경로를 불러오지 못했어요. ${err.message}`);
    } finally {
      setMyLoading(false);
    }
  }, []);

  // 새로고침해도 로그인이 남아 있으면 내 별점·저장 정보를 다시 받아 둠
  useEffect(() => {
    if (USE_BACKEND && getSession()) loadMyRoutes();
  }, [loadMyRoutes]);

  function openLogin(reason) {
    if (!USE_BACKEND) {
      setUser({id:"preview-user",nickname:"시연"});
      showToast("시연 계정으로 로그인했어요. 실제 계정은 사용하지 않아요.");
      return;
    }
    setLoginPrompt({ reason });
  }

  function handleLoggedIn({ token, user: nextUser }) {
    setSession({ token, user: nextUser });
    setUser(nextUser);
    setLoginPrompt(null);
    showToast(`${nextUser.nickname}님, 반가워요!`);
    loadMyRoutes();
  }

  function logout() {
    clearSession();
    setUser(null);
    setMyStars({});
    setMySaved({});
    setMyRoutes([]);
    setHistory([]);
    if (view === "my") setView(viewBeforeMy.current);
    showToast("로그아웃했어요.");
  }

  // 최근 검색 기록 불러오기
  const loadHistory = useCallback(async () => {
    if (!USE_BACKEND) return;
    setHistoryLoading(true);
    setHistoryError("");
    try {
      const result = await fetchHistory();
      setHistory(result.history);
    } catch (err) {
      setHistoryError(`최근 검색을 불러오지 못했어요. ${err.message}`);
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  // 최근 검색 하나를 다시 열기 (그때 결과를 그대로 보여줌, 다시 계산하지 않음)
  async function handleOpenHistory(item) {
    try {
      const saved = await openHistory(item.requestId);
      showStoredRoutes({ ...saved.request, routes: saved.routes, selectedKey: saved.selectedRouteId });
    } catch (err) {
      showToast(`검색 기록을 열지 못했어요. ${err.message}`);
    }
  }

  async function handleDeleteHistory(item) {
    try {
      await deleteHistory(item.requestId);
      setHistory((items) => items.filter((h) => h.requestId !== item.requestId));
      showToast("검색 기록을 지웠어요.");
    } catch (err) {
      showToast(`검색 기록을 지우지 못했어요. ${err.message}`);
    }
  }

  async function handleClearHistory() {
    try {
      await clearHistory();
      setHistory([]);
      showToast("최근 검색 기록을 모두 지웠어요.");
    } catch (err) {
      showToast(`검색 기록을 지우지 못했어요. ${err.message}`);
    }
  }

  function openMyRoutes() {
    if (!user) {
      openLogin("내 경로를 보려면 로그인해 주세요.");
      return;
    }
    if (view !== "my") viewBeforeMy.current = view;
    setPickTarget(null);
    setView("my");
    loadMyRoutes();
    loadHistory();
  }

  // 선택한 경로에 별점 주기
  async function handleRate(route, stars) {
    if (!user) {
      openLogin("별점을 주려면 로그인해 주세요.");
      return;
    }
    if (!USE_BACKEND) {
      setMyStars(prev=>({...prev,[route.routeId]:stars}));
      setMyRoutes(prev=>{const current=prev.find(r=>r.routeId===route.routeId);const item={...route,...current,stars,mode,startName:start?.name,endName:end?.name};return [...prev.filter(r=>r.routeId!==route.routeId),item];});
      showToast("시연 별점을 기록했어요.");
      return;
    }
    setFeedbackBusy(true);
    try {
      await rateRoute(route.routeId, stars);
      setMyStars((prev) => ({ ...prev, [route.routeId]: stars }));
      showToast(`별점 ${stars}점을 저장했어요.`);
    } catch (err) {
      showToast(`별점을 저장하지 못했어요. ${err.message}`);
    } finally {
      setFeedbackBusy(false);
    }
  }

  // 내 경로에 저장 / 저장 취소
  async function handleToggleSave(route) {
    if (!user) {
      openLogin("경로를 저장하려면 로그인해 주세요.");
      return;
    }
    const saved = Boolean(mySaved[route.routeId]);
    if (!USE_BACKEND) {
      setMySaved(prev=>({...prev,[route.routeId]:!saved}));
      setMyRoutes(prev=>{
        const prior=prev.find(r=>r.routeId===route.routeId);
        return [...prev.filter(r=>r.routeId!==route.routeId),{...route,...prior,saved:!saved,mode,startName:start?.name,endName:end?.name}].filter(r=>r.saved||r.stars);
      });
      showToast(saved?"시연 저장을 취소했어요.":"시연 내 경로에 저장했어요.");
      return;
    }
    setFeedbackBusy(true);
    try {
      if (saved) await unsaveRoute(route.routeId);
      else await saveRoute(route.routeId);
      setMySaved((prev) => ({ ...prev, [route.routeId]: !saved }));
      showToast(saved ? "저장을 취소했어요." : "내 경로에 저장했어요. 내 경로에서 이름을 바꿀 수 있어요.");
    } catch (err) {
      showToast(`저장하지 못했어요. ${err.message}`);
    } finally {
      setFeedbackBusy(false);
    }
  }

  async function handleUnsaveFromList(route) {
    if (!USE_BACKEND) {
      setMySaved(prev=>({...prev,[route.routeId]:false}));
      setMyRoutes(prev=>prev.map(r=>r.routeId===route.routeId?{...r,saved:false}:r).filter(r=>r.saved||r.stars));
      return;
    }
    try {
      await unsaveRoute(route.routeId);
      setMySaved((prev) => ({ ...prev, [route.routeId]: false }));
      showToast("저장을 취소했어요.");
      loadMyRoutes();
    } catch (err) {
      showToast(`저장을 취소하지 못했어요. ${err.message}`);
    }
  }

  // 내 경로 이름 바꾸기 (빈 이름이면 원래 이름으로). 지금 지도에 있는 같은 경로 이름도 바꿈
  async function handleRenameRoute(route, name) {
    if (!USE_BACKEND) {
      const defaultName=route.defaultName??route.name;
      const patch={name:name.trim()||defaultName,customName:name.trim()||null,defaultName};
      setMyRoutes(prev=>prev.map(r=>r.routeId===route.routeId?{...r,...patch}:r));
      setRoutes(prev=>prev.map(r=>r.routeId===route.routeId?{...r,name:patch.name}:r));
      return true;
    }
    try {
      const result = await renameRoute(route.routeId, name.trim());
      const patch = { name: result.name, customName: result.customName, defaultName: result.defaultName };
      setMyRoutes((prev) => prev.map((item) => (item.routeId === route.routeId ? { ...item, ...patch } : item)));
      setRoutes((prev) => prev.map((item) => (item.routeId === route.routeId ? { ...item, name: result.name } : item)));
      showToast(result.customName ? `이름을 '${result.customName}'(으)로 바꿨어요.` : "원래 이름으로 되돌렸어요.");
      return true;
    } catch (err) {
      // 서버에 이름 바꾸기 API가 없으면(Not Found) 이 브라우저에 저장
      if (err.missingApi) {
        const trimmed = name.trim();
        const defaultName = route.defaultName ?? route.name;
        writeLocalName(user, route.routeId, trimmed);
        const patch = { name: trimmed || defaultName, customName: trimmed || null, defaultName, localName: Boolean(trimmed) };
        setMyRoutes((prev) => prev.map((item) => (item.routeId === route.routeId ? { ...item, ...patch } : item)));
        setRoutes((prev) => prev.map((item) => (item.routeId === route.routeId ? { ...item, name: patch.name } : item)));
        showToast(trimmed ? `이름을 '${trimmed}'(으)로 바꿨어요. (이 브라우저에만 저장돼요)` : "원래 이름으로 되돌렸어요.");
        return true;
      }
      showToast(`이름을 바꾸지 못했어요. ${err.message}`);
      return false;
    }
  }

  // 설정 ↔ 결과 화면이 바뀌면 왼쪽 패널을 맨 위부터 보여줌
  useEffect(() => {
    panelRef.current?.scrollTo?.(0, 0);
  }, [view, mode]);

  // 비교 결과가 오면 선호 버튼이 보이도록 패널 위치로 스크롤
  useEffect(() => {
    preferencePanel.current?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
  }, [comparison]);

  // 주유소 표시 상태
  const [showGas, setShowGas] = useState(false);
  const [showPoi, setShowPoi] = useState(false);
  const [showParking, setShowParking] = useState(false);
  const [mapPopupOpen, setMapPopupOpen] = useState(false);
  const [gasStations, setGasStations] = useState([]);
  const [gasLoading, setGasLoading] = useState(false);
  const [gasError, setGasError] = useState("");

  const selectedRoute = routes.find((route) => route.id === selectedId) ?? null;
  const sheet = useBottomSheet(panelRef, view === "results" && routes.length > 0);   // 모바일 결과: 끌어올리는 시트
  const localStops = useMemo(() => (showPoi || showParking) && selectedRoute ? findRoutePlaces(selectedRoute,mode==="loop"?loopOptions.prefs:options.prefs) : {places:[],parking_on_route:[]},[showPoi,showParking,selectedRoute,mode,options,loopOptions]);

  // 풍경 미리보기(로드뷰): 열었을 때만 지점을 고르고 지도에 번호 핀을 찍음
  const [previewOpen, setPreviewOpen] = useState(false);
  const [viewpointIndex, setViewpointIndex] = useState(0);
  const viewpoints = useMemo(
    () => (previewOpen && selectedRoute ? pickViewpoints(selectedRoute) : []),
    [previewOpen, selectedRoute]
  );
  useEffect(() => {
    setViewpointIndex(0); // 다른 경로를 고르면 1번 지점부터
  }, [selectedId]);

  // 주유소 보기가 켜져 있으면, 선택한 경로가 바뀔 때마다 그 경로 주변 주유소를 다시 찾음
  useEffect(() => {
    if (!showGas || !selectedRoute) {
      setGasStations([]);
      setGasError("");
      setGasLoading(false);
      return;
    }
    let cancelled = false; // 검색 중에 다른 경로를 고르면 이전 결과는 버림
    setGasLoading(true);
    setGasError("");
    findGasStationsAlongRoute(selectedRoute)
      .then((stations) => {
        if (!cancelled) setGasStations(stations);
      })
      .catch((err) => {
        if (!cancelled) {
          setGasStations([]);
          setGasError(err.message);
        }
      })
      .finally(() => {
        if (!cancelled) setGasLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [showGas, selectedRoute]);

  function clearResults() {
    resultVersion.current += 1;
    setComparison(null);
    setRecommendedId(null);
    setPersonalized(false);
    setSavedId(null);
    setRoutes([]);
    setSelectedId(null);
    setHoveredId(null);
    setNotices([]);
    setError("");
    setLoading(false);
    clearShareUrl(); // 조건이 바뀌면 주소창의 공유 링크도 지움
  }

  function changeMode(nextMode) {
    clearResults();
    setView("settings");
    setPickTarget(null);
    setMode(nextMode);
    // 테스트하기 편하게 Mock 데이터와 같은 장소로 미리 채움
    if (nextMode === "destination") {
      setStart(findPlace("yeouido"));
      setEnd(findPlace("seoulforest"));
    } else if (nextMode === "loop") {
      setStart(findPlace("konkuk"));
      setEnd(null);
      setLoopStep(1);
      setWaypoint(null);
      setLoopOptions(DEFAULT_LOOP_OPTIONS);
    } else {
      setStart(null);
      setEnd(null);
    }
  }

  function changeStart(place) {
    setStart(place);
    clearResults();
  }

  // 출발지와 목적지 서로 바꾸기
  function swapPlaces() {
    setStart(end);
    setEnd(start);
    setPickTarget(null);
    clearResults();
  }

  function changeEnd(place) {
    setEnd(place);
    clearResults();
  }

  function changeWaypoint(place) {
    setWaypoint(place);
    clearResults();
  }

  function handleMapClick(position) {
    if (!pickTarget) return;
    const place = {
      name: `지도에서 선택 (${position[0].toFixed(4)}, ${position[1].toFixed(4)})`,
      position,
    };
    if (pickTarget === "start") changeStart(place);
    else if (pickTarget === "waypoint") changeWaypoint({ ...place, custom: true });
    else changeEnd(place);
    setPickTarget(null);
  }

  // override: 공유 링크로 들어왔을 때처럼, 화면 상태 대신 쓸 검색 조건
  async function handleSearch({ searchOptions = options, override = {} } = {}) {
    const query = { mode, start, end, durationMin, options: searchOptions, waypoint, loopOptions, ...override };
    if (!query.start || (query.mode === "destination" && !query.end)) {
      setError(query.mode === "destination" ? "출발지와 목적지를 정해주세요." : "출발지를 정해주세요.");
      return;
    }
    clearResults();
    const version = resultVersion.current;
    setPickTarget(null);
    setLoading(true);
    setView("results"); // 바로 결과 화면으로 넘어가서 불러오는 중임을 보여줌
    try {
      const request = buildRouteRequest(query);
      const result = await fetchRoutes(request);
      if (version !== resultVersion.current) return; // 그사이 입력이 바뀌었으면 버림
      if (result.routes.length === 0) throw new Error("조건에 맞는 경로가 없어요.");
      setRoutes(result.routes.map(route=>({...route,routeId:route.routeId??`preview-${request.mode}-${route.id}` })));
      setSelectedId(result.recommendedRouteId ?? result.routes.at(-1)?.id ?? null);
      // 승진님 문서: 서버가 personalizationApplied: true를 줄 때만 "내 취향 반영"
      const applied = result.personalizationApplied === true;
      setPersonalized(applied);
      // 선호 비교가 있거나, 별점으로 학습한 개인화 추천이면 "추천" 표시
      setRecommendedId(result.comparison || applied ? result.recommendedRouteId : null);
      setComparison(result.comparison ?? null);
      setNotices(result.notices ?? []);
    } catch (err) {
      if (version === resultVersion.current) {
        setError(`경로를 불러오지 못했어요. ${err.message}`);
        setView("settings"); // 실패하면 조건 화면으로 돌아가서 다시 시도
      }
    } finally {
      if (version === resultVersion.current) setLoading(false);
    }
  }

  // 공유 링크로 들어오면 그 조건을 채우고 바로 검색
  // (주소창의 검색 조건은 handleSearch → clearResults에서 바로 지워져서, 주소창에는 남지 않음)
  useEffect(() => {
    if (readShareCode()) return; // 서버 공유 코드는 아래에서 따로 처리
    const shared = readShareUrl();
    if (!shared) return;
    setMode(shared.mode);
    setStart(shared.start);
    setEnd(shared.end);
    const sharedOptions = normalizeOptions(shared.options ?? DEFAULT_OPTIONS); // 예전 형식 링크도 취향으로 바꿈
    setOptions(sharedOptions);
    if (shared.durationMin) setDurationMin(shared.durationMin);
    const sharedLoop = shared.loopOptions ?? DEFAULT_LOOP_OPTIONS;
    if (shared.mode === "loop") {
      setWaypoint(shared.waypoint ?? null);
      setLoopOptions(sharedLoop);
      setLoopStep(3);
    }
    // fetchRoutes가 지원 목록 확인을 기다리며, 실패하면 handleSearch가 오류 표시.
    handleSearch({
      searchOptions: sharedOptions,
      override: {
        mode: shared.mode,
        start: shared.start,
        end: shared.end,
        durationMin: shared.durationMin ?? DEFAULT_DURATION,
        waypoint: shared.waypoint ?? null,
        loopOptions: sharedLoop,
      },
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 서버에 저장된 경로를 그대로 화면에 보여주기 (공유 링크, 내 경로)
  function showStoredRoutes({ mode: nextMode, start: nextStart, end: nextEnd, options: nextOptions, durationMin: nextDuration, routes: nextRoutes, selectedKey }) {
    clearResults();
    setMode(nextMode);
    setStart(nextStart);
    setEnd(nextEnd);
    if (nextOptions) setOptions(normalizeOptions(nextOptions)); // 예전에 저장된 검색(shape·scenery)도 취향으로 바꿈
    setDurationMin(nextDuration ?? DEFAULT_DURATION);
    setWaypoint(null);
    setLoopStep(3);
    const normalized = normalizeResponse({ routes: nextRoutes }).routes;
    setRoutes(normalized);
    setSelectedId(selectedKey ?? normalized[0]?.id ?? null);
    setView("results");
  }

  // 내 경로 목록에서 하나를 지도에 보여주기 (출발·도착은 경로의 처음·끝 좌표)
  function openMyRoute(route) {
    const coords = route.coords ?? [];
    const isLoop = route.mode === "loop";
    showStoredRoutes({
      mode: isLoop ? "loop" : "destination",
      start: { name: route.startName ?? "출발지", position: coords[0] },
      end: isLoop ? null : { name: route.endName ?? route.startName ?? "도착지", position: coords[coords.length - 1] },
      durationMin: route.requestedDurationMin,
      routes: [route],
      selectedKey: route.id,
    });
  }

  // 공유 링크 (?share=코드)로 들어오면 서버에 저장된 결과를 그대로 보여줌
  useEffect(() => {
    const code = readShareCode();
    if (!code || !USE_BACKEND) return;
    let cancelled = false;
    openShare(code)
      .then((shared) => {
        if (cancelled) return;
        const { request } = shared;
        showStoredRoutes({ ...request, routes: shared.routes, selectedKey: shared.selectedRouteId });
        // 주소창의 ?share=코드는 showStoredRoutes(clearResults)에서 지워짐 → 주소창은 깨끗하게
      })
      .catch((err) => {
        if (!cancelled) {
          clearShareUrl();
          showToast(`공유 링크를 열지 못했어요. ${err.message}`);
        }
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function copyShareLink() {
    let url = buildShareUrl({ mode, start, end, options, durationMin, waypoint, loopOptions });
    // 서버에 저장된 경로면 짧은 공유 코드 링크로 (받은 사람도 똑같은 경로를 봄)
    if (USE_BACKEND && selectedRoute?.routeId) {
      try {
        const share = await createShare(selectedRoute.routeId);
        url = shareCodeUrl(share.code);
      } catch {
        // 공유 코드를 못 만들면 검색 조건 링크로 대신
      }
    }
    const ok = await copyText(url);
    showToast(ok ? "링크를 복사했어요. 받은 사람도 같은 경로를 볼 수 있어요." : "링크를 복사하지 못했어요.");
  }

  // 기본 경로와 녹지 경로를 비교해서 개인화 추천 받기
  function comparePreferences() {
    setOptions(PREFERENCE_OPTIONS);
    handleSearch({ searchOptions: PREFERENCE_OPTIONS });
  }

  // 사용자가 더 마음에 드는 경로를 골라 저장 (다음 검색부터 추천에 반영)
  async function handlePreference(routeId) {
    if (saving || savedId || !comparison?.routeIds.includes(routeId)) return;
    const version = resultVersion.current;
    setSelectedId(routeId);
    setSaving(true);
    setError("");
    try {
      const result = await saveRouteChoice(comparison.id, routeId);
      if (version === resultVersion.current) setSavedId(result.selectedRouteId);
    } catch (err) {
      if (version === resultVersion.current) setError(`선호를 저장하지 못했어요. ${err.message}`);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="app">
      <header className="header">
        <Logo onClick={() => changeMode(null)} />
        <span className="slogan">내 취향에 맞는 드라이브 코스로!</span>
        <span
          className="badge header-badge"
          title={USE_BACKEND ? "기본·직선·곡선·녹지 경로는 서버에서 계산해요" : "미리 만들어 둔 예시 경로를 보여줘요"}
        >
          {USE_BACKEND ? "경로 서버 연결됨" : "독립 시연"}
        </span>
        <nav className="header-nav">
          <button type="button" className="header-link" onClick={() => setShowAbout(true)}>
            서비스 소개
          </button>
          {user ? (
            <>
              <button type="button" className={`header-link ${view === "my" ? "on" : ""}`} onClick={openMyRoutes}>
                내 경로
              </button>
              <span className="header-user">{user.nickname}님</span>
              <button type="button" className="header-link" onClick={logout}>
                로그아웃
              </button>
            </>
          ) : (
            <button type="button" className="header-login" onClick={() => openLogin()}>
              <UiIcon name="user" size={17} />로그인
            </button>
          )}
        </nav>
      </header>

      <main className="main">
        <aside className="panel" ref={panelRef}>
          {sheet.enabled && <div className="sheet-handle" {...sheet.handleProps}><span /></div>}
          {view === "my" ? (
            <MyRoutesPanel
              routes={myRoutes}
              loading={myLoading}
              error={myError}
              onBack={() => setView(routes.length > 0 ? "results" : "settings")}
              onOpen={openMyRoute}
              onUnsave={handleUnsaveFromList}
              onRename={handleRenameRoute}
              onRetry={loadMyRoutes}
              tab={myTab}
              onTab={setMyTab}
              history={history}
              historyLoading={historyLoading}
              historyError={historyError}
              onOpenHistory={handleOpenHistory}
              onDeleteHistory={handleDeleteHistory}
              onClearHistory={handleClearHistory}
              onRetryHistory={loadHistory}
            />
          ) : mode === null ? (
            <ModeChooser onChange={changeMode} />
          ) : view === "results" && (routes.length > 0 || loading) ? (
            <ResultsPanel
              mode={mode}
              start={start}
              end={end}
              options={options}
              durationMin={durationMin}
              waypoint={waypoint}
              loopOptions={loopOptions}
              preview={{
                open: previewOpen,
                onToggle: () => setPreviewOpen((open) => !open),
                viewpoints,
                active: viewpointIndex,
                onActive: setViewpointIndex,
              }}
              routes={routes}
              selectedId={selectedId}
              onSelect={setSelectedId}
              onHover={setHoveredId}
              recommendedId={recommendedId}
              personalized={personalized}
              loggedIn={Boolean(user)}
              notices={notices}
              loading={loading}
              onEdit={() => setView("settings")}
              onShare={copyShareLink}
              onToast={showToast}
              feedback={{
                stars: selectedRoute?.routeId ? myStars[selectedRoute.routeId] ?? null : null,
                saved: Boolean(selectedRoute?.routeId && mySaved[selectedRoute.routeId]),
                busy: feedbackBusy,
                onRate: (stars) => handleRate(selectedRoute, stars),
                onToggleSave: () => handleToggleSave(selectedRoute),
              }}
            >
              {comparison && (
                <section className="preference-panel" ref={preferencePanel}>
                  <h3>어느 경로가 더 마음에 드세요?</h3>
                  <p className="preference-recommendation">
                    지금 추천: <strong>{routes.find((route) => route.id === recommendedId)?.name}</strong>
                  </p>
                  <div className="preference-actions">
                    {routes
                      .filter((route) => comparison.routeIds.includes(route.id))
                      .map((route) => (
                        <button
                          key={route.id}
                          type="button"
                          className="route-preference"
                          disabled={saving || Boolean(savedId)}
                          onClick={() => handlePreference(route.id)}
                        >
                          {route.id === savedId ? `${route.name} 저장됨` : `${route.name} 선호`}
                        </button>
                      ))}
                  </div>
                  {error && <div className="message error">{error}</div>}
                  {savedId && <p className="message notice">선호를 저장했어요. 다음 검색부터 추천에 반영돼요.</p>}
                </section>
              )}
            </ResultsPanel>
          ) : (
            <>
              <ModeTabs mode={mode} onChange={changeMode} />

              {routes.length > 0 && (
                <button type="button" className="back-to-results" onClick={() => setView("results")}>
                  ← 이전 검색 결과 다시 보기
                </button>
              )}

              {mode === "loop" ? (
                <LoopWizard
                  step={loopStep}
                  onStep={(next) => {
                    setPickTarget(null);
                    setLoopStep(next);
                  }}
                  start={start}
                  onStartChange={changeStart}
                  pickTarget={pickTarget}
                  onPickTarget={setPickTarget}
                  durationMin={durationMin}
                  onDuration={(next) => {
                    setDurationMin(next);
                    clearResults();
                  }}
                  waypoint={waypoint}
                  onWaypoint={changeWaypoint}
                  loopOptions={loopOptions}
                  onLoopOptions={(next) => {
                    setLoopOptions(next);
                    clearResults();
                  }}
                  serverLoop={serverLoop}
                  durationChoices={serverInfo.durations}
                  backend={USE_BACKEND}
                  loading={loading}
                  error={error}
                  onSearch={() => handleSearch()}
                />
              ) : (
              <>
              {/* 출발지·목적지 */}
              <section className="settings-section">
                <h3 className="settings-title">{mode === "destination" ? "어디로 갈까요?" : "어디서 출발할까요?"}</h3>
                <div className="place-box">
                  <PlaceField
                    type="start"
                    label={mode === "loop" ? "출발지 (도착지와 같음)" : "출발지"}
                    place={start}
                    isPicking={pickTarget === "start"}
                    onChange={changeStart}
                    onPick={() => setPickTarget(pickTarget === "start" ? null : "start")}
                    allowMyLocation
                  />

                  {mode === "destination" && (
                    <>
                      <div className="place-divider">
                        <button type="button" className="swap-button" onClick={swapPlaces} title="출발지와 목적지 바꾸기">
                          ⇅ 출발지·목적지 바꾸기
                        </button>
                      </div>
                      <PlaceField
                        type="end"
                        label="목적지"
                        place={end}
                        isPicking={pickTarget === "end"}
                        onChange={changeEnd}
                        onPick={() => setPickTarget(pickTarget === "end" ? null : "end")}
                      />
                    </>
                  )}
                </div>
              </section>

              {/* 경로 옵션 */}
              <section className="settings-section">
                <h3 className="settings-title">경로 옵션</h3>
                <p className="settings-desc">원하는 특징을 고르면 그 경로가 추가돼요. 기본 경로는 비교용으로 항상 함께 보여요.</p>
                <OptionSelector
                  realPrefs={USE_BACKEND ? realPrefs : null}
                  requireReal={USE_BACKEND}
                  supportStatus={serverInfo.status}
                  supportError={serverInfo.error}
                  onRetrySupport={() => loadServerPrefs().catch(() => {})}
                  value={options}
                  onChange={(next) => {
                    setOptions(next);
                    clearResults();
                  }}
                />
              </section>

              {/* 검색 버튼: 패널을 스크롤해도 아래에 붙어 있음 */}
              <div className="settings-actions">
                {error && (
                  <div className="message error error-retry">
                    <span>{error}</span>
                    {error.startsWith("경로를 불러오지") && (
                      <button type="button" onClick={() => handleSearch()} disabled={loading}>
                        다시 시도
                      </button>
                    )}
                  </div>
                )}
                <button
                  type="button"
                  className="search-button"
                  onClick={() => handleSearch()}
                  disabled={loading || saving}
                >
                  {loading ? "찾는 중…" : mode === "destination" ? "경로 찾기" : "코스 추천받기"}
                </button>

                {mode === "destination" && USE_BACKEND && (
                  <button
                    type="button"
                    className="search-button preference-search"
                    onClick={comparePreferences}
                    disabled={loading || saving}
                  >
                    기본·숲길 선호 비교
                  </button>
                )}
                {mode === "destination" && USE_BACKEND && !user && (
                  <p className="login-hint">
                    <button type="button" onClick={() => openLogin()}>
                      로그인
                    </button>
                    하면 고른 경로와 별점이 저장돼서 나에게 맞는 경로를 추천받아요.
                  </p>
                )}
              </div>
                          </>
              )}
            </>
          )}
        </aside>

        <section className={`map-area ${pickTarget ? "picking" : ""} ${mapPopupOpen ? "has-popup" : ""}`}>
          {pickTarget && (
            <div className="map-hint">
              {pickTarget === "start" ? "출발지" : pickTarget === "waypoint" ? "경유지" : "목적지"}로 정할 곳을 지도에서 클릭하세요
            </div>
          )}
          {loading && (
            <div className="map-loading">
              <span className="spinner" />
              경로 계산 중…
            </div>
          )}
          {routes.length > 0 && (
            <div className="map-tools">
              <button type="button" className="map-tool unavailable" onClick={()=>showToast("주유소는 시연에서 외부 API 연결을 생략했어요.")}><UiIcon name="gas" size={20} />주유소</button>
              <button type="button" className="map-tool unavailable" onClick={()=>showToast("실시간 교통은 외부 API 연결이 필요해요.")}><UiIcon name="traffic" size={20} />교통</button>
              <button type="button" className={`map-tool ${showPoi?"on":""}`} onClick={()=>setShowPoi(v=>!v)} aria-pressed={showPoi}><UiIcon name="mapPin" size={20} />명소</button>
              <button type="button" className={`map-tool ${showParking?"on":""}`} onClick={()=>setShowParking(v=>!v)} aria-pressed={showParking}><UiIcon name="parking" size={20} />주차장</button>
              <button
                hidden
                type="button"
                className={`gas-toggle ${showGas ? "on" : ""}`}
                onClick={() => setShowGas(!showGas)}
                disabled={!GAS_SEARCH_AVAILABLE}
                title={GAS_SEARCH_AVAILABLE ? "" : "카카오 키가 있어야 주유소를 찾을 수 있어요"}
              >
                주유소 {showGas ? "숨기기" : "보기"}
              </button>
              {showGas && (
                <div className="gas-status">
                  {gasLoading
                    ? "선택한 경로 주변 주유소를 찾는 중…"
                    : gasError
                      ? gasError
                      : `선택한 경로 주변 주유소 ${gasStations.length}곳`}
                </div>
              )}
            </div>
          )}
          {selectedRoute?.legs?.length === 2 && (
            <div className="leg-legend" aria-label="지도 범례">
              {selectedRoute.legs.map((leg, index) => (
                <span key={leg.label}>
                  <i style={{ background: LEG_COLORS[index] }} />
                  {leg.label}
                </span>
              ))}
            </div>
          )}
          <MapView
            start={start}
            end={mode === "destination" ? end : null}
            waypoint={mode === "loop" ? waypoint : null}
            viewpoints={viewpoints}
            activeViewpoint={viewpointIndex}
            onViewpoint={setViewpointIndex}
            routes={routes}
            selectedId={selectedId}
            onSelect={setSelectedId}
            onMapClick={handleMapClick}
            gasStations={showGas ? gasStations : []}
            pois={showPoi?localStops.places:[]}
            parking={showParking?localStops.parking_on_route:[]}
            hoveredId={hoveredId}
            onPopupOpenChange={setMapPopupOpen}
          />
        </section>
      </main>

      <footer className="app-footer">
        <span>DrivePick · 전기전자심화설계 및 소프트웨어 실습 2조</span>
        <span>지도 © OpenStreetMap 기여자 · 저장 데이터로 시연</span>
      </footer>

      {showAbout && <AboutModal onClose={() => setShowAbout(false)} />}
      {loginPrompt && (
        <LoginModal reason={loginPrompt.reason} onClose={() => setLoginPrompt(null)} onLoggedIn={handleLoggedIn} />
      )}
      <Toast key={toast?.id} toast={toast} onDone={hideToast} />
    </div>
  );
}
