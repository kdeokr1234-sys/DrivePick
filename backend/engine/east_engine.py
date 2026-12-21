"""Seoul/eastern Gyeonggi test engine. Does not connect to a server or a DB.

Native CSR topology retains parallel road segments and expands restricted
intersections by incoming directed segment, including adjacent restricted intersections.
"""
from collections import defaultdict
from pathlib import Path
from time import perf_counter

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from native import NativeSearch
from rf_east_features import RegionalFeatures, available_optional_columns, SCHEMA as RF_FEATURE_SCHEMA
import logging

_RF_LOG = logging.getLogger(__name__)


PREFERENCES = ('curve', 'straight', 'forest', 'water', 'leisure', 'quiet')
SEARCH_FEATURES = (*PREFERENCES, 'culture')
PRESETS = {'최단': None, '곡선길': 'curve', '직선길': 'straight', '숲길': 'forest',
           '수변길': 'water', '여유길': 'leisure', '조용한길': 'quiet', '나들이': 'culture'}
RF_COLUMNS = {'green': 'green_s', 'water': 'water_s', 'curve': 'curve_s',
              'straight': 'straight_s', 'smooth': 'smooth_s', 'tree': 'tree_s', 'culture': 'culture_s'}
DEFAULT_DATA = Path(__file__).resolve().parents[1] / "data" / "east"
MAX_DETOUR = 0.30
MAX_TIME_INCREASE = 0.50
ACCESS_RADIUS_M = 1000


def direction_flags(oneway, highway, junction):
    """Keep the existing explicit reverse/one-way and implicit ramp rules."""
    tag = '' if pd.isna(oneway) else str(oneway).strip().lower()
    reverse = tag == '-1'
    implicit = tag in ('', 'nan', 'none', '<na>') and (
        highway in ('motorway', 'motorway_link', 'trunk_link') or junction in ('roundabout', 'circular'))
    return reverse, reverse or tag in ('yes', 'true', '1') or implicit


class TurnRules:
    def __init__(self, restrictions):
        self.no, self.only = defaultdict(list), defaultdict(list)
        for row in restrictions.itertuples(index=False):
            key = int(row.from_way), int(row.via_node)
            rule = row.kind, int(row.to_way)
            if row.kind.startswith('no_'):
                self.no[key].append(rule)
            elif row.kind.startswith('only_'):
                self.only[key].append(rule)
            else:
                raise ValueError(f'Unsupported turn restriction: {row.kind}')

    def allows(self, incoming, via, outgoing, previous, following):
        key = incoming, via

        def matches(rule):
            kind, to = rule
            if to != outgoing:
                return False
            # A same-way U-turn relation forbids reversing to the previous node,
            # not continuing along that way through the intersection.
            return not (kind in ('no_u_turn', 'only_u_turn') and incoming == to and previous != following)

        return not any(map(matches, self.no.get(key, ()))) and (
            key not in self.only or any(map(matches, self.only[key])))


def aggregate_rf(values, lengths):
    """Strict complete-route RF scores; partial observed means are labeled separately."""
    scores, coverage, observed = {}, {}, {}
    total = float(lengths.sum())
    for i, key in enumerate(RF_COLUMNS):
        feature = values[i]
        valid = np.isfinite(feature) & (feature >= 0) & (feature <= 1)
        valid_length = float(lengths[valid].sum())
        coverage[key] = valid_length / total
        observed[key] = float(feature[valid] @ lengths[valid] / valid_length) if valid_length else None
        scores[key] = observed[key] if valid.all() else None
    return scores, coverage, observed


def build_topology(node_ids, segments, restrictions):
    """Return state graph arcs with their original segment/direction IDs."""
    lookup = {int(node): i for i, node in enumerate(node_ids)}
    directed_src, directed_dst, segment_ids, reverse_flags = [], [], [], []
    directions = []
    for i, row in enumerate(segments[['u', 'v', 'oneway', 'highway', 'junction']].itertuples(index=False)):
        u, v = lookup[int(row.u)], lookup[int(row.v)]
        reverse, one = direction_flags(row.oneway, row.highway, row.junction)
        directions.append((reverse, one))
        if reverse:
            directed_src.append(v); directed_dst.append(u); segment_ids.append(i); reverse_flags.append(True)
        else:
            directed_src.append(u); directed_dst.append(v); segment_ids.append(i); reverse_flags.append(False)
            if not one:
                directed_src.append(v); directed_dst.append(u); segment_ids.append(i); reverse_flags.append(True)
    ds = np.asarray(directed_src, dtype=np.int32)
    dt = np.asarray(directed_dst, dtype=np.int32)
    segment_ids = np.asarray(segment_ids, dtype=np.int32)
    reverse_flags = np.asarray(reverse_flags, dtype=bool)
    ways = segments['id'].to_numpy(dtype=np.int64)[segment_ids]
    rules = TurnRules(restrictions)
    via = {lookup[v] for _, v in (*rules.no, *rules.only) if v in lookup}
    incoming, outgoing = defaultdict(list), defaultdict(list)
    for i in np.flatnonzero(np.isin(dt, list(via))):
        incoming[int(dt[i])].append(int(i))
    for i in np.flatnonzero(np.isin(ds, list(via))):
        outgoing[int(ds[i])].append(int(i))
    states = {}
    state_real = list(range(len(node_ids)))
    for v in sorted(via):
        for incoming_arc in incoming[v]:
            states[v, incoming_arc] = len(state_real)
            state_real.append(v)

    def target(i):
        return states[int(dt[i]), int(i)] if int(dt[i]) in via else int(dt[i])

    source_states, target_states, directed_ids = [], [], []
    for i in np.flatnonzero(~np.isin(ds, list(via))):
        source_states.append(int(ds[i])); target_states.append(target(i)); directed_ids.append(int(i))
    blocked = allowed = 0
    for (v, incoming_arc), state in states.items():
        real_id = int(node_ids[v])
        incoming_way = int(ways[incoming_arc])
        for i in outgoing[v]:
            outgoing_way = int(ways[i])
            valid = rules.allows(incoming_way, real_id, outgoing_way, int(ds[incoming_arc]), int(dt[i]))
            if valid:
                source_states.append(state); target_states.append(target(i)); directed_ids.append(i)
                allowed += 1
            else:
                blocked += 1
    directed_ids = np.asarray(directed_ids, dtype=np.int32)
    active = unresolved = 0
    for r in restrictions.itertuples(index=False):
        v = lookup.get(int(r.via_node))
        ins = {int(ways[i]) for i in incoming.get(v, [])}
        outs = {int(ways[i]) for i in outgoing.get(v, [])}
        if int(r.from_way) in ins and int(r.to_way) in outs:
            active += 1
        else:
            unresolved += 1
    return {
        'sources': np.asarray(source_states, dtype=np.int32),
        'targets': np.asarray(target_states, dtype=np.int32),
        'segment': segment_ids[directed_ids], 'reverse': reverse_flags[directed_ids],
        'physical_source': ds[directed_ids], 'physical_target': dt[directed_ids],
        'state_real': np.asarray(state_real, dtype=np.int32), 'via': via,
        'rules': rules, 'directions': directions,
        'restriction_summary': {'rows': len(restrictions), 'active_rows': active,
                                'unresolved_rows': unresolved, 'restricted_nodes': len(via),
                                'incoming_arc_states': len(states), 'blocked_transitions': blocked,
                                'allowed_transitions': allowed},
    }


class EastEngine:
    def __init__(self, data_dir=DEFAULT_DATA):
        start = perf_counter()
        self.data_dir = Path(data_dir).resolve()
        columns = ['id', 'u', 'v', 'oneway', 'highway', 'junction', 'length', 'road_name', 'region',
                   'is_expwy', 'is_tunnel', 'speed_est', 'narrow_lv', 'alley_stress',
                   *('pref_' + key for key in PREFERENCES), *RF_COLUMNS.values()]
        segment_file = self.data_dir / 'total_segments.gpkg'
        columns += available_optional_columns(segment_file, gpd.read_file)
        self.segments = gpd.read_file(segment_file, columns=columns)
        try:
            self.regional_rf = RegionalFeatures(self.segments)
        except Exception:
            _RF_LOG.exception("Regional RF initialization failed; routing remains available")
            self.regional_rf = None
        if self.segments.crs.to_epsg() != 5186:
            self.segments = self.segments.to_crs(5186)
        self.nodes = gpd.read_file(self.data_dir / 'total_nodes.gpkg', columns=['id', 'lat', 'lon'], ignore_geometry=True)
        self.node_ids = self.nodes['id'].to_numpy(dtype=np.int64)
        if len(set(self.node_ids)) != len(self.node_ids):
            raise ValueError('Node IDs must be unique')
        self.project = Transformer.from_crs(4326, 5186, always_xy=True)
        self.unproject = Transformer.from_crs(5186, 4326, always_xy=True)
        self.x, self.y = self.project.transform(self.nodes['lon'].to_numpy(), self.nodes['lat'].to_numpy())
        self.restrictions = pd.read_csv(self.data_dir / 'total_restrictions.csv')
        self.topology = build_topology(self.node_ids, self.segments, self.restrictions)
        topo = self.topology
        self.segment = topo['segment']
        self.ways = self.segments['id'].to_numpy(dtype=np.int64)
        self.geometry = self.segments.geometry.to_numpy()
        self.lengths = self.segments['length'].to_numpy(dtype=float)[self.segment]
        self.seconds = self.lengths / (self.segments['speed_est'].to_numpy(dtype=float)[self.segment] / 3.6)
        self.preferences = self.segments[['pref_' + key for key in PREFERENCES]].to_numpy(dtype=float).T
        if not (np.isfinite(self.preferences).all() and ((self.preferences >= 0) & (self.preferences <= 1)).all()):
            raise ValueError('Preference columns must contain finite scores in [0,1]; no zero filling is performed')
        self.rf = self.segments[list(RF_COLUMNS.values())].to_numpy(dtype=float).T
        culture = self.rf[list(RF_COLUMNS).index('culture')]
        self.culture = np.where(np.isfinite(culture) & (culture >= 0) & (culture <= 1), culture, np.nan)
        self.router = NativeSearch(len(topo['state_real']), topo['sources'], topo['targets'],
                                   self.lengths, self.seconds, np.vstack((self.preferences, self.culture))[:, self.segment])
        straight=np.hypot(self.x[topo['physical_source']]-self.x[topo['physical_target']],
                          self.y[topo['physical_source']]-self.y[topo['physical_target']])
        self.metric_bound=min(1.,float((self.lengths[straight>0]/straight[straight>0]).min()))*.999999
        self.router.set_positions(self.x[topo['state_real']],self.y[topo['state_real']],self.metric_bound)
        graph = csr_matrix((np.ones(len(self.segment), dtype=np.int8),
                            (topo['sources'], topo['targets'])), shape=(self.router.n, self.router.n))
        _, labels = connected_components(graph, directed=True, connection='strong')
        largest = np.bincount(labels).argmax()
        n = len(self.node_ids)
        on_local_road = ~(self.segments['is_expwy'].astype(bool).to_numpy() | self.segments['is_tunnel'].astype(bool).to_numpy())
        local_arc = on_local_road[self.segment]
        eligible = np.zeros(n, dtype=bool)
        eligible[topo['physical_source'][local_arc]] = True
        eligible[topo['physical_target'][local_arc]] = True
        eligible[list(topo['via'])] = False
        eligible &= labels[:n] == largest
        self.candidates = np.flatnonzero(eligible)
        self.tree = cKDTree(np.c_[self.x[self.candidates], self.y[self.candidates]])
        levels = self.segments['narrow_lv'].to_numpy(dtype=float)
        alleys = self.segments['alley_stress'].to_numpy(dtype=float)
        if not np.isin(levels, [0, 1, 2]).all() or not np.isin(alleys, [0, 1, 2]).all():
            raise ValueError('Missing or unsupported narrow/alley classifications')
        self.narrow_segment_penalty = np.choose(levels.astype(int), [0., .5, 10.]) + np.choose(alleys.astype(int), [0., .25, 2.])
        self.levels, self.alleys = levels, alleys
        self.road_names = self.segments['road_name'].fillna('(이름없음)').to_numpy()
        self.load_seconds = perf_counter() - start
        self.stats = {**topo['restriction_summary'], 'segments': len(self.segments), 'real_nodes': n,
                      'states': self.router.n, 'arcs': len(self.segment), 'snap_candidates': len(self.candidates),
                      'geographic_lower_bound':self.metric_bound,
                      'load_seconds': round(self.load_seconds, 3)}

    def nearest_node(self, lat, lon):
        if not np.isfinite([lat, lon]).all() or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ValueError('Invalid latitude/longitude')
        x, y = self.project.transform(lon, lat)
        distance, index = self.tree.query([x, y])
        if distance > 1000:
            raise ValueError('No eligible road within 1 km of the supplied coordinate')
        return int(self.candidates[index]), float(distance)

    def _penalties(self, source, target):
        physical = self.topology['physical_source']
        x, y = self.x[physical], self.y[physical]
        near = ((x - self.x[source])**2 + (y - self.y[source])**2 <= ACCESS_RADIUS_M**2)
        near |= ((x - self.x[target])**2 + (y - self.y[target])**2 <= ACCESS_RADIUS_M**2)
        narrow = self.narrow_segment_penalty[self.segment].copy()
        narrow[near] = 0
        return narrow, narrow / 10, near

    def validate_path(self, path, source, target):
        topo = self.topology
        if not len(path):
            raise ValueError('Empty route')
        assert topo['sources'][path[0]] == source and topo['targets'][path[-1]] == target
        assert np.array_equal(topo['targets'][path[:-1]], topo['sources'][path[1:]])
        turns = 0
        for edge, following in zip(path, path[1:]):
            si, sj = self.segment[edge], self.segment[following]
            via = int(self.node_ids[topo['physical_target'][edge]])
            incoming, outgoing = int(self.ways[si]), int(self.ways[sj])
            if not topo['rules'].allows(incoming, via, outgoing, int(topo['physical_source'][edge]),
                                        int(topo['physical_target'][following])):
                turns += 1
        oneway = 0
        for edge in path:
            reverse, one = topo['directions'][self.segment[edge]]
            if one and bool(topo['reverse'][edge]) != reverse:
                oneway += 1
        if turns or oneway:
            raise AssertionError(f'Invalid legal route: {turns} turns, {oneway} one-way violations')
        return {'turn_violations': turns, 'oneway_violations': oneway}

    def _card(self, path, preset, baseline, source, target, near, geometry):
        lengths = self.lengths[path]
        total = float(lengths.sum())
        seconds = float(self.seconds[path].sum())
        segments = self.segment[path]
        preferences = dict(zip(PREFERENCES, (self.preferences[:, segments] @ lengths / total).tolist()))
        scores, coverage, observed = aggregate_rf(self.rf[:, segments], lengths)
        levels = self.levels[segments]
        alleys = self.alleys[segments]
        card = {
            'id': 'shortest' if preset == '최단' else PRESETS[preset], 'name': preset,
            'distance_km': total / 1000, 'duration_min': seconds / 60,
            'detour_pct': (total / baseline[0] - 1) * 100,
            'time_increase_pct': (seconds / baseline[1] - 1) * 100,
            'preference_scores': preferences, 'scores': scores, 'score_coverage': coverage,
            'observed_scores': observed, 'rf_ready': all(value is not None for value in scores.values()),
            'narrow_metres': {str(level): float(lengths[levels == level].sum()) for level in (1, 2)},
            'narrow_metres_outside_access': {str(level): float(lengths[(levels == level) & ~near[path]].sum()) for level in (1, 2)},
            'alley_metres_outside_access': float(lengths[(alleys > 0) & ~near[path]].sum()),
            'isMock': False, 'segment_count': len(path),
            'segment_indices': segments.tolist(), 'reversed': self.topology['reverse'][path].tolist(),
            **self.validate_path(path, source, target),
        }
        # Additional metadata only: the selected path and ranking are unchanged.
        if self.regional_rf is not None:
            try:
                rf_features = self.regional_rf.extract(segments, lengths)
                if rf_features is not None:
                    card['rfFeatures'] = rf_features
                    card['rfFeatureSchema'] = RF_FEATURE_SCHEMA
            except Exception:
                _RF_LOG.exception("Regional RF features unavailable for candidate")
        roads = []
        for name, length in zip(self.road_names[segments], lengths):
            if roads and roads[-1]['name'] == name:
                roads[-1]['km'] += float(length) / 1000
            else:
                roads.append({'name': str(name) or '(이름없음)', 'km': float(length) / 1000})
        card['roads'] = roads
        if geometry:
            coordinates = []
            for segment, reverse in zip(segments, self.topology['reverse'][path]):
                points = list(self.geometry[segment].coords)
                if reverse:
                    points.reverse()
                if coordinates:
                    gap = np.hypot(coordinates[-1][0] - points[0][0], coordinates[-1][1] - points[0][1])
                    if gap > 2:
                        raise ValueError(f'Road geometry discontinuity: {gap:.2f} metres')
                    points = points[1:]
                coordinates.extend(points)
            lon, lat = self.unproject.transform(*np.asarray(coordinates).T)
            card['coords'] = np.c_[lat, lon].tolist()
        return card

    def find_routes(self, lat1, lon1, lat2, lon2, presets=None, *, geometry=True, iterations=6):
        start = perf_counter()
        source, snap_start = self.nearest_node(lat1, lon1)
        target, snap_end = self.nearest_node(lat2, lon2)
        if source == target:
            raise ValueError('Departure and destination snap to the same road node')
        presets = list(PRESETS) if presets is None else list(presets)
        if any(preset not in PRESETS for preset in presets):
            raise ValueError('Unknown route preset')
        narrow, relative, near = self._penalties(source, target)
        raw, visits = self.router.path(source, target)
        baseline = float(self.lengths[raw].sum()), float(self.seconds[raw].sum())
        calls = 1
        selected, details = {}, {}
        safe_cache = None

        def feasible(path):
            return (self.lengths[path].sum() <= baseline[0] * (1 + MAX_DETOUR) + 1e-6 and
                    self.seconds[path].sum() <= baseline[1] * (1 + MAX_TIME_INCREASE) + 1e-6)

        for preset in presets:
            feature = PRESETS[preset]
            if feature is None:
                selected[preset] = raw
                details[preset] = {'strength': 0., 'fallback': False, 'candidates': 1}
                continue
            feature_id = SEARCH_FEATURES.index(feature)
            best, best_strength = raw, 0.
            low, high, candidates = 0., 50., 0
            for attempt in range(iterations + 1):
                strength = high if attempt == 0 else (low + high) / 2
                path, expanded = self.router.path(source, target, feature_id, strength,
                                                   narrow=narrow, relative=relative, validated=True)
                calls += 1; visits += expanded; candidates += 1
                if feasible(path):
                    best, best_strength, low = path, strength, strength
                    if attempt == 0:
                        break
                else:
                    high = strength
            if best_strength == 0:
                if safe_cache is None:
                    safe_cache, expanded = self.router.path(source, target, feature_id, 0,
                                                             narrow=narrow, relative=relative, validated=True)
                    calls += 1; visits += expanded
                if feasible(safe_cache):
                    best = safe_cache
            assert feasible(best), 'Fallback must satisfy both hard resource limits'
            selected[preset] = best
            details[preset] = {'strength': best_strength, 'fallback': np.array_equal(best, raw), 'candidates': candidates}
        search_seconds = perf_counter() - start
        routes = []
        for preset, path in selected.items():
            card = self._card(path, preset, baseline, source, target, near, geometry)
            card['search'] = details[preset]
            if PRESETS[preset]:
                if PRESETS[preset] == 'culture':
                    vals = self.culture[self.segment[raw]]
                    valid = np.isfinite(vals)
                    base_score = float(vals[valid] @ self.lengths[raw][valid] / self.lengths[raw][valid].sum()) if valid.any() else None
                    candidate_score = card['observed_scores']['culture']
                    card['preference_improvement'] = candidate_score - base_score if base_score is not None and candidate_score is not None else None
                else:
                    feature = PREFERENCES.index(PRESETS[preset])
                    base_score = float(self.preferences[feature, self.segment[raw]] @ self.lengths[raw] / baseline[0])
                    card['preference_improvement'] = card['preference_scores'][PRESETS[preset]] - base_score
            routes.append(card)
        return {'routes': routes, 'timing': {'search_seconds': search_seconds, 'total_seconds': perf_counter() - start,
                                             'native_calls': calls, 'visited_nodes': visits},
                'snap_metres': [snap_start, snap_end], 'baseline_distance_m': baseline[0],
                'baseline_seconds': baseline[1], 'source_state': source, 'target_state': target}
