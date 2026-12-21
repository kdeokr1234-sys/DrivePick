"""Waypoint and preference loop search, reusing the same native CSR context."""
from time import monotonic
import numpy as np

PREFS = ("curve", "straight", "forest", "water", "leisure", "quiet", "culture")
FLAGS = ("avoidAlleys", "differentReturn")
BUDGET = 4.0
TOLERANCE = 1/6
MAX_ATTEMPTS = 24
MAX_ROUTES = 3
MAX_REPEAT = .25
MAX_SIMILARITY = .80
RANK_WEIGHTS = {"time": .4, "preference": .4, "repeat": .2}


def parse_options(body):
    options = body.get("options", body.get("loopOptions", {}))
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise ValueError("순환 경로 옵션을 확인해 주세요.")
    allowed = {"prefs", "preferences", *FLAGS}
    if set(options) - allowed:
        raise ValueError("지원하지 않는 순환 옵션이에요.")
    if "prefs" in options and "preferences" in options and options["prefs"] != options["preferences"]:
        raise ValueError("취향 옵션이 서로 달라요.")
    prefs = options.get("prefs", options.get("preferences", []))
    if (not isinstance(prefs, list) or len(prefs) > 3 or
            any(type(p) is not str or p not in PREFS for p in prefs) or len(set(prefs)) != len(prefs)):
        raise ValueError("순환 취향은 서로 다른 지원 옵션 최대 3개예요.")
    flags = {}
    for key in FLAGS:
        v = options.get(key, False)
        if type(v) is not bool:
            raise ValueError(f"{key} 옵션은 true/false로 보내 주세요.")
        flags[key] = v
    return {"prefs": prefs, **flags}


def segment_set(engine, path):
    # Unique physical segment, independent of direction/state.
    seg = engine.segment[path]
    unique, index = np.unique(seg, return_index=True)
    return dict(zip(unique.tolist(), engine.lengths[path][index].tolist()))


def repeat_fraction(engine, path):
    return max(0., 1 - sum(segment_set(engine, path).values()) / float(engine.lengths[path].sum()))


def preference_masks(engine, prefs):
    """Combined preference loss. Missing culture contributes no *evidence bonus*.

    The constant baseline for a selected culture feature is the same on every
    arc. Only observed scores decrease that cost. The data and displayed RF
    scores are never filled; the ranking evidence is coverage-aware.
    """
    if not prefs:
        return np.zeros(len(engine.segment), dtype=float)
    score = np.zeros(len(engine.segment), dtype=float)
    for p in prefs:
        if p == "culture":
            values = engine.culture[engine.segment]
            observed = np.isfinite(values)
            score[observed] += values[observed]
        else:
            score += engine.preferences[PREFS.index(p), engine.segment]
    return np.maximum(0, 1 - score/len(prefs))


def evaluation(duration, minutes, repeat, loss, prefs):
    """Rank feasible routes only; all three component losses are in [0, 1]."""
    et = abs(duration-minutes)/(minutes*TOLERANCE)
    er = repeat/MAX_REPEAT
    weights = dict(RANK_WEIGHTS)
    if not prefs:
        weights["preference"] = 0.
    weight_sum = sum(weights.values())
    weights = {key: value/weight_sum for key, value in weights.items()}
    rank = weights["time"]*et + weights["preference"]*loss + weights["repeat"]*er
    return {"cost": float(rank), "timeErrorNormalized": float(et),
            "repeatNormalized": float(er), "preferenceEvidence": float(1-loss) if prefs else None,
            "weights": weights}


def snap_waypoint(engine, waypoint, origin):
    if waypoint is None:
        return None, None
    lat, lon = waypoint["position"]
    node, snap = engine.nearest_node(lat, lon)
    if snap > 500:
        raise ValueError("경유지 500m 안에 이용할 수 있는 도로가 없어요.")
    if node == origin:
        raise ValueError("출발지와 경유지가 너무 가까워요. 다른 경유지를 선택해 주세요.")
    snapped_lon, snapped_lat = engine.unproject.transform(engine.x[node], engine.y[node])
    return node, {"name": waypoint.get("name") or "지정 경유지",
                  "requestedPosition": [lat, lon],
                  "position": [float(snapped_lat), float(snapped_lon)],
                  "snapDistanceM": round(float(snap), 1)}


class SinglePassSearch:
    """The previously tested A algorithm (or its unweighted control)."""
    def __init__(self, engine, seed=None):
        self.engine = engine
        self.rng = np.random.default_rng(seed)

    def find(self, lat, lon, minutes, options, waypoint, *, deadline=None, include_pool=False):
        e = self.engine
        if deadline is None:
            deadline = monotonic() + BUDGET
        if monotonic() >= deadline:
            return [], ["탐색 시간 예산 안에 순환 코스를 찾지 못했어요."]
        start, start_snap = e.nearest_node(lat, lon)
        if start_snap > 500:
            raise ValueError("출발지 500m 안에 순환을 시작할 수 있는 도로가 없어요.")
        via, wp = snap_waypoint(e, waypoint, start)
        prefs = options["prefs"]
        avoid, different = options["avoidAlleys"], options["differentReturn"]
        narrow, _, near = e._penalties(start, via if via is not None else start)
        base = narrow if avoid else np.zeros_like(narrow)
        pref = preference_masks(e, prefs)
        topo = e.topology
        accepted = []
        attempted = set()
        minimum_duration = None
        durations_seen = []
        over_repeat = 0
        best_error = float("inf")
        scale = 1.
        attempts = 0

        # Fast enough to reuse current native search; lengths multiplied by nonnegative
        # penalties via feature=0, strength=0. The C++ core and destination costs are unchanged.
        def trial(anchors, strength, repeat_strength, time_strength, prebuilt=None):
            nonlocal scale, attempts, best_error, over_repeat
            if monotonic() >= deadline or attempts >= MAX_ATTEMPTS:
                return
            if len(set(anchors[:-1])) != len(anchors)-1:
                return
            key = (tuple(anchors), strength, repeat_strength, time_strength)
            if key in attempted:
                return
            attempted.add(key)
            attempts += 1
            used = np.zeros(len(e.narrow_segment_penalty), dtype=bool)
            legs, split = [], 0
            cumulative = 0
            pivot = via if via is not None else max(anchors[1:-1], key=lambda n:
                (e.x[n]-e.x[start])**2+(e.y[n]-e.y[start])**2)
            cost = base + strength * pref
            for i, (a, b) in enumerate(zip(anchors, anchors[1:])):
                if monotonic() >= deadline:
                    return
                penalty = cost
                if repeat_strength and used.any():
                    penalty = cost + repeat_strength * used[e.segment]
                try:
                    leg = (prebuilt[i] if prebuilt is not None else
                           e.router.path(int(a), int(b), feature=0, strength=0,
                                         time_strength=time_strength, narrow=penalty,
                                         validated=True)[0])
                except ValueError:
                    return
                if len(leg) == 0:
                    return
                assert topo["sources"][leg[0]] == a and topo["targets"][leg[-1]] == b
                # Do NOT cancel reverse edges across anchors: this would erase the waypoint.
                if legs:
                    assert topo["targets"][legs[-1][-1]] == topo["sources"][leg[0]]
                legs.append(leg)
                used[e.segment[leg]] = True
                cumulative += len(leg)
                if b == pivot and not split:
                    split = cumulative
            path = np.concatenate(legs).astype(np.int32, copy=False)
            # A closed road trip should not finish at the origin, then restart mid-trip.
            if np.any(topo["targets"][path[:-1]] == start):
                return
            if via is not None and np.count_nonzero(topo["targets"][path] == via) != 1:
                return
            duration = float(e.seconds[path].sum()) / 60
            if duration <= 0:
                return
            durations_seen.append(duration)
            error = abs(duration-minutes)
            if error < best_error:
                best_error = error
                scale = float(np.clip(scale * (minutes/duration)**.65, .55, 1.8))
            if error > minutes*TOLERANCE:
                return
            if not 0 < split < len(path):
                return
            # No double reversal cancellation, no straight-line bridges. Validate physical legality.
            try:
                e.validate_path(path, start, start)
            except (AssertionError, ValueError):
                return
            lengths = e.lengths[path]
            total = float(lengths.sum())
            segments = segment_set(e, path)
            repeat = max(0., 1-sum(segments.values())/total)
            # Preserve the existing 25% hard limit for both automatic and fixed loops.
            if repeat > MAX_REPEAT+1e-9:
                over_repeat += 1
                return
            pref_loss = float(pref[path] @ lengths / total) if prefs else 0.
            alley_loss = float((narrow[path] @ lengths) / total)
            metrics = evaluation(duration, minutes, repeat, pref_loss, prefs)
            rank = (metrics["cost"], alley_loss if avoid else 0.)
            similar = []
            for old in accepted:
                shared = sum(min(v, old["segments"].get(k, 0)) for k,v in segments.items())
                if shared/min(sum(segments.values()), sum(old["segments"].values())) >= MAX_SIMILARITY:
                    similar.append(old)
            if any(old["rank"] <= rank for old in similar):
                return
            accepted[:] = [old for old in accepted if all(old is not dup for dup in similar)]
            accepted.append({"rank":rank, "path":path, "segments":segments, "split":split,
                             "repeat":repeat, "duration":duration, "length":total,
                             "evaluation":metrics, "strength":strength, "return_strength":repeat_strength})
            accepted.sort(key=lambda x:x["rank"])
            del accepted[MAX_ROUTES:]

        # Direct waypoint: first compute an *actual time minimum* on the same
        # directed road graph. max_speed*seconds is proportional to travel time
        # and >= length, so the existing nonnegative native costs and heuristic
        # remain valid. This never confuses shortest distance with shortest time.
        if via is not None:
            max_speed = float(np.max(e.lengths / e.seconds))
            time_penalty = np.maximum(0., max_speed*e.seconds/e.lengths-1.)
            try:
                fast_out = e.router.path(start, via, feature=0, strength=0.,
                                         narrow=time_penalty, validated=True)[0]
                if monotonic() < deadline:
                    fast_back = e.router.path(via, start, feature=0, strength=0.,
                                              narrow=time_penalty, validated=True)[0]
                    minimum_duration = float(e.seconds[fast_out].sum()+e.seconds[fast_back].sum())/60
                    if minimum_duration > minutes*(1+TOLERANCE)+1e-9:
                        return [], [f"지정 경유지의 최소 예상 왕복 시간이 {minimum_duration:.1f}분으로 "
                                    "희망 시간 허용 범위를 초과해요. 시간을 늘리거나 경유지를 바꿔 주세요."]
                    trial((start, via, start), 0., 0., -1., prebuilt=[fast_out, fast_back])
            except ValueError:
                return [], ["지정 경유지까지 왕복 가능한 도로 경로를 찾지 못했어요."]
        # Direct waypoint: try preferred, weak, and fast alternatives first; then
        # extend with a detour point to match the requested time if necessary.
        rep = 3.0 if different else 0.
        if via is not None:
            for strength, repeat_weight, time_weight in (
                (1.4 if prefs else 0., rep, 0.),
                (.35 if prefs else 0., rep*.35, 5.),
                (2.8 if prefs else 0., rep*2, 0.),
                (0., 0., 12.),
            ):
                trial((start, via, start), strength, repeat_weight, time_weight)
        candidates = e.candidates
        east = e.x[candidates]-e.x[start]
        north = e.y[candidates]-e.y[start]
        radii = np.hypot(east, north)/1000
        sectors = ((np.arctan2(north,east)+np.pi)/(2*np.pi/12)).astype(np.int8)%12
        if via is not None:
            other = np.hypot(e.x[candidates]-e.x[via],e.y[candidates]-e.y[via])/1000
            direct_geo = float(np.hypot(e.x[via]-e.x[start], e.y[via]-e.y[start]))/1000
        target_perimeter = minutes * 27/60/1.3
        # Bound total calls and avoid identical anchors.
        used_pairs = set()
        used_extra = set()
        for idx, radius_scale in enumerate((1.,.90,1.10,.80,1.20,1.,.72,1.30, .95,1.05, .85,1.15,
                                           .65,1.35,1.,.9,1.1, .8,1.2, 1.)):
            if monotonic() >= deadline or attempts >= MAX_ATTEMPTS:
                break
            strength = ((1.4,2.8,.35,0.)[idx%4] if prefs else 0.)
            rweight = rep * (1.,1.7,.35,0.65)[idx%4]
            time_weight = (0.,0.,4.,0.)[idx%4]
            if via is not None and idx % 3 == 2:
                # For a nearby fixed waypoint and a long requested time, a
                # triangle may not use enough road. Sample two more anchors,
                # separated by direction; keep the fixed waypoint as a true leg end.
                radius = target_perimeter * scale * radius_scale / 4.6
                rings = (radii >= .55*radius)&(radii <= 1.35*radius)&(other > .18)
                avail = np.unique(sectors[rings]).tolist()
                pairs = [(a,b) for a in avail for b in avail
                         if 3 <= min(abs(a-b),12-abs(a-b)) <= 6]
                if not pairs:
                    continue
                a,b = pairs[int(self.rng.integers(len(pairs)))]
                extra1,extra2 = [int(candidates[self.rng.choice(np.flatnonzero(rings & (sectors==sector)))])
                                  for sector in (a,b)]
                if len({start,via,extra1,extra2}) != 4:
                    continue
                anchors = ((start,via,extra1,extra2,start) if idx%2==0 else
                           (start,extra1,via,extra2,start))
                trial(anchors,strength,rweight,time_weight)
            elif via is not None:
                # Ellipse: O->extra->W->O or O->W->extra->O. Actual route time
                # is determined by graph paths, not this sampling approximation.
                perimeter = radii + other + direct_geo
                target = min(float(perimeter.max()), max(direct_geo*2.05, target_perimeter*scale*radius_scale))
                pool = np.flatnonzero((perimeter >= .78*target) & (perimeter <= 1.22*target)
                                      & (radii > .18) & (other > .18))
                if not len(pool):
                    pool = np.flatnonzero((perimeter >= .58*target) & (perimeter <= 1.5*target)
                                          & (radii > .10) & (other > .10))
                if not len(pool):
                    continue
                extra = None
                for _ in range(12):
                    n = int(candidates[self.rng.choice(pool)])
                    if n not in used_extra and n not in (start,via):
                        extra = n; used_extra.add(n); break
                if extra is None:
                    continue
                anchors = (start, via, extra, start) if idx%2 == 0 else (start, extra, via, start)
                trial(anchors, strength, rweight, time_weight)
            else:
                nominal = target_perimeter/3.6
                radius = nominal*scale*radius_scale
                pair = None
                for low, high in ((.8,1.2),(.55,1.35)):
                    ring = (radii >= radius*low)&(radii <= radius*high)
                    avail = np.unique(sectors[ring]).tolist()
                    pairs = [(a,b) for a in avail for b in avail if
                             3<=min(abs(a-b),12-abs(a-b))<=5 and (a,b) not in used_pairs]
                    if pairs:
                        a,b = pairs[int(self.rng.integers(len(pairs)))]
                        used_pairs.add((a,b))
                        pair = [int(candidates[self.rng.choice(np.flatnonzero(ring & (sectors==s)))]) for s in (a,b)]
                        break
                if pair:
                    trial((start,*pair,start),strength,rweight,time_weight)
            if len(accepted)>=MAX_ROUTES and idx>=11:
                break
        routes = []
        for item in accepted:
            path = item["path"]
            try:
                card = e._card(path,'최단',(item["length"],item["duration"]*60),start,start,near,True)
            except (AssertionError, ValueError):
                continue
            coords = card["coords"]
            gap = float(np.hypot((coords[0][0]-coords[-1][0])*111,
                                 (coords[0][1]-coords[-1][1])*88.2))
            if gap > .005:
                continue
            # Full actual road geometry, split exactly at the waypoint/turnaround point.
            coords[-1] = coords[0].copy()
            split_idx = sum(len(e.geometry[e.segment[i]].coords)-1 for i in path[:item["split"]])
            if not 0 < split_idx < len(coords)-1:
                continue
            first = path[:item["split"]]
            last = path[item["split"]:]
            card["legs"] = [
                {"label":"가는 길","coords":coords[:split_idx+1],
                 "distanceKm":round(float(e.lengths[first].sum())/1000,2),
                 "durationMin":round(float(e.seconds[first].sum())/60,1)},
                {"label":"돌아오는 길","coords":coords[split_idx:],
                 "distanceKm":round(float(e.lengths[last].sum())/1000,2),
                 "durationMin":round(float(e.seconds[last].sum())/60,1)}
            ]
            card["repeated_road_pct"] = round(item["repeat"]*100,1)
            card["loop_options"] = dict(options)
            card["loop_evaluation"] = dict(item["evaluation"],
                                           preferenceStrength=item["strength"],
                                           reusePenalty=item["return_strength"])
            if include_pool:
                # The exact physical-segment lengths and tie-break cost, not
                # a rounded display percentage or geometric polyline overlap.
                card["_candidate_segments"] = item["segments"]
                card["_candidate_alley_loss"] = item["rank"][1]
            if wp is not None:
                card["waypoint"] = dict(wp, routePosition=coords[split_idx], visited=True)
            routes.append(card)
        notices = []
        if not routes:
            if via is not None:
                notices.append("지정 경유지를 지나 희망 시간 범위 안에 돌아오는 후보를 찾지 못했어요. 시간을 늘리거나 경유지를 바꿔 주세요.")
            else:
                notices.append("희망 시간에 맞는 순환 코스를 찾지 못했어요. 다시 시도하거나 출발지·시간을 바꿔 주세요.")
        if not routes and over_repeat:
            notices.append("시간에 맞는 후보 중 동일 도로 재주행 25% 이하인 경로를 찾지 못했어요.")
        if routes and "culture" in prefs and any(r["score_coverage"].get("culture",0)<1 for r in routes):
            notices.append("나들이 점수는 관측된 도로에만 반영하며 자료가 없는 구간은 결측으로 유지해요.")
        return routes, notices


def route_preference_evidence(route, prefs):
    """Distance-weighted average of the selected features, not RF predictions."""
    parts = []
    for key in prefs:
        if key == "culture":
            observed = route["observed_scores"].get(key)
            coverage = route["score_coverage"].get(key, 0.)
            # No observed reward where data are missing; never rewrite scores.
            parts.append(0. if observed is None else float(observed)*float(coverage))
        else:
            parts.append(float(route["preference_scores"][key]))
    return float(np.clip(sum(parts)/len(parts),0.,1.)) if parts else None


def select_pooled_routes(neutral, weighted, minutes, options):
    """Re-evaluate both feasible pools under the SAME requested objective.

    Each item has already passed geometry, time, waypoint, and 25% repeat
    checks in the individual search. Greedy similarity filtering *after*
    sorting ensures that a worse duplicate never removes a better candidate.
    """
    prefs = options["prefs"]
    ranked = []
    for source, routes in (("neutral", neutral), ("weighted", weighted)):
        for card in routes:
            evidence = route_preference_evidence(card, prefs)
            old = card["loop_evaluation"]
            # Recover exact repeat from the unrounded evaluation.
            repeat = old["repeatNormalized"] * MAX_REPEAT
            metrics = evaluation(card["duration_min"], minutes, repeat,
                                 1-evidence if evidence is not None else 0., prefs)
            metrics.update(preferenceStrength=old["preferenceStrength"],
                           reusePenalty=old["reusePenalty"], candidateSource=source)
            # Prefer a weighted-generated route only on an exact rank tie.
            rank = (metrics["cost"], card["_candidate_alley_loss"],
                    source == "neutral")
            ranked.append((rank,card,metrics))
    ranked.sort(key=lambda item: item[0])
    counts = {"neutral":len(neutral), "weighted":len(weighted)}
    selected = []
    for _, card, metrics in ranked:
        segments = card["_candidate_segments"]
        duplicate = False
        for other in selected:
            existing = other["_candidate_segments"]
            shared = sum(min(v,existing.get(k,0.)) for k,v in segments.items())
            if shared/min(sum(segments.values()),sum(existing.values())) >= MAX_SIMILARITY:
                duplicate = True
                break
        if duplicate:
            continue
        result = dict(card)
        result["loop_options"] = dict(options)
        result["loop_evaluation"] = dict(metrics, poolCounts=counts)
        selected.append(result)
        if len(selected)>=MAX_ROUTES:
            break
    for card in selected:
        del card["_candidate_segments"]
        del card["_candidate_alley_loss"]
    return selected


class EnhancedSearch:
    """Pool the neutral and preference-weighted passes under one wall budget."""
    def __init__(self, engine, seed=None):
        self.engine = engine
        # Identical initial seed for both passes. A production request still
        # receives a fresh seed if the service is not configured for replay.
        self.seed = seed if seed is not None else np.random.SeedSequence().entropy
        self.last_stats = {}

    def find(self, lat, lon, minutes, options, waypoint):
        if not options["prefs"]:
            routes, notices = SinglePassSearch(self.engine,self.seed).find(
                lat,lon,minutes,options,waypoint)
            self.last_stats = {"neutral":len(routes),"weighted":0,"selected":len(routes)}
            return routes,notices
        deadline = monotonic()+BUDGET
        neutral, neutral_notices = SinglePassSearch(self.engine,self.seed).find(
            lat,lon,minutes,{**options,"prefs":[]},waypoint,
            deadline=deadline,include_pool=True)
        weighted, weighted_notices = [], []
        if monotonic()<deadline:
            weighted, weighted_notices = SinglePassSearch(self.engine,self.seed).find(
                lat,lon,minutes,options,waypoint,
                deadline=deadline,include_pool=True)
        routes = select_pooled_routes(neutral,weighted,minutes,options)
        self.last_stats = {"neutral":len(neutral),"weighted":len(weighted),"selected":len(routes),
                           "weightedStrengthSelected":sum(
                               r["loop_evaluation"]["preferenceStrength"]>0 for r in routes)}
        if not routes:
            return [],list(dict.fromkeys(neutral_notices+weighted_notices)) or [
                "희망 시간에 맞는 순환 코스를 찾지 못했어요."]
        notices=[]
        if not any(r["loop_evaluation"]["preferenceStrength"]>0 for r in routes):
            notices.append("취향 가중 탐색에서 선정된 별도 코스가 없어 기본 후보를 선택한 취향 점수로 평가해 추천했어요.")
        if "culture" in options["prefs"] and any(
                r["score_coverage"].get("culture",0)<1 for r in routes):
            notices.append("나들이 점수는 관측된 도로에만 반영하며 자료가 없는 구간은 결측으로 유지해요.")
        return routes,notices
