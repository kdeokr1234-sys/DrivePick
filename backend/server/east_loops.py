"""CSR equivalent of the existing bounded waypoint loop search."""
from time import monotonic

import numpy as np

from drivepick_loop import (MAX_CLOSURE_GAP_KM, MAX_REPEAT, MAX_ROUTES, MAX_SIMILARITY,
                            RADIUS_SCALES, RETRY_RADIUS_SCALES, SEARCH_BUDGET_SECONDS, SECTORS)


class EastLoopRouter:
    def __init__(self, engine, seed=None):
        self.engine = engine
        self.seed = seed

    supports_extended = True

    def find(self, lat, lon, minutes):
        # Existing basic request remains exactly compatible.
        return self._find_legacy(lat, lon, minutes)

    def find_extended(self, lat, lon, minutes, options, waypoint=None):
        from east_loop_options import EnhancedSearch
        return EnhancedSearch(self.engine, self.seed).find(lat, lon, minutes, options, waypoint)

    def _find_legacy(self, lat, lon, minutes):
        engine = self.engine
        origin, snap = engine.nearest_node(lat, lon)
        if snap > 500:
            raise ValueError('출발지 500m 안에 순환을 시작할 수 있는 도로가 없어요.')
        deadline = monotonic() + SEARCH_BUDGET_SECONDS
        rng = np.random.default_rng(self.seed)
        candidates = engine.candidates
        east, north = engine.x[candidates] - engine.x[origin], engine.y[candidates] - engine.y[origin]
        radii = np.hypot(east, north) / 1000
        sectors = ((np.arctan2(north, east) + np.pi) / (2 * np.pi / SECTORS)).astype(np.int8) % SECTORS
        nominal = minutes * 27 / 60 / (3.6 * 1.3)
        scale, accepted, used, legs = 1., [], set(), {}
        narrow, _, near = engine._penalties(origin, origin)
        topo = engine.topology
        for attempt, trial in enumerate(RADIUS_SCALES + RETRY_RADIUS_SCALES):
            if monotonic() >= deadline or len(accepted) >= MAX_ROUTES:
                break
            if attempt >= len(RADIUS_SCALES) and accepted:
                break
            pair = None
            for inner, outer in ((.8, 1.2), (.55, 1.35)):
                ring = (radii >= nominal * scale * trial * inner) & (radii <= nominal * scale * trial * outer)
                available = np.unique(sectors[ring]).tolist()
                pairs = [(a, b) for a in available for b in available
                         if 3 <= min(abs(a-b), SECTORS-abs(a-b)) <= 5 and tuple(sorted((a,b))) not in used]
                if pairs:
                    a, b = pairs[int(rng.integers(len(pairs)))]; used.add(tuple(sorted((a,b))))
                    pair = [int(candidates[rng.choice(np.flatnonzero(ring & (sectors == s)))]) for s in (a,b)]
                    break
            if pair is None:
                continue
            path = []
            for a, b in zip((origin, *pair), (*pair, origin)):
                key = a, b
                if key not in legs:
                    if monotonic() >= deadline:
                        path = []; break
                    try:
                        legs[key] = engine.router.path(a, b)[0]
                    except ValueError:
                        legs[key] = None
                leg = legs[key]
                if leg is None:
                    path = []; break
                for edge in leg:
                    if path and topo['sources'][path[-1]] == topo['targets'][edge] and topo['targets'][path[-1]] == topo['sources'][edge]:
                        path.pop()
                    else:
                        path.append(int(edge))
            if not path:
                continue
            path = np.asarray(path, dtype=np.int32)
            lengths = engine.lengths[path]
            length = float(lengths.sum()); duration = float(engine.seconds[path].sum()) / 60
            if duration <= 0:
                continue
            error = abs(duration - minutes)
            if error > minutes / 6:
                scale = float(np.clip(scale * (minutes / duration)**.7, .6, 1.65))
                continue
            segment_lengths = {}
            for segment, distance in zip(engine.segment[path], lengths):
                segment_lengths[int(segment)] = max(segment_lengths.get(int(segment), 0), float(distance))
            repeat = max(0., 1 - sum(segment_lengths.values()) / length)
            if repeat > MAX_REPEAT:
                continue
            rank = error / (minutes / 6) + repeat
            duplicate = []
            for old in accepted:
                shared = sum(min(distance, old[2].get(segment, 0)) for segment, distance in segment_lengths.items())
                similarity = shared / min(sum(segment_lengths.values()), sum(old[2].values()))
                if similarity >= MAX_SIMILARITY:
                    duplicate.append(old)
            if any(old[0] <= rank for old in duplicate):
                continue
            route = engine._card(path, '최단', (length, duration * 60), origin, origin, near, True)
            coords = route['coords']
            gap = np.hypot((coords[0][0]-coords[-1][0])*111, (coords[0][1]-coords[-1][1])*88.2)
            if gap > MAX_CLOSURE_GAP_KM:
                continue
            coords[-1] = coords[0].copy()
            route['repeated_road_pct'] = round(repeat * 100, 1)
            accepted = [old for old in accepted if all(old is not d for d in duplicate)]
            accepted.append((rank, route, segment_lengths))
        return [item[1] for item in sorted(accepted, key=lambda item: item[0])]
