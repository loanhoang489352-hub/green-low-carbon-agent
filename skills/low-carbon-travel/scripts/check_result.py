"""Offline, read-only route result preflight; does not calculate missing emissions."""
import json
import math
import sys
from pathlib import Path


def check(data):
    if isinstance(data, dict) and isinstance(data.get('tool_result'), dict):
        data = data['tool_result']
    if not isinstance(data, dict):
        return ['result must be an object']
    if data.get('request_kind') == 'itinerary':
        days = (data.get('itinerary') or {}).get('days') if isinstance(data.get('itinerary'), dict) else None
        if not isinstance(days, list):
            return ['itinerary.days must be an array']
        errors = []
        for day in days:
            if not isinstance(day, dict) or not isinstance(day.get('legs', []), list):
                errors.append('day.legs must be an array'); continue
            for leg in day.get('legs', []):
                if not isinstance(leg, dict):
                    errors.append('leg must be an object'); continue
                errors.extend(check({'routes': leg.get('routes', [])}))
        return errors
    if not isinstance(data.get('routes'), list):
        return ['routes must be an array']
    errors = []
    for i, route in enumerate(data['routes']):
        if not isinstance(route, dict):
            errors.append(f'routes[{i}] must be an object'); continue
        for field in ('distance', 'distance_km', 'duration_min', 'cost_yuan', 'carbon_kg'):
            value = route.get(field)
            try:
                valid = value is None or (not isinstance(value, bool) and isinstance(value, (int, float))
                                          and math.isfinite(value) and value >= 0)
            except OverflowError:
                valid = False
            if not valid:
                errors.append(f'routes[{i}].{field} must be a finite nonnegative number or null')
        if not route.get('type'):
            errors.append(f'routes[{i}].type is required')
    return errors


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('usage: check_result.py result.json')
        errors = check(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig')))
        print(json.dumps({'ok': not errors, 'errors': errors}, ensure_ascii=False))
        sys.exit(bool(errors))
    except (OSError, ValueError) as error:
        print(json.dumps({'ok': False, 'error': type(error).__name__})); sys.exit(2)
