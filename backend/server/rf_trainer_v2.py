
from pathlib import Path
from threading import RLock
from contextlib import contextmanager
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from time import monotonic
import logging

import hashlib
import json
import tempfile
import joblib
import sklearn
import pandas as pd
import numpy as np

from sklearn.model_selection import GroupKFold
from sklearn.metrics import mean_absolute_error

from drivepick_rf_v2 import (
    FEATURES,
    create_model,
    prepare_features
)

from rf_feedback_v2 import (
    DB_PATH,
    init_db,
    training_rows,
    MIN_RATINGS,
    MIN_ROUTES
)

BASE = Path(__file__).resolve().parent
MODEL_DIR = BASE / "saved_models" / "integrated_v3"
MIN_VALIDATION_GROUPS = 4
MIN_MAE_GAIN = 0.05

# Only small cache/queue bookkeeping uses this lock. Training and disk I/O do not.
_STATE_LOCK = RLock()
_MEMORY = OrderedDict()
_KEY_LOCKS = {}
_INFLIGHT = {}
_FAILED = OrderedDict()
MEMORY_LIMIT = 16
MAX_PENDING = 8  # includes running jobs, per server process
WORKERS = 2
RETRY_SECONDS = 5
_POOL = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="drivepick-rf")
LOG = logging.getLogger(__name__)


@contextmanager
def _key_lock(path):
    """Serialize one account/model file, not every account's RF training."""
    with _STATE_LOCK:
        lock, count = _KEY_LOCKS.get(path, (RLock(), 0))
        _KEY_LOCKS[path] = (lock, count + 1)
    try:
        with lock:
            yield
    finally:
        with _STATE_LOCK:
            _, count = _KEY_LOCKS[path]
            if count == 1:
                del _KEY_LOCKS[path]
            else:
                _KEY_LOCKS[path] = (lock, count - 1)


def _remember(path, bundle):
    with _STATE_LOCK:
        _MEMORY[path] = bundle
        _MEMORY.move_to_end(path)
        while len(_MEMORY) > MEMORY_LIMIT:
            _MEMORY.popitem(last=False)


def _memory_hit(path, signature):
    with _STATE_LOCK:
        bundle = _MEMORY.get(path)
        if bundle is not None and bundle["signature"] == signature:
            _MEMORY.move_to_end(path)
            return bundle
    return None


def clear_memory_cache():
    """Test/maintenance helper: does not remove disk models or ratings."""
    with _STATE_LOCK:
        _MEMORY.clear()



def atomic_dump(bundle, path):

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with tempfile.NamedTemporaryFile(
        dir=path.parent,
        suffix=".joblib",
        delete=False
    ) as f:
        tmp = Path(f.name)

    try:
        joblib.dump(bundle, tmp)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def assess_validation(X, y, groups):
    """Grouped out-of-fold evaluation. All folds must be usable."""
    groups = np.asarray(groups)
    count = len(set(groups))
    if count < MIN_VALIDATION_GROUPS:
        return None
    splitter = GroupKFold(n_splits=min(5, count))
    actual, predicted, mean_pred, median_pred = [], [], [], []
    group_errors = []
    for train, test in splitter.split(X, y, groups):
        if len(set(y[train])) < 2:
            return None
        trial = create_model().fit(X.iloc[train], y[train])
        preds = trial.predict(X.iloc[test])
        actual.extend(y[test])
        predicted.extend(preds)
        mean_pred.extend([float(y[train].mean())] * len(test))
        median_pred.extend([float(np.median(y[train]))] * len(test))
        for group in set(groups[test]):
            mask = groups[test] == group
            group_errors.append(float(mean_absolute_error(y[test][mask], preds[mask])))
    mae = float(mean_absolute_error(actual, predicted))
    mean_mae = float(mean_absolute_error(actual, mean_pred))
    median_mae = float(mean_absolute_error(actual, median_pred))
    return {
        "mae": mae, "baseline_mae": mean_mae, "median_baseline_mae": median_mae,
        "evaluated_count": len(actual), "group_count": count,
        "fold_count": min(5, count), "group_overlap": 0,
        "worst_group_mae": max(group_errors),
        "passed": bool(mae + MIN_MAE_GAIN <= min(mean_mae, median_mae)),
    }


def validation_status(status, validation):
    status["validation"] = validation
    status["validation_passed"] = bool(validation and validation.get("passed"))
    status["reason"] = ("validated" if status["validation_passed"] else
                        "validation_insufficient" if validation is None else
                        "validation_below_baseline")
    return status


def _prepare(user_id, rows, db_path, model_dir):
    if type(user_id) is not int or user_id <= 0:
        raise ValueError("Invalid user_id")
    if rows is None:
        rows = training_rows(user_id)
    status = {
        "rating_count": len(rows),
        "unique_routes": len({r["route_id"] for r in rows}),
        "different_ratings": len({r["stars"] for r in rows}),
        "trip_groups": len({r["trip_group"] for r in rows}),
    }
    status["ml_ready"] = (
        status["rating_count"] >= MIN_RATINGS
        and status["unique_routes"] >= MIN_ROUTES
        and status["different_ratings"] >= 2
        and status["trip_groups"] >= 2
    )
    if not status["ml_ready"]:
        status.update(model_state="not_ready", validation_passed=False,
                      reason="insufficient_feedback")
        return rows, status, None, None
    # Preserve the original signature so matching validated disk models remain valid.
    signature = hashlib.sha256(json.dumps([
        str(Path(db_path or DB_PATH).resolve()),
        FEATURES, sklearn.__version__,
        create_model().get_params()["rf"].get_params(),
        ["v3_group_kfold_keep_empty", MIN_VALIDATION_GROUPS, MIN_MAE_GAIN],
        rows,
    ], sort_keys=True).encode()).hexdigest()
    path = (Path(model_dir or MODEL_DIR) / f"user_{user_id}.joblib").resolve()
    return rows, status, path, signature


def _result(bundle, status, state, source):
    status = {**status, "model_state": state, "cache_source": source}
    validation_status(status, deepcopy(bundle["validation"]))
    return bundle["model"], status


def _fit_or_load(rows, status, path, signature):
    with _key_lock(path):
        bundle = _memory_hit(path, signature)
        if bundle is not None:
            return _result(bundle, status, "cached", "memory")
        if path.exists():
            try:
                bundle = joblib.load(path)  # trusted, server-owned file only
                if bundle["signature"] == signature:
                    # Access expected fields before caching a possibly malformed file.
                    result = _result(bundle, status, "cached", "disk")
                    _remember(path, bundle)
                    return result
            except Exception:
                pass
        X = prepare_features(pd.DataFrame([r["features"] for r in rows]))
        y = np.array([r["stars"] for r in rows])
        groups = [r["trip_group"] for r in rows]
        validation = assess_validation(X, y, groups)
        model = create_model()
        model.fit(X, y)
        bundle = {"signature": signature, "model": model, "validation": validation}
        atomic_dump(bundle, path)
        _remember(path, bundle)
        return _result(bundle, status, "retrained", "trained")


def train_or_load(user_id, *, rows=None, db_path=None, model_dir=None):
    """Synchronous CLI/evaluation helper. The HTTP API uses get_or_schedule."""
    rows, status, path, signature = _prepare(user_id, rows, db_path, model_dir)
    if path is None:
        return None, status
    return _fit_or_load(rows, status, path, signature)


def _pending(status, state, reason):
    return None, {**status, "model_state": state, "validation_passed": False,
                  "reason": reason}


def _worker(rows, status, path, signature):
    try:
        _fit_or_load(rows, status, path, signature)
        with _STATE_LOCK:
            _FAILED.pop(path, None)
    except Exception:
        LOG.exception("RF background model unavailable")
        with _STATE_LOCK:
            _FAILED[path] = (signature, monotonic())
            _FAILED.move_to_end(path)
            while len(_FAILED) > MEMORY_LIMIT:
                _FAILED.popitem(last=False)
    finally:
        with _STATE_LOCK:
            _INFLIGHT.pop(path, None)


def get_or_schedule(user_id, *, rows=None, db_path=None, model_dir=None):
    """Return only a matching, validated snapshot; queue cold loads/training.

    No stale model is used after feedback changes. At most one job for a given
    model file is queued/running. A changed snapshot is eligible on the next
    request after that job finishes. No unbounded queue or model cache.
    """
    rows, status, path, signature = _prepare(user_id, rows, db_path, model_dir)
    if path is None:
        return None, status
    with _STATE_LOCK:
        bundle = _memory_hit(path, signature)
        if bundle is not None:
            return _result(bundle, status, "cached", "memory")
        if path in _INFLIGHT:
            return _pending(status, "training", "training_pending")
        failure = _FAILED.get(path)
        if failure and failure[0] == signature and monotonic() - failure[1] < RETRY_SECONDS:
            return _pending(status, "failed", "training_failed")
        if len(_INFLIGHT) >= MAX_PENDING:
            return _pending(status, "busy", "training_busy")
        _INFLIGHT[path] = signature
        try:
            _POOL.submit(_worker, deepcopy(rows), dict(status), path, signature)
        except Exception:
            _INFLIGHT.pop(path, None)
            LOG.exception("RF background queue unavailable")
            return _pending(status, "failed", "training_failed")
    return _pending(status, "training", "training_pending")


def predict_routes(user_id, candidates):

    result = candidates.copy()

    result["estimated_stars"] = np.nan

    model, status = train_or_load(user_id)

    if model is not None and status.get("validation_passed"):

        X = prepare_features(result)

        result["estimated_stars"] = np.clip(
            model.predict(X),
            1,
            5
        ).round(3)

    return result, status


if __name__ == "__main__":

    init_db()

    df = pd.read_csv(
        BASE / "route_features_v2.csv"
    )

    result, status = predict_routes(1, df)

    print("=== RF V2 Personalization ===")

    print("\nUser status:")
    print(status)

    print("\nRoute predictions:")

    print(
        result[
            ["preset", "estimated_stars"]
        ].to_string(index=False)
    )
