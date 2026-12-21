"""Generate shortlists of closed routes on the loaded DrivePick road graph."""

from itertools import pairwise
from math import hypot, isfinite, pi
from time import monotonic

import networkx as nx
import numpy as np


DURATIONS = tuple(range(30, 181, 10))
RADIUS_SCALES = (1.0, 1.0, 0.90, 1.08, 0.82, 1.18)
RETRY_RADIUS_SCALES = (1.0, 0.95, 1.05, 0.85, 1.15, 1.25)
MAX_ROUTES = 3
SEARCH_BUDGET_SECONDS = 2.0
MAX_REPEAT = 0.25
MAX_SIMILARITY = 0.80
MAX_SNAP_KM = 0.50
MAX_CLOSURE_GAP_KM = 0.005
SECTORS = 12


class LoopRouter:
    @classmethod
    def from_engine(cls, engine):
        # The tested shape engine already holds the graph and its native path search.
        required = ("G", "CAND", "CAND_LAT", "CAND_LON", "_path", "_result", "real_node")
        if all(key in engine for key in required):
            return cls(*(engine[key] for key in required))
        return None

    def __init__(self, graph, nodes, latitudes, longitudes, path, result, real_node):
        self.graph = graph
        self.nodes = nodes
        self.latitudes = latitudes
        self.longitudes = longitudes
        self.path = path
        self.result = result
        self.real_node = real_node

    def find(self, lat, lon, minutes, *, rng=None):
        if not len(self.nodes):
            return []
        rng = rng if rng is not None else np.random.default_rng()
        deadline = monotonic() + SEARCH_BUDGET_SECONDS
        north = (self.latitudes - lat) * 111.0
        east = (self.longitudes - lon) * 88.2
        origin_index = int(np.argmin(north ** 2 + east ** 2))
        if hypot(north[origin_index], east[origin_index]) > MAX_SNAP_KM:
            raise ValueError("출발지 500m 안에 드라이브를 시작할 수 있는 도로가 없어요.")
        origin = int(self.nodes[origin_index])
        north -= float(north[origin_index])
        east -= float(east[origin_index])
        radii = np.hypot(north, east)
        sectors = ((np.arctan2(north, east) + pi) / (2 * pi / SECTORS)).astype(np.int8) % SECTORS

        # Use approximate road speed and a triangular perimeter only to place waypoints.
        # Actual elapsed minutes are calculated from the returned road segments.
        nominal_radius = minutes * 27.0 / 60 / (3.6 * 1.3)
        radius_scale = 1.0
        tolerance = minutes / 6
        used_sectors = set()
        used_pairs = set()
        legs = {}
        accepted = []

        for attempt, trial_scale in enumerate(RADIUS_SCALES + RETRY_RADIUS_SCALES):
            if monotonic() >= deadline or len(accepted) == MAX_ROUTES:
                break
            # Use extra trials only to avoid returning an empty result.
            if attempt >= len(RADIUS_SCALES) and accepted:
                break
            radius = nominal_radius * radius_scale * trial_scale
            options = self._sample_pair(radii, sectors, radius, used_sectors, rng)
            if options is None:
                continue
            a, b = options
            if (a, b) in used_pairs:
                continue
            used_pairs.add((a, b))
            path = self._join_legs((origin, a, b, origin), deadline, legs)
            if not path:
                continue
            metrics = self._metrics(path)
            if metrics is None:
                continue
            length, duration, roads = metrics
            error = abs(duration - minutes)
            if error > tolerance:
                # Bounded feedback keeps the next trial near the requested road duration.
                radius_scale = float(np.clip(radius_scale * (minutes / duration) ** 0.7, 0.60, 1.65))
                continue

            repeat = max(0.0, 1 - sum(roads.values()) / length)
            if repeat > MAX_REPEAT:
                continue
            rank = (error / tolerance + repeat, error)
            duplicate = [old for old in accepted if shared_road_fraction(roads, old[2]) >= MAX_SIMILARITY]
            if any(old[0] <= rank for old in duplicate):
                continue

            route = self.result(path, "한 바퀴 돌기", length)
            coords = route["coords"]
            if self._closure_gap(coords) > MAX_CLOSURE_GAP_KM:
                continue
            coords[-1] = coords[0].copy()
            route["repeated_road_pct"] = round(repeat * 100, 1)
            accepted = [old for old in accepted if old not in duplicate]
            accepted.append((rank, route, roads))

        return [route for _, route, _ in sorted(accepted, key=lambda item: item[0])]

    def _sample_pair(self, radii, sectors, radius, used_sectors, rng):
        # Widen the ring near the boundaries of the map so fewer bearings are lost.
        for inner, outer in ((0.80, 1.20), (0.55, 1.35)):
            in_ring = (radii >= radius * inner) & (radii <= radius * outer)
            available = np.unique(sectors[in_ring]).tolist()
            pairs = [(a, b) for a in available for b in available
                     if 3 <= min(abs(a - b), SECTORS - abs(a - b)) <= 5]
            if pairs:
                fresh = [pair for pair in pairs if tuple(sorted(pair)) not in used_sectors]
                pool = fresh or pairs
                sector_a, sector_b = pool[int(rng.integers(len(pool)))]
                used_sectors.add(tuple(sorted((sector_a, sector_b))))
                picks = [rng.choice(np.flatnonzero(in_ring & (sectors == sector)))
                         for sector in (sector_a, sector_b)]
                return tuple(int(self.nodes[index]) for index in picks)
        return None

    def _join_legs(self, waypoints, deadline, legs):
        path = [waypoints[0]]
        for source, target in pairwise(waypoints):
            pair = (source, target)
            if pair not in legs:
                if monotonic() >= deadline:
                    return None
                try:
                    legs[pair] = self.path(source, target, {})
                except nx.NetworkXNoPath:
                    legs[pair] = None
            leg = legs[pair]
            if not leg:
                return None
            for node in leg[1:]:
                # Trim out-and-back spurs at waypoints. Compare graph states so a
                # splice never changes which turns the routing graph allows.
                if len(path) >= 2 and path[-2] == node:
                    path.pop()
                else:
                    path.append(node)
        return path

    def _metrics(self, path):
        length = seconds = 0.0
        roads = {}
        previous = None
        for source, target in pairwise(path):
            road = self.graph[source][target]
            a, b = self.real_node(source), self.real_node(target)
            key = (min(a, b), max(a, b), road["way"])
            segment_length = road["length"]
            speed = road["speed"]
            if (key == previous or not isfinite(segment_length) or not isfinite(speed)
                    or segment_length < 0 or speed <= 0):
                return None
            previous = key
            length += segment_length
            seconds += segment_length / (speed / 3.6)
            roads[key] = max(roads.get(key, 0.0), segment_length)
        return (length, seconds / 60, roads) if length > 0 else None

    @staticmethod
    def _closure_gap(coords):
        if len(coords) < 3:
            return float("inf")
        start, end = coords[0], coords[-1]
        return hypot((start[0] - end[0]) * 111.0, (start[1] - end[1]) * 88.2)


def shared_road_fraction(left, right):
    shared = sum(min(distance, right.get(road, 0.0)) for road, distance in left.items())
    return shared / min(sum(left.values()), sum(right.values()))
