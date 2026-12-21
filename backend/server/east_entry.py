"""DrivePick entrypoint for the Seoul and eastern Gyeonggi route engine."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
from east_engine import EastEngine, PRESETS, DEFAULT_DATA
from east_loops import EastLoopRouter


EAST_ENGINE = EastEngine(os.environ.get('DRIVEPICK_EAST_DATA', str(DEFAULT_DATA)))
LOOP_ROUTER = EastLoopRouter(EAST_ENGINE, int(os.environ['DRIVEPICK_LOOP_SEED']) if os.environ.get('DRIVEPICK_LOOP_SEED') else None)
SHAPE_PRESETS = {'curve': '곡선길', 'straight': '직선길'}


def find_routes(lat1, lon1, lat2, lon2, presets):
    return {route['name']: route for route in EAST_ENGINE.find_routes(lat1, lon1, lat2, lon2, presets=presets)['routes']}
