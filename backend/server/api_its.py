"""Authenticated, bounded HTTPS-only relay for one ITS trafficInfo endpoint."""
import gzip
import hmac
import json
import http.client
import logging
import os
from pathlib import Path
from dataclasses import dataclass
import re
import stat
import threading
import time
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

router = APIRouter()
PATH = "/api/its/trafficInfo"
HOST = "openapi.its.go.kr"
PORT = 9443
UPSTREAM_PATH = "/trafficInfo"
TOKEN_FILE = Path.home() / ".config/drivepick/its-relay-token"
PARAMS = ("type", "minX", "maxX", "minY", "maxY", "getType")
MAX_QUERY_BYTES = 1024
MAX_RESPONSE_BYTES = 32 * 1024 * 1024
MAX_SPAN_DEGREES = 2.0
# Preserve the existing bounded upstream deadline. Socket timeout is
# not a hard wall deadline during upstream DNS/headers; check during reads.
TIMEOUT = 10.0
CAPACITY = threading.BoundedSemaphore(2)
COORD = re.compile(r"-?[0-9]{1,3}(?:\.[0-9]{1,8})?\Z")
SECURITY_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


class _RedactItsQuery(logging.Filter):
    def filter(self, record):
        # Uvicorn access records: client, method, full path, HTTP version, status.
        # This also prevents logging a wrongly submitted query credential.
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            path = args[2]
            if path.partition("?")[0].rstrip("/") == PATH:
                record.args = (*args[:2], path.partition("?")[0], *args[3:])
        return True


def configure_access_log():
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _RedactItsQuery) for f in logger.filters):
        logger.addFilter(_RedactItsQuery())


def error(status, message):
    return JSONResponse({"error": message}, status_code=status, headers=SECURITY_HEADERS)


def _valid_secret(value, low, high):
    return low <= len(value) <= high and all(33 <= b <= 126 for b in value)


def _configured_token():
    # Do not put the token in a release, an inherited environment snapshot,
    # or a log. Read on request so token rotation needs no server restart.
    try:
        fd = os.open(TOKEN_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            info = os.fstat(f.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_mode & 0o077 or info.st_size > 514):
                return None
            token = f.read(515).strip()
            return token if _valid_secret(token, 32, 512) else None
    except OSError:
        return None


def _header(request, name):
    values = request.headers.getlist(name)
    if len(values) != 1:
        return b""
    try:
        return values[0].encode("ascii")
    except UnicodeEncodeError:
        return b""


def _query(request):
    if len(request.scope.get("query_string", b"")) > MAX_QUERY_BYTES:
        raise ValueError
    pairs = request.query_params.multi_items()
    params = dict(pairs)
    if len(pairs) != len(PARAMS) or set(params) != set(PARAMS):
        raise ValueError
    if params["type"] != "all" or params["getType"] not in ("json", "xml"):
        raise ValueError
    coords = []
    for name in ("minX", "maxX", "minY", "maxY"):
        value = params[name]
        if not COORD.fullmatch(value):
            raise ValueError
        coords.append(float(value))
    x1, x2, y1, y2 = coords
    if not (-180 <= x1 < x2 <= 180 and -90 <= y1 < y2 <= 90
            and x2-x1 <= MAX_SPAN_DEGREES and y2-y1 <= MAX_SPAN_DEGREES):
        raise ValueError
    return params


class ResponseTooLarge(Exception):
    pass


class UpstreamRedirect(Exception):
    pass


@dataclass
class UpstreamResult:
    status: int
    media: str
    encoding: str
    data: bytes
    wait_ms: float
    read_ms: float


def _fetch_upstream_raw(params, key):
    # Fixed HTTPS endpoint, TLS validation, no redirects, no secret logging.
    t0 = time.monotonic()
    target = UPSTREAM_PATH + "?" + urlencode({"apiKey": key.decode("ascii"), **params})
    conn = http.client.HTTPSConnection(HOST, PORT, timeout=TIMEOUT)
    try:
        conn.request("GET", target, headers={"Accept": "*/*", "Accept-Encoding": "identity"})
        with conn.getresponse() as res:
            t1 = time.monotonic()
            if 300 <= res.status < 400:
                raise UpstreamRedirect
            if res.length is not None and res.length > MAX_RESPONSE_BYTES:
                raise ResponseTooLarge
            data = bytearray()
            while True:
                left = TIMEOUT - (time.monotonic()-t0)
                if left <= 0:
                    raise TimeoutError
                if conn.sock is not None:
                    conn.sock.settimeout(left)
                chunk = res.read1(min(64 * 1024, MAX_RESPONSE_BYTES-len(data)+1))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > MAX_RESPONSE_BYTES:
                    raise ResponseTooLarge
            if res.length not in (None, 0):
                raise http.client.IncompleteRead(b"")
            return UpstreamResult(
                res.status, res.getheader("Content-Type") or "application/octet-stream",
                res.getheader("Content-Encoding") or "identity", bytes(data),
                (t1-t0)*1000, (time.monotonic()-t1)*1000,
            )
    finally:
        conn.close()


FIELDS = ("linkId", "linkID", "LINK_ID", "speed", "spd", "SPEED")


def _lookup(obj, key):
    return obj.get(key) if isinstance(obj, dict) else None


def _first(*values):
    return next((v for v in values if v is not None), None)


def _reject_constant(_):
    raise ValueError("Non-JSON number")


def _items_and_header(data):
    # Match the supplied Vercel parseItsSpeeds() nullish lookup and aliases.
    response = _lookup(data, "response")
    body = _first(_lookup(data, "body"), _lookup(response, "body"), data)
    items_obj = _lookup(body, "items")
    items = _first(_lookup(items_obj, "item"), items_obj, _lookup(body, "item"))
    if isinstance(items, dict):
        items = [items]
    header = _lookup(data, "header")
    nested = _lookup(response, "header")
    code = _first(_lookup(header, "resultCode"), _lookup(nested, "resultCode"))
    msg = _first(_lookup(header, "resultMsg"), _lookup(nested, "resultMsg"))
    # Keep ITS error payloads intact, including HTTP 200 business errors.
    if code is not None and str(code) not in ("0", "00"):
        return None
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        return None
    meta = {}
    if code is not None:
        meta["resultCode"] = code
    if msg is not None:
        meta["resultMsg"] = msg
    return items, meta


def compact_json(data):
    """Return (compact bytes, recognized-success, item count). Fail open to raw."""
    try:
        # Strict JSON, same UTF-8 interpretation as the frontend.
        obj = json.loads(data.decode("utf-8"), parse_constant=_reject_constant)
        result = _items_and_header(obj)
        if result is None:
            return data, False, None
        items, header = result
        # Preserve alias names, nulls, order and scalar types exactly.
        # No speed coercion, filtering, deduplication, or spatial changes here.
        # Refuse exotic nested IDs/speeds: they could alter parser semantics.
        if any(isinstance(v, (dict, list))
               for item in items for k,v in item.items() if k in FIELDS):
            return data, False, None
        reduced = {"body": {"items": [
            {k: item[k] for k in FIELDS if k in item} for item in items
        ]}}
        if header:
            reduced["header"] = header
        packed = json.dumps(reduced, ensure_ascii=True, separators=(",", ":"),
                            allow_nan=False).encode("utf-8")
        return (packed if len(packed) < len(data) else data), True, len(items)
    except (ValueError, UnicodeError, TypeError, RecursionError, OverflowError):
        return data, False, None


def accepts_gzip(values):
    """A gzip coding explicitly refused (q=0) overrides wildcard."""
    weights = {}
    for value in values:
        for entry in value.split(","):
            coding, *params = entry.strip().lower().split(";")
            coding = coding.strip()
            if not coding:
                continue
            q = 1.0
            for param in params:
                name, sep, val = param.strip().partition("=")
                if name.strip() == "q":
                    try:
                        q = float(val.strip()) if sep else 0.0
                        if not 0 <= q <= 1:
                            q = 0.0
                    except ValueError:
                        q = 0.0
            # Conservative for duplicate/conflicting negotiations.
            weights[coding] = min(q, weights.get(coding, 1.0))
    return weights.get("gzip", weights.get("*", 0.0)) > 0


def optimize_payload(raw, get_type, gzip_ok):
    t0 = time.monotonic()
    compact, recognized, count = raw.data, False, None
    if (200 <= raw.status < 300 and get_type == "json"
            and raw.encoding.lower().strip() in ("", "identity")):
        compact, recognized, count = compact_json(raw.data)
    t1 = time.monotonic()
    wire, encoding = compact, raw.encoding
    if recognized and gzip_ok and len(compact) >= 256:
        compressed = gzip.compress(compact, compresslevel=3, mtime=0)
        if len(compressed) < len(compact):
            wire, encoding = compressed, "gzip"
    t2 = time.monotonic()
    return wire, encoding, {
        "recognized": recognized, "items": count,
        "original_bytes": len(raw.data), "compact_bytes": len(compact),
        "wire_bytes": len(wire), "filter_ms": (t1-t0)*1000,
        "gzip_ms": (t2-t1)*1000, "compacted": compact != raw.data,
    }


def _upstream(params, key, accept_encoding=()):
    t0 = time.monotonic()
    raw = _fetch_upstream_raw(params, key)
    wire, encoding, metrics = optimize_payload(
        raw, params["getType"], accepts_gzip(accept_encoding)
    )
    total_ms = (time.monotonic()-t0)*1000
    headers = dict(SECURITY_HEADERS)
    headers["Content-Type"] = ("application/json; charset=utf-8"
                              if metrics["compacted"] else raw.media)
    headers["Vary"] = "Accept-Encoding"
    if encoding and encoding.lower() != "identity":
        headers["Content-Encoding"] = encoding
    headers["Server-Timing"] = (
        f"its_wait;dur={raw.wait_ms:.2f}, its_read;dur={raw.read_ms:.2f}, "
        f"filter;dur={metrics['filter_ms']:.2f}, gzip;dur={metrics['gzip_ms']:.2f}, "
        f"relay;dur={total_ms:.2f}"
    )
    # These are actual byte counts at the relay boundary; no credentials,
    # upstream URLs, coordinates, response text, or user identifiers in logs.
    headers["X-DrivePick-ITS-Original-Bytes"] = str(metrics["original_bytes"])
    headers["X-DrivePick-ITS-Compact-Bytes"] = str(metrics["compact_bytes"])
    headers["X-DrivePick-ITS-Wire-Bytes"] = str(metrics["wire_bytes"])
    logging.getLogger("uvicorn.error").info(
        "ITS relay status=%d wait_ms=%.1f read_ms=%.1f filter_ms=%.1f "
        "gzip_ms=%.1f total_ms=%.1f original_bytes=%d compact_bytes=%d "
        "wire_bytes=%d json_ok=%s items=%s encoding=%s",
        raw.status, raw.wait_ms, raw.read_ms, metrics["filter_ms"],
        metrics["gzip_ms"], total_ms, metrics["original_bytes"],
        metrics["compact_bytes"], metrics["wire_bytes"], metrics["recognized"],
        metrics["items"], "gzip" if encoding.lower() == "gzip" else "other/identity",
    )
    return Response(wire, status_code=raw.status, headers=headers)


@router.get(PATH)
def its_traffic(request: Request):
    # Authenticate before doing any upstream work. No key is ever accepted
    # from a query parameter, and no per-user credential is persisted.
    actual = _configured_token()
    if actual is None:
        return error(503, "ITS 중계 토큰이 설정되지 않았어요.")
    supplied = _header(request, "x-drivepick-relay-token")
    if not _valid_secret(supplied, 32, 512) or not hmac.compare_digest(actual, supplied):
        return error(403, "ITS 중계 접근 권한이 없어요.")
    key = _header(request, "x-its-api-key")
    if not _valid_secret(key, 1, 1024):
        return error(400, "ITS 인증키 헤더를 확인해 주세요.")
    try:
        params = _query(request)
    except ValueError:
        return error(400, "ITS 조회 파라미터 및 좌표 범위를 확인해 주세요.")
    if not CAPACITY.acquire(blocking=False):
        return error(503, "ITS 중계 요청이 많아요. 잠시 후 다시 시도해 주세요.")
    try:
        return _upstream(params, key, request.headers.getlist("accept-encoding"))
    except UpstreamRedirect:
        return error(502, "ITS 상위 서버가 리디렉션을 반환했어요.")
    except TimeoutError:
        return error(504, "ITS 요청 시간이 초과됐어요.")
    except ResponseTooLarge:
        return error(502, "ITS 응답 크기가 제한을 초과했어요.")
    except (OSError, http.client.HTTPException, ValueError):
        return error(502, "ITS 연결 또는 응답에 실패했어요.")
    finally:
        CAPACITY.release()
