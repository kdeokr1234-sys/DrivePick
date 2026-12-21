import { Fragment, useEffect, useRef } from "react";
import L from "leaflet";
import {
  MapContainer,
  TileLayer,
  Marker,
  Tooltip,
  Polyline,
  Popup,
  useMap,
  useMapEvents,
} from "react-leaflet";
import { getRouteColor } from "../constants";
import { iconMarkup } from "./UiIcon";
import StopPopup from "./StopPopup";

// 좌표 형식은 항상 [위도, 경도] 순서 (Leaflet 기준)
const SEOUL_CENTER = [37.5358, 126.9885]; // 서울시청
const DEFAULT_ZOOM = 13;

// 출발/도착 마커 (지도 앱처럼: 출발은 작은 원, 도착은 물방울 핀)
const START_ICON = L.divIcon({
  className: "marker-icon",
  html: '<div class="start-dot"></div>',
  iconSize: [22, 22],
  iconAnchor: [11, 11], // 원의 가운데가 좌표
});

const END_ICON = L.divIcon({
  className: "marker-icon",
  html: `<svg class="end-pin" viewBox="0 0 34 44" width="34" height="44"><path d="M17 43C17 43 3 27 3 16a14 14 0 0 1 28 0c0 11-14 27-14 27z" fill="#e5383b" stroke="#fff" stroke-width="2.5"/><circle cx="17" cy="16" r="5" fill="#fff"/></svg>`,
  iconSize: [34, 44],
  iconAnchor: [17, 43], // 핀 끝이 좌표
});

// 한 바퀴 돌기 경유지 핀 (도착 핀과 구분되게 보라색)
const WAYPOINT_ICON = L.divIcon({
  className: "marker-icon",
  html: `<svg class="end-pin" viewBox="0 0 34 44" width="30" height="39"><path d="M17 43C17 43 3 27 3 16a14 14 0 0 1 28 0c0 11-14 27-14 27z" fill="#7c3aed" stroke="#fff" stroke-width="2.5"/><circle cx="17" cy="16" r="5" fill="#fff"/></svg>`,
  iconSize: [30, 39],
  iconAnchor: [15, 38],
});

// 풍경 미리보기 지점 번호 핀
function viewpointIcon(number, active) {
  return L.divIcon({
    className: "marker-icon",
    html: `<div class="viewpoint-pin ${active ? "on" : ""}">${number}</div>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
  });
}

// 순환 코스의 가는 길·오는 길 색 (지도 범례와 같은 색)
export const LEG_COLORS = ["#2563eb", "#16a34a"];

// 주유소 마커 (CSS는 App.css의 .gas-marker 부분)
const GAS_ICON = L.divIcon({
  className: "gas-icon",
  html: `<div class="gas-marker"><svg viewBox="0 0 24 24" width="14" height="14" fill="#fff"><path d="M4 3h9a1 1 0 0 1 1 1v8h1.5A1.5 1.5 0 0 1 17 13.5V17a1 1 0 0 0 2 0v-6.6l-2.7-2.7 1.4-1.4 3 3a1 1 0 0 1 .3.7V17a3 3 0 0 1-6 0v-3h-1v7H3V4a1 1 0 0 1 1-1zm1 2v5h7V5H5z"/></svg></div>`,
  iconSize: [24, 24],
  iconAnchor: [12, 12],
});

// 지도 범위 맞추기
// - 경로 결과나 출발·도착이 바뀌면: 전부 보이게
// - 카드나 선을 눌러 선택만 바꾸면: 선택한 경로 전체가 보이게
function FitView({ points, selectedRoute }) {
  const map = useMap();
  const contentKey = JSON.stringify(points.length > 0 ? [points[0], points[points.length - 1], points.length] : null);
  const lastContentKey = useRef(null);
  const selectedId = selectedRoute?.id ?? null;

  // 지도 칸 크기가 바뀌면(모바일 결과 화면에서 지도가 화면 전체로 커질 때 등) Leaflet에 알려 줌
  useEffect(() => {
    if (typeof ResizeObserver !== "function") return undefined;
    const ro = new ResizeObserver(() => map.invalidateSize({ pan: false }));
    ro.observe(map.getContainer());
    return () => ro.disconnect();
  }, [map]);

  useEffect(() => {
    map.invalidateSize({ pan: false });
    // 모바일 결과 화면에서는 아래 시트가 지도를 덮으므로, 경로가 시트 위쪽에 보이게 맞춤
    const sheet = map.getContainer().closest(".main")?.querySelector(".panel");
    const covered = sheet && getComputedStyle(sheet).position === "absolute" ? sheet.getBoundingClientRect().height : 0;
    const fit = (pts, pad, opts = {}) => map.fitBounds(pts, { paddingTopLeft: [pad, pad], paddingBottomRight: [pad, pad + covered], ...opts });
    if (contentKey !== lastContentKey.current) {
      lastContentKey.current = contentKey;
      if (points.length === 1) {
        map.setView(points[0], 14);
      } else if (points.length >= 2) {
        fit(points, 60);
      }
      return;
    }
    if (selectedRoute?.coords?.length >= 2) {
      fit(selectedRoute.coords, 70, { maxZoom: 15 });
    }
    // points·selectedRoute 객체는 매번 새로 만들어지므로, 내용이 바뀐 경우(key)에만 실행
  }, [contentKey, selectedId, map]);

  return null;
}

// 지도 클릭을 App으로 전달 (지도에서 장소 선택할 때 사용)
function ClickHandler({ onMapClick, onPopupOpenChange }) {
  useMapEvents({
    click(e) {
      onMapClick?.([e.latlng.lat, e.latlng.lng]);
    },
    popupopen() { onPopupOpenChange?.(true); },
    popupclose() { onPopupOpenChange?.(false); },
  });
  return null;
}

const stopIcons = { culture: "culture", nature: "forest", view: "view", cafe: "coffee", parking: "parking" };
function stopIcon(category){
  const name = stopIcons[category] ?? "mapPin";
  return L.divIcon({
    className: "marker-icon",
    html: `<span class="stop-pin stop-pin-${name} ${category==="parking"?"parking":""}">${iconMarkup(name, 20)}</span>`,
    iconSize: [36, 40],
    iconAnchor: [18, 38],
    popupAnchor: [0, -34],
  });
}
const reduceMotion = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

// 경로 선이 출발지부터 부드럽게 그려지는 효과 (선택 경로가 바뀔 때마다)
// SVG pathLength=1 로 길이를 고정해 두면, 그리는 중에 지도가 확대·축소돼도 끊기지 않고 이어서 그려짐
function DrawnPolyline({ delay = 0, duration = 900, ...props }) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current?.getElement?.();
    if (!el || reduceMotion() || typeof el.animate !== "function") return undefined;
    el.setAttribute("pathLength", "1");
    el.style.strokeDasharray = "1 2";
    const anim = el.animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }],
      { duration, delay, easing: "cubic-bezier(.45,.05,.25,1)", fill: "both" });
    const done = () => { el.style.strokeDasharray = ""; el.removeAttribute("pathLength"); };
    anim.onfinish = () => { done(); anim.cancel(); };
    return () => { anim.cancel(); done(); };
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  return <Polyline ref={ref} {...props} />;
}

export default function MapView({
  start,
  end,
  waypoint = null,
  viewpoints = [], // 풍경 미리보기 지점 (번호 핀, 누르면 그 지점 로드뷰)
  activeViewpoint = 0,
  onViewpoint,
  routes = [],
  selectedId,
  onSelect,
  onMapClick,
  gasStations = [],
  pois = [],
  parking = [],
  hoveredId = null,
  onPopupOpenChange,
}) {
  const points = routes.flatMap((route) => route.coords);
  if (start) points.push(start.position);
  if (end) points.push(end.position);
  if (waypoint) points.push(waypoint.position);

  const selectedIndex = routes.findIndex((route) => route.id === selectedId);
  const selectedRoute = routes[selectedIndex];
  const hoveredIndex = routes.findIndex((route) => route.id === hoveredId);
  const hoveredRoute = hoveredId !== selectedId ? routes[hoveredIndex] : null;

  return (
    <MapContainer center={SEOUL_CENTER} zoom={DEFAULT_ZOOM} scrollWheelZoom={true} className="map">
      {/* OpenStreetMap 지도 (App.css에서 회색 톤으로 바꿔 경로 선이 잘 보이게 함) */}
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      />

      <FitView points={points} selectedRoute={selectedRoute} />
      <ClickHandler onMapClick={onMapClick} onPopupOpenChange={onPopupOpenChange} />

      {/* 선택되지 않은 경로: 얇고 연하게 (테두리 없음) */}
      {routes.map((route, index) =>
        route.id === selectedId ? null : (
          <Fragment key={route.id}>
            <Polyline
              positions={route.coords}
              pathOptions={{ color: getRouteColor(index), weight: 3, opacity: 0.55 }}
              interactive={false}
            />
            {/* 얇은 선도 쉽게 클릭되도록 보이지 않는 넓은 선을 겹쳐 둠 */}
            <Polyline
              positions={route.coords}
              pathOptions={{ color: "#000000", weight: 14, opacity: 0 }}
              eventHandlers={{ click: () => onSelect?.(route.id) }}
            >
              <Tooltip sticky>{route.name}</Tooltip>
            </Polyline>
          </Fragment>
        )
      )}

      {/* 카드에 마우스를 올린 경로: 같은 두께로 진하게만 미리 보기 */}
      {hoveredRoute && (
        <Polyline
          key={`hover-${hoveredRoute.id}`}
          positions={hoveredRoute.coords}
          pathOptions={{ color: getRouteColor(hoveredIndex), weight: 5, opacity: 0.85, className: "route-preview" }}
          interactive={false}
        />
      )}

      {/* 선택된 순환 코스: 가는 길(파랑)·오는 길(초록)을 따로 그림 */}
      {selectedRoute?.legs?.length === 2 &&
        selectedRoute.legs.map((leg, index) => (
          <DrawnPolyline
            key={`leg-${selectedRoute.id}-${index}`}
            delay={index * 650}
            duration={650}
            positions={leg.coords}
            pathOptions={{ color: LEG_COLORS[index], weight: index === 0 ? 6 : 5, opacity: 0.95, className: "route-selected" }}
          >
            <Tooltip sticky>
              {selectedRoute.name} · {leg.label}
            </Tooltip>
          </DrawnPolyline>
        ))}

      {/* 선택된 경로: 테두리 없이 선명한 한 줄, 맨 위에 그림 */}
      {selectedRoute && !(selectedRoute.legs?.length === 2) && (
        <DrawnPolyline
          key={`selected-${selectedRoute.id}`}
          positions={selectedRoute.coords}
          pathOptions={{ color: getRouteColor(selectedIndex), weight: 5, opacity: 1, className: "route-selected" }}
        >
          <Tooltip sticky>{selectedRoute.name}</Tooltip>
        </DrawnPolyline>
      )}

      {pois.map(p => (
        <Marker key={p.poi_id} position={[p.lat,p.lon]} icon={stopIcon(p.category)}>
          <Tooltip direction="top">{p.name}</Tooltip>
          <Popup className="drivepick-popup" minWidth={220} maxWidth={280}>
            <StopPopup place={p} icon={stopIcons[p.category] ?? "mapPin"} />
          </Popup>
        </Marker>
      ))}
      {parking.map(p => (
        <Marker key={p.id} position={[p.lat,p.lon]} icon={stopIcon("parking")}>
          <Tooltip direction="top">{p.name}</Tooltip>
          <Popup className="drivepick-popup" minWidth={220} maxWidth={280}>
            <StopPopup place={p} icon="parking" parking />
          </Popup>
        </Marker>
      ))}
      {/* 선택한 경로 주변 주유소 */}
      {gasStations.map((station) => (
        <Marker key={station.id} position={station.position} icon={GAS_ICON}>
          <Tooltip direction="top" offset={[0, -12]}>{station.name}</Tooltip>
          <Popup>
            <div className="gas-popup">
              <b>{station.name}</b>
              <div>{station.address}</div>
              {station.phone && <div>{station.phone}</div>}
              <div className="gas-popup-meta">경로에서 약 {station.fromRouteM}m</div>
              <a href={station.url} target="_blank" rel="noreferrer">
                카카오맵에서 자세히 보기
              </a>
            </div>
          </Popup>
        </Marker>
      ))}

      {start && (
        <Marker position={start.position} icon={START_ICON} zIndexOffset={1000}>
          <Tooltip direction="top" offset={[0, -12]}>출발: {start.name}</Tooltip>
        </Marker>
      )}

      {viewpoints.map((vp, index) => (
        <Marker
          key={vp.id}
          position={vp.position}
          icon={viewpointIcon(index + 1, index === activeViewpoint)}
          zIndexOffset={index === activeViewpoint ? 1200 : 1100}
          eventHandlers={{ click: () => onViewpoint?.(index) }}
        >
          <Tooltip direction="top" offset={[0, -14]}>
            {index + 1}. {vp.label}
          </Tooltip>
        </Marker>
      ))}

      {waypoint && (
        <Marker position={waypoint.position} icon={WAYPOINT_ICON} zIndexOffset={900}>
          <Tooltip direction="top" offset={[0, -36]}>경유: {waypoint.name}</Tooltip>
        </Marker>
      )}

      {end && (
        <Marker position={end.position} icon={END_ICON} zIndexOffset={1000}>
          <Tooltip direction="top" offset={[0, -42]}>도착: {end.name}</Tooltip>
        </Marker>
      )}
    </MapContainer>
  );
}
