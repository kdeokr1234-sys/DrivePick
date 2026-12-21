"""DrivePick RF integration. Reads the shared DB; never creates or changes tables."""
from __future__ import annotations
import hashlib
import json
import math
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from threading import RLock

FEATURES = ('green_score', 'water_score', 'curve_score', 'straight_score',
            'calm_score', 'tree_score', 'culture_score')
ENGINE_KEYS = ('green', 'water', 'curve', 'straight', 'smooth', 'tree', 'culture')
MIN_RATINGS = 20
MIN_ROUTES = 8
HERE = Path(__file__).resolve().parent
MODEL_DIR = HERE / 'saved_models' / 'integrated_v1'
_LOCK = RLock()


def _vector(values):
    try:
        if any(isinstance(v, bool) for v in values):
            return None
        x = [float(v) for v in values]
        return x if len(x) == 7 and all(math.isfinite(v) and 0 <= v <= 1 for v in x) else None
    except (ValueError, TypeError, OverflowError):
        return None


def training_rows(db_path, user_id):
    path = Path(db_path).resolve()
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(f'''SELECT a.route_id, a.stars, {', '.join('r.' + f for f in FEATURES)}
            FROM ratings a JOIN routes r ON a.route_id = r.route_id
            WHERE a.user_id = ? ORDER BY a.route_id''', (user_id,)).fetchall()
    return [{'route_id': r['route_id'], 'stars': r['stars'], 'x': x}
            for r in rows if r['stars'] in (1, 2, 3, 4, 5)
            and (x := _vector([r[f] for f in FEATURES])) is not None]


def _atomic_dump(bundle, path):
    import joblib
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.joblib', delete=False) as f:
        tmp = Path(f.name)
    try:
        joblib.dump(bundle, tmp)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def train_or_load(db_path, user_id, model_dir=MODEL_DIR):
    if type(user_id) is not int or user_id <= 0:
        raise ValueError('검증된 정수 user_id가 필요합니다.')
    with _LOCK:
        rows = training_rows(db_path, user_id)
        status = {'rating_count': len(rows), 'unique_routes': len({r['route_id'] for r in rows}),
                  'different_ratings': len({r['stars'] for r in rows})}
        status['ml_ready'] = (status['rating_count'] >= MIN_RATINGS and
                              status['unique_routes'] >= MIN_ROUTES and status['different_ratings'] >= 2)
        if not status['ml_ready']:
            return None, status
        import joblib
        import sklearn
        from sklearn.ensemble import RandomForestRegressor
        from sklearn.model_selection import GroupShuffleSplit
        from sklearn.metrics import mean_absolute_error
        signature = hashlib.sha256(json.dumps([str(Path(db_path).resolve()), list(FEATURES), sklearn.__version__, rows], sort_keys=True).encode()).hexdigest()
        path = Path(model_dir) / f'user_{user_id}.joblib'
        if path.exists():
            try:
                bundle = joblib.load(path)  # Only locally generated, trusted files.
                if bundle['signature'] == signature:
                    return bundle['model'], {**status, 'model_state': 'cached', 'validation': bundle['validation']}
            except Exception:
                pass  # Invalid cache: rebuild from DB.
        X = [r['x'] for r in rows]
        y = [r['stars'] for r in rows]
        groups = [r['route_id'] for r in rows]
        def make_model():
            return RandomForestRegressor(n_estimators=120, min_samples_leaf=2, random_state=42)
        train, test = next(GroupShuffleSplit(n_splits=1, test_size=.25, random_state=42).split(X, y, groups))
        validation = None
        if len({y[i] for i in train}) >= 2:
            trial = make_model().fit([X[i] for i in train], [y[i] for i in train])
            actual = [y[i] for i in test]
            mean = sum(y[i] for i in train) / len(train)
            validation = {'mae': float(mean_absolute_error(actual, trial.predict([X[i] for i in test]))),
                          'baseline_mae': float(mean_absolute_error(actual, [mean] * len(test)))}
        model = make_model().fit(X, y)
        _atomic_dump({'signature': signature, 'model': model, 'validation': validation}, path)
        return model, {**status, 'model_state': 'retrained', 'validation': validation}


def predict_routes(db_path, user_id, cards, model_dir=MODEL_DIR):
    """Return copied cards with estimatedStars, and status. Keep original order.
    Each card must carry scores with the seven ENGINE_KEYS. Missing scores -> None.
    The caller preserves its existing recommendation when RF is unavailable.
    """
    results = [{**card, 'estimatedStars': None} for card in cards]
    if user_id is None:
        return results, {'ml_ready': False, 'reason': 'guest'}
    model, status = train_or_load(db_path, user_id, model_dir)
    if model is not None:
        for card in results:
            scores = card.get('scores')
            if isinstance(scores, dict):
                x = _vector([scores.get(k) for k in ENGINE_KEYS])
                if x is not None:
                    card['estimatedStars'] = round(float(model.predict([x])[0]), 2)
    return results, status
