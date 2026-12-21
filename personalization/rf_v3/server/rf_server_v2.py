"""Train from the existing authenticated ratings, using server-side route snapshots."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
import hashlib
import math
import pandas as pd
from drivepick_rf_v2 import FEATURES, prepare_features
from rf_trainer_v2 import get_or_schedule, MIN_VALIDATION_GROUPS
from rf_feedback_v2 import MIN_RATINGS, MIN_ROUTES


def valid_features(value):
    if not isinstance(value, dict) or set(value) != set(FEATURES):
        return False
    try:
        if any(v is not None and (type(v) not in (int, float) or not 0 <= v <= 1) for v in value.values()):
            return False
        return abs(value['seoul_ratio'] + value['gg_east_ratio'] - 1) < 1e-6 and any(value[k] is not None for k in FEATURES[2:])
    except (TypeError, ValueError):
        return False


RF_FEATURE_SCHEMA = "east_rf19_v1"


def training_rows(db_path, uid):
    """Only compatible, versioned server-side snapshots; old ratings are not deleted."""
    with closing(sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
        rows = db.execute('''SELECT r.route_id, a.stars, r.card_json, r.coords_json,
            s.start_lat,s.start_lng,s.end_lat,s.end_lng,s.mode
            FROM ratings a JOIN routes r ON r.route_id=a.route_id
            JOIN search_requests s ON s.request_id=r.request_id
            WHERE a.user_id=? ORDER BY a.rated_at DESC, r.route_id DESC''', (uid,)).fetchall()
    out, seen = [], set()
    for rid, stars, card, coords, *trip in rows:
        try:
            if type(stars) is not int or stars not in range(1, 6):
                continue
            snapshot = json.loads(card)
            if snapshot.get('rfFeatureSchema') != RF_FEATURE_SCHEMA:
                continue
            f = snapshot.get('rfFeatures')
            if not valid_features(f):
                continue
            # Repeated searches of the same geometry do not inflate readiness.
            points = tuple(tuple(round(float(v), 5) for v in p) for p in json.loads(coords))
            if len(points) < 2 or any(len(p) != 2 or not all(math.isfinite(v) for v in p) for p in points) or min(points, points[::-1]) in seen:
                continue
            seen.add(min(points, points[::-1]))
            group = [round(v, 3) if isinstance(v, (int,float)) else v for v in trip]
            if group[-1] == 'destination' and all(isinstance(v, (int,float)) for v in group[:4]):
                a, b = tuple(group[:2]), tuple(group[2:4])
                group = ['destination', *sorted((a, b))]
            out.append(dict(route_id=str(rid), stars=stars, trip_group=json.dumps(group), features=f))
        except (ValueError, TypeError, AttributeError, OverflowError):
            continue
    return sorted(out, key=lambda r: r['route_id'])


def get_model(db_path, uid):
    if type(uid) is not int or uid <= 0:
        return None, {"ml_ready": False, "reason": "guest"}
    rows = training_rows(db_path, uid)
    cache = Path(db_path).resolve().parent / 'saved_models' / 'east_rf19_v1' / hashlib.sha256(str(Path(db_path).resolve()).encode()).hexdigest()[:16]
    return get_or_schedule(uid, rows=rows, db_path=db_path, model_dir=cache)


def public_status(status, applied=False):
    """No user IDs, model paths or raw ratings leave the server."""
    count = status.get("rating_count", 0)
    groups = status.get("trip_groups", 0)
    return {
        "mlReady": bool(status.get("ml_ready")),
        "validationPassed": bool(status.get("validation_passed")),
        "recommendationApplied": bool(applied),
        "ratingCount": count,
        "ratingsRequired": MIN_RATINGS,
        "ratingsRemaining": max(0, MIN_RATINGS - count),
        "uniqueRoutes": status.get("unique_routes", 0),
        "uniqueRoutesRequired": MIN_ROUTES,
        "differentRatings": status.get("different_ratings", 0),
        "differentRatingsRequired": 2,
        "tripGroups": groups,
        "trainingGroupsRequired": 2,
        "validationGroupsRequired": MIN_VALIDATION_GROUPS,
        "validationGroupsRemaining": max(0, MIN_VALIDATION_GROUPS - groups),
        "modelState": status.get("model_state", "not_ready"),
        "cacheSource": status.get("cache_source"),
        "reason": status.get("reason", "insufficient_feedback"),
        "validation": status.get("validation"),
    }


def predict_v2(db_path, uid, cards):
    result = [{**c, 'estimatedStars': None} for c in cards]
    model, status = get_model(db_path, uid)
    if not cards or not all(c.get('rfFeatureSchema') == RF_FEATURE_SCHEMA and valid_features(c.get('rfFeatures')) for c in cards):
        return result, {**status, "reason": "candidate_features_unavailable"}
    if model is not None and status.get("validation_passed"):
        X = prepare_features(pd.DataFrame([c['rfFeatures'] for c in cards]))
        for c, star in zip(result, model.predict(X)):
            c['estimatedStars'] = round(float(max(1,min(5,star))), 2)
    return result, status
