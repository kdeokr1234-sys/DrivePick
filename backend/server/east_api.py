"""Additive API options and legacy-compatible cards for the integrated road graph."""
from contextlib import closing
import math
from secrets import token_urlsafe

from drivepick_loop import DURATIONS


PREFERENCES = {'curve': ('곡선길','곡선길'), 'straight': ('직선길','직선길'),
               'forest': ('숲길','숲길'), 'water': ('수변길','수변길'),
               'leisure': ('여유길','여유길'), 'quiet': ('조용한길','조용한길')}
AREAS = ['서울', '구리', '남양주', '하남', '광주', '가평', '양평', '여주']


def parse_position(engine, body, key, missing_message='출발지와 목적지의 좌표를 보내 주세요.'):
    place = body.get(key)
    coords = place.get('position') if isinstance(place, dict) else None
    if not isinstance(coords, list) or len(coords) != 2:
        raise ValueError(missing_message)
    if any(type(value) not in (int,float) or not math.isfinite(value) for value in coords):
        raise ValueError('좌표는 유한한 숫자로 보내 주세요.')
    engine.nearest_node(*coords)
    return coords


def support(engine):
    lat, lng = (engine.nodes[key].to_numpy()[engine.candidates] for key in ('lat','lon'))
    bounds = {'minLat':float(lat.min()),'maxLat':float(lat.max()),
              'minLng':float(lng.min()),'maxLng':float(lng.max())}
    return {'modes':['destination','loop'], 'areas':AREAS, 'coverage':'실제 도로 데이터와 1km 이내 스냅 기준',
            'durationsMin':list(DURATIONS), 'shape':['curve','straight'],
            'loop':{'waypoint':True, 'prefs':[*PREFERENCES,'culture'],
                    'options':['avoidAlleys','differentReturn'], 'coverage':bounds,
                    'maxPrefs':3, 'maxRoutes':3, 'maxRepeatedRoadPct':25,
                    'preferenceMode':'combined', 'candidateStrategy':'pooled',
                    'durationTolerancePct':100/6, 'version':'east-loop-v3-a-pool'},
            'scenery':['green','forest','water','culture'],
            'preferences':[{'id':key,'name':value[0],'column':'pref_'+key} for key,value in PREFERENCES.items()],
            'outing':{'id':'culture','name':'나들이','column':'culture_s','missingPolicy':'null; 관측 점수에만 탐색 보너스'},
            'limits':{'distanceIncreasePct':30,'estimatedTimeIncreasePct':50},
            'rfFeatures':['green','water','curve','straight','smooth','tree','culture'],
            'personalizationFeatures': {'schema': 'east_rf19_v1', 'slots': 19, 'optionalMissing': True},
            'engine':'east-v2-cpp', 'graph':engine.stats}


def metric(route, feature):
    return route['observed_scores']['culture'] if feature == 'culture' else route['preference_scores'][feature]


def card(route, route_id, label, feature=None, shape=None):
    score = metric(route, feature) if feature else None
    features = []
    if feature == 'culture':
        features.append(f"관측 문화 점수 {score:.3f} · 데이터 있는 구간 {route['score_coverage']['culture']*100:.1f}%")
    elif feature:
        features.append(f'{label} 선호 점수 {score:.3f}')
    result = {'id':route_id,'name':label,'distanceKm':round(route['distance_km'],2),
              'durationMin':round(route['duration_min'],1),'isMock':False,'coords':route['coords'],
              'roads':[road['name'] for road in route['roads']], 'scores':route['scores'],
              'scoreCoverage':route['score_coverage'],'observedScores':route['observed_scores'],
              'preferenceScores':route['preference_scores'],'rfReady':route['rf_ready'],
              'features':features,'reason':'거리·예상 시간 한도 안에서 선호한 도로를 탐색했어요.' if feature else '거리가 가장 짧은 경로예요.',
              'detourPct':route['detour_pct'],'timeIncreasePct':route['time_increase_pct'],
              'preferenceImprovement':route.get('preference_improvement')}
    for key in ('rfFeatures', 'rfFeatureSchema'):
        if key in route:
            result[key] = route[key]
    if shape:
        result['shapeScore'] = route['scores'][shape]
    return result


def destination(body, engine, find_routes, account_id, connect, recommend_route):
    options = body.get('options',{})
    if not isinstance(options,dict):
        raise ValueError('경로 옵션을 확인해 주세요.')
    shape, scenery = options.get('shape'), options.get('scenery',[])
    requested = options.get('preferences',options.get('presets',[]))
    if shape not in (None,'curve','straight') or not isinstance(scenery,list) or any(type(x) is not str or x not in ('green','forest','water','culture') for x in scenery):
        raise ValueError('지원하는 경로 옵션은 /api/routes/options에서 확인해 주세요.')
    if not isinstance(requested,list) or len(requested)>7 or any(type(x) is not str or x not in (*PREFERENCES,'culture') for x in requested):
        raise ValueError('선호 프리셋을 확인해 주세요.')
    specs = []
    if shape:
        specs.append((PREFERENCES[shape][1],shape,PREFERENCES[shape][0],shape))
    for feature in scenery:
        if feature == 'green': specs.append(('숲길','scenery','녹지 경로','forest'))
        elif feature == 'culture': specs.append(('나들이','culture','나들이 경로','culture'))
        else: specs.append((PREFERENCES[feature][1],feature,PREFERENCES[feature][0],feature))
    for feature in requested + (['quiet'] if options.get('relaxed') else []):
        specs.append(('나들이','culture','나들이 경로','culture') if feature == 'culture'
                     else (PREFERENCES[feature][1],feature,PREFERENCES[feature][0],feature))
    start, end = parse_position(engine,body,'start'),parse_position(engine,body,'end')
    presets = list(dict.fromkeys(['최단']+[spec[0] for spec in specs]))
    candidates = find_routes(*start,*end,presets=presets)
    base = candidates['최단']
    cards = [card(base,'fastest','기본 경로',shape=shape)]
    notices, used = [], {'fastest'}
    for preset, route_id, label, feature in specs:
        if route_id in used: continue
        used.add(route_id)
        candidate = candidates[preset]
        score, baseline = metric(candidate,feature),metric(base,feature)
        if score is None:
            notices.append(f'{label}: 이 구간의 관측 점수가 없어 기본 경로를 사용해요.'); continue
        if candidate['coords']==base['coords'] or (baseline is not None and score <= baseline+1e-10):
            notices.append(f'{label}: 기본 경로보다 선호 점수가 높은 별도 후보를 찾지 못했어요.'); continue
        if any(candidate['coords']==existing['coords'] for existing in cards):
            notices.append(f'{label}: 같은 후보가 있어 한 번만 표시해요.'); continue
        cards.append(card(candidate,route_id,label,feature,shape))
        if feature == 'culture' and candidate['score_coverage']['culture'] < 1:
            notices.append('나들이 경로의 문화 점수는 관측 구간 기준이며, 결측 구간은 null로 유지해요.')
    green = next((r for r in cards if r['id']=='scenery'),None)
    comparison = None
    recommendation = cards[-1]['id']
    if green:
        recommendation = 'fastest'
        if account_id is not None:
            uid = str(account_id)
            comparison_id = token_urlsafe(24)
            with closing(connect()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('INSERT OR IGNORE INTO user_preferences (user_id) VALUES (?)',(uid,))
                profile = dict(db.execute('SELECT * FROM user_preferences WHERE user_id=?',(uid,)).fetchone())
                db.execute('INSERT INTO route_comparisons (comparison_id,user_id,a_distance_km,a_green_score,b_distance_km,b_green_score) VALUES (?,?,?,?,?,?)',
                           (comparison_id,uid,base['distance_km'],base['scores']['green'],green['distanceKm'],green['scores']['green']))
            recommendation = 'fastest' if recommend_route(base,candidates['숲길'],profile)=='A' else 'scenery'
            comparison = {'id':comparison_id,'routeIds':['fastest','scenery']}
    return {'routes':cards,'notices':notices,'comparison':comparison,'recommendedRouteId':recommendation}
