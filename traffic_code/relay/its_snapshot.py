"""ITS 실시간 속도 5분 수집 + 스냅샷 제공 (학교 PC 중계용, 파이썬 표준 라이브러리만 사용)

왜: 탐색 요청마다 ITS를 부르면 한 번에 2.5~4초 + 중계 시간이 들고, 사용자가 늘면 ITS 호출과 월 한도도 같이 늘어남.
    ITS는 5분마다 갱신되므로 여기서 5분에 한 번만 받아 두고, Vercel 함수는 이 스냅샷만 읽음
    → 사용자 수와 관계없이 ITS 호출은 5분에 (사각형 수)번, 탐색 응답은 ITS를 기다리지 않음

실행 (학교 PC):
    set ITS_API_KEY=발급받은키
    set SNAPSHOT_TOKEN=Vercel의 ITS_RELAY_TOKEN과 같은 값
    python its_snapshot.py
  → http://127.0.0.1:8790/snapshot  (헤더 X-DrivePick-Relay-Token 필요)
     http://127.0.0.1:8790/health    (토큰 없이 상태만: 기준 시각, 링크 수, 최근 오류)
  외부 공개 (Tailscale, 기존 ts.net 주소에 경로만 추가):
    tailscale funnel --bg --set-path /its-snapshot http://127.0.0.1:8790
  → Vercel 환경변수 ITS_SNAPSHOT_URL = https://<기존 ts.net 주소>/its-snapshot/snapshot

환경변수 (모두 선택, 위 두 개만 필수)
    PORT=8790  HOST=127.0.0.1
    INTERVAL_SEC=300        수집 간격 (ITS 갱신 주기 5분)
    OFFSET_SEC=70           5분 경계 후 몇 초 뒤에 받을지 (ITS가 새 값을 올리는 데 걸리는 시간 여유)
    ACTIVE_HOURS=0-24       이 시간대에만 수집 (예: 6-24 → 새벽 0~6시 호출 안 함, 월 호출 25% 절약)
    SNAPSHOT_FILE=its_snapshot.json.gz   껐다 켜도 바로 제공하도록 저장해 두는 파일

월 ITS 호출 수 = 사각형 2개 × 288회/일 × 30일 ≈ 17,300회 (ACTIVE_HOURS=6-24 이면 ≈ 13,000회)
"""
import gzip
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KST = timezone(timedelta(hours=9))
ITS_URL = os.environ.get("ITS_API_URL", "https://openapi.its.go.kr:9443/trafficInfo")
API_KEY = os.environ.get("ITS_API_KEY", "").strip()
TOKEN = os.environ.get("SNAPSHOT_TOKEN", "").strip()
PORT = int(os.environ.get("PORT", "8790"))
HOST = os.environ.get("HOST", "127.0.0.1")
INTERVAL = int(os.environ.get("INTERVAL_SEC", "300"))
OFFSET = int(os.environ.get("OFFSET_SEC", "70"))
H0, H1 = (int(x) for x in os.environ.get("ACTIVE_HOURS", "0-24").split("-"))
SNAPSHOT_FILE = os.environ.get("SNAPSHOT_FILE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "its_snapshot.json.gz"))
MAX_RECT_AGE = 20 * 60  # 한 사각형이 계속 실패하면 20분 지난 값은 빼서 오래된 속도를 내보내지 않음

# 서비스 지역: 서울 + 경기 동부 7개 시군 (gg_east/data/gg_region.gpkg 범위). 둘이 조금 겹쳐도 괜찮음
RECTS = {
    "seoul": (126.755, 127.193, 37.408, 37.703),  # minX, maxX, minY, maxY
    "east": (127.080, 127.849, 37.135, 38.052),
}

state_lock = threading.Lock()
rect_data = {}  # name -> {"at": datetime, "speeds": {id: speed}}
served = {"gz": None, "etag": None, "at": None, "count": 0, "builtAt": None}
status = {"lastError": None, "lastRound": None, "roundSec": None, "calls": 0}


def log(msg):
    print(f"[{datetime.now(KST):%m-%d %H:%M:%S}] {msg}", flush=True)


class QuotaError(Exception):
    pass


def fetch_rect(name, rect):
    q = {"apiKey": API_KEY, "type": "all", "minX": rect[0], "maxX": rect[1], "minY": rect[2], "maxY": rect[3], "getType": "json"}
    url = f"{ITS_URL}?{urllib.parse.urlencode(q)}"
    status["calls"] += 1
    try:
        with urllib.request.urlopen(url, timeout=60) as res:
            data = json.loads(res.read())
    except urllib.error.HTTPError as e:
        body = e.read()[:400].decode("utf-8", "replace")
        if "4001" in body or "한도" in body:
            raise QuotaError(f"ITS 월 호출 한도 초과 ({e.code})") from None
        raise RuntimeError(f"ITS 응답 {e.code} {body[:120]}") from None
    header = data.get("header") or {}
    if str(header.get("resultCode", "0")) not in ("0", "00"):
        raise RuntimeError(f"ITS 오류 {header.get('resultCode')} {header.get('resultMsg', '')}")
    items = (data.get("body") or {}).get("items") or []
    speeds, created = {}, None
    for it in items:
        lid, spd = str(it.get("linkId") or ""), it.get("speed")
        try:
            v = float(spd)
        except (TypeError, ValueError):
            continue
        if lid:
            speeds[lid] = int(v) if v.is_integer() else v
        c = it.get("createdDate")
        if c and (created is None or c > created):
            created = c
    at = datetime.strptime(created, "%Y%m%d%H%M%S").replace(tzinfo=KST) if created else datetime.now(KST)
    return {"at": at, "speeds": speeds}


def rebuild():
    """살아 있는 사각형들을 합쳐 압축본을 만들어 둠 (요청마다 다시 만들지 않게)"""
    now = datetime.now(KST)
    with state_lock:
        live = {n: d for n, d in rect_data.items() if (now - d["at"]).total_seconds() <= MAX_RECT_AGE}
    if not live:
        return
    speeds = {}
    for d in live.values():
        speeds.update(d["speeds"])
    at = min(d["at"] for d in live.values())  # 가장 오래된 사각형 기준 (보수적으로)
    doc = {"v": 1, "at": at.isoformat(), "builtAt": now.isoformat(timespec="seconds"),
           "rects": {n: d["at"].isoformat() for n, d in live.items()}, "count": len(speeds), "speeds": speeds}
    gz = gzip.compress(json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode(), 6)
    etag = '"' + hashlib.sha1(gz).hexdigest()[:16] + '"'
    with state_lock:
        served.update(gz=gz, etag=etag, at=at, count=len(speeds), builtAt=now)
    tmp = SNAPSHOT_FILE + ".tmp"
    with open(tmp, "wb") as f:
        f.write(gz)
    os.replace(tmp, SNAPSHOT_FILE)


def load_saved():
    """재시작 직후에도 20분 안의 저장본이 있으면 바로 제공"""
    try:
        with open(SNAPSHOT_FILE, "rb") as f:
            doc = json.loads(gzip.decompress(f.read()))
        at = datetime.fromisoformat(doc["at"])
        if (datetime.now(KST) - at).total_seconds() <= MAX_RECT_AGE:
            with state_lock:
                rect_data["_saved"] = {"at": at, "speeds": doc["speeds"]}
            rebuild()
            log(f"저장본 불러옴: {doc['count']:,}개 링크, 기준 {at:%H:%M}")
    except FileNotFoundError:
        pass
    except Exception as e:  # 깨진 파일 등은 무시하고 새로 받음
        log(f"저장본 무시: {e}")


def collect_round():
    t0 = time.time()
    errors = []
    for name, rect in RECTS.items():  # 순서대로 하나씩 (동시에 부르면 ITS가 거절할 수 있음)
        for attempt in (1, 2):
            try:
                d = fetch_rect(name, rect)
                with state_lock:
                    rect_data[name] = d
                    rect_data.pop("_saved", None)
                break
            except QuotaError as e:
                errors.append(f"{name}: {e}")
                status["lastError"] = f"{datetime.now(KST):%H:%M} {e}"
                log(f"{name}: {e} — 이번 회차는 건너뜀 (한도를 늘린 뒤 다시 시도됨)")
                rebuild()
                return
            except Exception as e:
                if attempt == 2:
                    errors.append(f"{name}: {e}")
                    log(f"{name} 실패: {e}")
                else:
                    time.sleep(15)
    rebuild()
    status["roundSec"] = round(time.time() - t0, 1)
    status["lastRound"] = datetime.now(KST).isoformat(timespec="seconds")
    status["lastError"] = f"{datetime.now(KST):%H:%M} " + " / ".join(errors) if errors else status["lastError"]
    log(f"수집 {status['roundSec']}초, 링크 {served['count']:,}개, 기준 {served['at']:%H:%M}" + (f" (실패: {'; '.join(errors)})" if errors else ""))


def active_now():
    h = datetime.now(KST).hour
    return H0 <= h < H1


def collector():
    if not served["gz"] or (datetime.now(KST) - served["at"]).total_seconds() > INTERVAL:
        if active_now():
            collect_round()
    while True:
        now = time.time()
        nxt = (now // INTERVAL + 1) * INTERVAL + OFFSET
        if nxt - now > INTERVAL:
            nxt -= INTERVAL
        time.sleep(max(1, nxt - now))
        if active_now():
            try:
                collect_round()
            except Exception as e:  # 수집 스레드는 절대 죽지 않게
                log(f"수집 오류: {e}")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # 연결 재사용 (Vercel 함수가 다시 물을 때 TLS·연결 시간 절약)

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body=b"", headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        if path.endswith("/health"):
            age = (datetime.now(KST) - served["at"]).total_seconds() if served["at"] else None
            body = json.dumps({"ok": bool(served["gz"]) and age is not None and age <= MAX_RECT_AGE,
                               "at": served["at"].isoformat() if served["at"] else None,
                               "ageSec": round(age) if age is not None else None, "count": served["count"],
                               "bytesGz": len(served["gz"] or b""), **status}, ensure_ascii=False).encode()
            return self._send(200, body, {"Content-Type": "application/json; charset=utf-8"})
        if not path.endswith("/snapshot"):
            return self._send(404, b"not found")
        given = self.headers.get("X-DrivePick-Relay-Token", "")
        if not hmac.compare_digest(given.encode(), TOKEN.encode()):
            return self._send(403, b"bad token")
        with state_lock:
            gz, etag, at = served["gz"], served["etag"], served["at"]
        if not gz:
            return self._send(503, "아직 첫 수집 전".encode(), {"Content-Type": "text/plain; charset=utf-8", "Retry-After": "30"})
        common = {"ETag": etag, "Cache-Control": "no-store", "X-ITS-At": at.isoformat()}
        if self.headers.get("If-None-Match") == etag:
            return self._send(304, b"", common)
        if "gzip" in (self.headers.get("Accept-Encoding") or ""):
            return self._send(200, gz, {**common, "Content-Type": "application/json", "Content-Encoding": "gzip"})
        return self._send(200, gzip.decompress(gz), {**common, "Content-Type": "application/json"})

    do_HEAD = do_GET


def main():
    if not API_KEY or not TOKEN:
        sys.exit("ITS_API_KEY 와 SNAPSHOT_TOKEN 환경변수를 설정해 주세요.")
    load_saved()
    threading.Thread(target=collector, daemon=True).start()
    log(f"스냅샷 서버 http://{HOST}:{PORT}/snapshot  (사각형 {len(RECTS)}개, {INTERVAL // 60}분 간격, {H0}~{H1}시)")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
