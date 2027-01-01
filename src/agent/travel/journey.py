"""Bounded, public-place evidence for destination itineraries.

Model text proposes names only. Coordinates, roads and travel measurements come
from the provider, never from model output, a profile, GPS or straight lines.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from agent.tool_runtime import RuntimeLimit, get_tool_runtime
from agent.provider_runtime import RUN_STOP_ERRORS, provider_attempt, provider_pause, provider_timeout
from agent.tools.extended import TravelPlanningTool
from agent.trace import JobCancelled
from utils.amap_http import urlopen
from .mode_constraint import normalize_mode, filter_routes, routes_match_mode

MAX_PLACES = 8
MAX_PLACES_PER_DAY = 3
MAX_LEGS = 4
MAX_HTTP = 24
TOTAL_SECONDS = 45.0
REQUEST_SECONDS = 5.0
REUSE_SECONDS = 1800.0
MIN_REQUEST_INTERVAL = .35
RATE_RETRY_DELAY = .6
PLACE_SOURCE = '高德地点检索 API'
# Confirmed against public AMap landmark responses, 2026-10-31. Scoped to
# the city; this is not substring/fuzzy matching of arbitrary place names.
_PUBLIC_ALIASES = {'杭州': {'断桥': '断桥残雪'}}
_FACILITY = re.compile(r'停车场|售票|入口|出口|出入口|公交站|地铁站|码头|文创|展厅|碑亭|游客中心|洗手间|卫生间')
_PRIVATE = re.compile(r'我家|家中|住所|住处|酒店|宾馆|民宿|公司|单位|当前位置|家庭地址|我的|这里|这儿')
_HEADING = re.compile(r'(?im)^\s*(?:#{1,4}\s*)?(?:\*\*)?(?:第([一二两三四五六七八九十\d]+)(?:天|日)|Day\s*(\d+))[^\n]*')
_LIMIT_REASON = {'TOOL_TIMEOUT': 'provider_timeout', 'TOOL_CAPACITY': 'provider_capacity'}


class _StopBatch(RuntimeError):
    pass


def _city(value):
    return str(value or '').strip().removesuffix('市')


@lru_cache(maxsize=1)
def _administrative_prefixes():
    """Cross-check city/adcode against the project's versioned public snapshot.

    Prefix validation deliberately accepts newly assigned districts inside a
    known city; the 2023 snapshot is not treated as a current district census.
    """
    result = {}
    path = Path(__file__).resolve().parents[3] / 'config' / 'regions-cn.json'
    try:
        regions = json.loads(path.read_text(encoding='utf-8'))
        for province in regions.get('provinces', []):
            if province.get('name') in {'北京市', '天津市', '上海市', '重庆市'}:
                result.setdefault(_city(province['name']), set()).add(str(province['code']))
            for city in province.get('children', []):
                if city.get('name') not in {'市辖区', '省直辖县级行政区划', '自治区直辖县级行政区划'}:
                    result.setdefault(_city(city['name']), set()).add(str(city['code']))
                for district in city.get('children', []):
                    result.setdefault(_city(district['name']), set()).add(str(district['code']))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return result


def _matches_city(poi, city):
    adcode = str(poi.get('adcode') or '')
    if not re.fullmatch(r'[1-9]\d{5}', adcode):
        return False
    requested = _city(city)
    prefixes = _administrative_prefixes().get(requested)
    if prefixes:
        valid_code = any(adcode.startswith(prefix) for prefix in prefixes)
        named_city = _city(poi.get('cityname')) == requested
        return valid_code and (named_city or any(len(prefix) == 6 for prefix in prefixes))
    return _city(poi.get('cityname')) == requested


def _name(value):
    value = re.sub(r'\s+', '', str(value or '')).strip('*# ：:｜|—-')
    # AMap may prefix a named attraction with its parent scenic area. Strip
    # only that explicit parent label, never arbitrary substrings or suffixes
    # such as parking/ticket offices which are different destinations.
    value = re.sub(r'^.{1,24}?(?:风景名胜区|风景区|景区)[-－—]+', '', value)
    return re.sub(r'(?:风景名胜区|风景区|景区|公园)$', '', value)


def _match_key(value, city):
    value = _name(value).replace('（', '(').replace('）', ')')
    prefix = _city(city)
    if prefix and value.startswith(prefix) and len(value) > len(prefix) + 1:
        value = value[len(prefix):].removeprefix('市')
    value = _PUBLIC_ALIASES.get(prefix, {}).get(value, value)
    # A main/total museum label is an explicit provider designation. Side
    # branches are retained below as separate choices, never stripped blindly.
    return re.sub(r'(?<=馆)(?:总馆|\(本馆\)|\(总馆\))$', '', value)


def _attraction(poi):
    name = str(poi.get('name') or '')
    kind = str(poi.get('type') or '')
    return not _FACILITY.search(name) and not re.search(r'交通设施|餐饮服务|住宿服务|购物服务|学校|医疗', kind)


def _safe_name(value):
    value = str(value or '').strip().strip('*# ：:｜|—-')
    if (not 2 <= len(value) <= 30 or _PRIVATE.search(value)
            or re.search(r'https?://|[<>\n\r{}\[\]]|\d{5,}|建议|注意|交通|上午|下午|推荐|第.+天', value)):
        return None
    return value


def _day_number(token):
    from .request import _days
    return _days(str(token) + '天')


def _sections(text):
    result = {}
    matches = list(_HEADING.finditer(str(text or '')))
    for index, match in enumerate(matches):
        day = _day_number(match[1] or match[2])
        if day:
            result[day] = text[match.start():matches[index + 1].start() if index + 1 < len(matches) else len(text)]
    return result


def _candidate_names(section):
    """Structured place lines first; otherwise only bounded emphasized names."""
    lines = re.findall(r'(?m)^\s*(?:[-*•]\s*)?(?:\*\*)?地点(?:\*\*)?\s*[：:]\s*(.+)$', section)
    proposed = []
    if lines:
        for line in lines:
            proposed.extend(re.split(r'\s*(?:→|->|➡|➜|、)\s*', line))
    else:
        proposed.extend(re.findall(r'\*\*([^*\n]{2,30})\*\*', section))
        proposed.extend(re.findall(r'(?m)^\s*[-•]\s*([^：:\n]{2,24})[：:]', section))
        for heading in _HEADING.finditer(section):
            title = re.sub(r'^.*?(?:第[一二两三四五六七八九十\d]+(?:天|日)|Day\s*\d+)', '', heading[0], flags=re.I).strip(' *#：:｜|—-')
            if '→' in title:
                proposed.extend(title.split('→'))
    result = []
    for value in proposed:
        clean = _safe_name(value)
        if clean and clean not in result:
            result.append(clean)
    return result


class _Budget:
    def __init__(self, cancel_event):
        self.deadline = time.monotonic() + TOTAL_SECONDS
        self.cancel_event = cancel_event
        self.calls = 0
        self.reason = ''
        self.last_request = None

    def check(self):
        from agent.run_context import checkpoint_current_run
        checkpoint_current_run()
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise JobCancelled()
        if self.reason or self.calls >= MAX_HTTP or time.monotonic() >= self.deadline:
            self.reason = self.reason or ('request_limit' if self.calls >= MAX_HTTP else 'deadline')
            raise _StopBatch(self.reason)

    def pause(self, seconds):
        self.check()
        seconds = max(0.0, min(seconds, self.deadline - time.monotonic()))
        provider_pause(seconds, cancel_event=self.cancel_event)
        self.check()

    def request(self, path, parameters):
        for attempt in range(2):
            self.check()
            if self.last_request is not None:
                self.pause(MIN_REQUEST_INTERVAL - (time.monotonic() - self.last_request))
            seconds = min(REQUEST_SECONDS, self.deadline - time.monotonic())
            if seconds < .1:
                self.reason = 'deadline'
                raise _StopBatch(self.reason)
            seconds = provider_timeout(seconds)
            self.calls += 1
            self.last_request = time.monotonic()
            request = urllib.request.Request('https://restapi.amap.com' + path + '?' +
                urllib.parse.urlencode(parameters), headers={'User-Agent': 'green-agent/1.0'})

            def fetch():
                with provider_attempt(seconds) as timeout:
                    with urlopen(request, timeout=timeout) as response:
                        # Public POI/route responses are bounded before JSON decode.
                        body = response.read(2 * 1024 * 1024 + 1)
                        if len(body) > 2 * 1024 * 1024:
                            raise ValueError('provider response too large')
                        payload = json.loads(body.decode('utf-8'))
                        if not isinstance(payload, dict):
                            raise ValueError('provider response must be an object')
                        return payload
            try:
                result = get_tool_runtime().execute(fetch, timeout_seconds=seconds)
            except RuntimeLimit as exc:
                if exc.code not in _LIMIT_REASON:
                    raise
                self.reason = _LIMIT_REASON.get(exc.code, 'deadline')
                raise _StopBatch(self.reason) from exc
            from agent.run_context import checkpoint_current_run
            checkpoint_current_run()
            if self.cancel_event is not None and self.cancel_event.is_set():
                raise JobCancelled()
            rate_limited = str(result.get('infocode')) == '10021' or 'QPS' in str(result.get('info', '')).upper()
            if not rate_limited:
                return result
            if attempt == 0:
                self.pause(RATE_RETRY_DELAY)
            else:
                self.reason = 'provider_rate_limited'
                return result


def _point(poi, requested, city):
    if not isinstance(poi, dict) or not _matches_city(poi, city):
        return None
    candidate = str(poi.get('name') or '')
    if _match_key(candidate, city) != _match_key(requested, city) or not _safe_name(candidate) or not _attraction(poi):
        return None
    identity = poi.get('id')
    if not isinstance(identity, str) or not identity or len(identity) > 80:
        return None
    try:
        lng, lat = [float(value) for value in str(poi.get('location', '')).split(',')]
        if not math.isfinite(lng) or not math.isfinite(lat) or not (-180 <= lng <= 180 and -90 <= lat <= 90):
            return None
    except (ValueError, TypeError):
        return None
    parent = poi.get('parent')
    family = {'parent_id': parent} if isinstance(parent, str) and re.fullmatch(r'[A-Za-z0-9_-]{2,80}', parent) and parent != 'null' else {}
    return {**family, 'id': identity, 'name': candidate, 'lng': lng, 'lat': lat,
            'city': str(poi['cityname']), 'adcode': str(poi.get('adcode') or ''),
            'coordinate_system': 'gcj02', 'status': 'verified', 'source': PLACE_SOURCE,
            'verified_at': datetime.now(timezone.utc).isoformat(), 'provenance': 'assistant_proposal',
            'address': str(poi.get('address') or '')[:120]}


def _resolve(name, city, key, budget, *, allow_proposal=False, alternatives=None, pool=None):
    payload = budget.request('/v3/place/text', {'key': key, 'keywords': name, 'city': city,
        'citylimit': 'true', 'offset': 10, 'page': 1, 'extensions': 'all'})
    if payload.get('status') != '1':
        return None, budget.reason or 'provider_unavailable'
    if pool is not None and isinstance(payload.get('pois'), list):
        pool.extend(payload['pois'][:10])
    candidates, branches = {}, {}
    for poi in payload.get('pois', []) if isinstance(payload.get('pois'), list) else []:
        point = _point(poi, name, city)
        if point:
            candidates[point['id']] = point
        if not isinstance(poi, dict) or not _matches_city(poi, city) or not _attraction(poi):
            continue
        canonical = str(poi.get('name') or '')
        requested = _match_key(name, city)
        normalized = _match_key(canonical, city)
        explicit_branch = bool(re.search(r'本馆|总馆|[东西南北新老]馆|\([^)]*馆[^)]*\)', str(name).replace('（','(').replace('）',')')))
        if (normalized == requested or not explicit_branch and (normalized.startswith(requested + '(')
                or re.fullmatch(re.escape(requested) + r'[东西南北新老总本]馆', normalized))):
            record = _point(poi, canonical, city)
            if record:
                branches[record['id']] = record
    # Exact duplicates, main/side branches and aliases remain visible choices.
    choices = {**branches, **candidates}
    ranked = sorted(choices.values(), key=lambda p: (
        0 if re.search(r'本馆|总馆', p['name']) else 1, len(_name(p['name'])), p['name'], p['id']))[:6]
    if alternatives is not None:
        alternatives.extend(deepcopy(ranked))
    if len(candidates) == 1 and len(choices) == 1:
        point = deepcopy(next(iter(candidates.values())))
        if _name(point['name']) != _name(name):
            point.update(selection_status='normalized_name', requested_name=name,
                selection_note='已按本城公共地标名称对应到地图正式名称；未核验开放或预约。')
        return point, 'verified'
    if len(candidates) != 1 or len(choices) > 1:
        if allow_proposal:
            if ranked:
                point = deepcopy(ranked[0])
                point['selection_status'] = 'assistant_proposed_candidate'
                point['selection_note'] = '同名或分馆候选建议，尚未由你确认；路线仅供预览。'
                point['candidate_alternatives'] = deepcopy(ranked)
                return point, 'verified'
        return None, 'ambiguous' if choices else 'unmatched'
    return next(iter(candidates.values())), 'verified'


class _ResolvedRouteTool(TravelPlanningTool):
    """Only this call's two public points are eligible for coordinate lookup."""
    def __init__(self, origin, destination, city, budget):
        self._points = {point['name']: point for point in (origin, destination)}
        self._city = city
        self._budget = budget

    def _gaode_geocode(self, address, api_key, city=None, *, details=False, provider_status=None):
        point = self._points.get(address)
        if point is None or (city and _city(city) != _city(self._city)):
            return None
        value = {'location': f"{point['lng']},{point['lat']}", 'city': point['city'],
                 'adcode': point['adcode']}
        return value if details else value['location']

    def _read_json(self, url, attempts=1):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != 'https' or parsed.hostname != 'restapi.amap.com':
            raise ValueError('public itinerary routes use the fixed provider only')
        return self._budget.request(parsed.path, dict(urllib.parse.parse_qsl(parsed.query)))

    def _fetch_weather_at(self, coord, city):
        return None

    def _fetch_weather(self, city):
        return None


def _valid_route(route):
    if not isinstance(route, dict) or not route.get('polyline'):
        return False
    try:
        if any(not math.isfinite(float(route[key])) or float(route[key]) < 0
               for key in ('distance_km', 'duration_min')):
            return False
        points = str(route['polyline']).split(';')
        if len(points) < 2:
            return False
        for point in points:
            lng, lat = [float(value) for value in point.split(',')]
            if not math.isfinite(lng) or not math.isfinite(lat) or not (-180 <= lng <= 180 and -90 <= lat <= 90):
                return False
        return True
    except (ValueError, TypeError, KeyError):
        return False


def _route(origin, destination, city, budget, *, mode='all'):
    mode = normalize_mode(mode)
    tool = _ResolvedRouteTool(origin, destination, city, budget)
    if getattr(budget, 'prioritize_connections', False):
        from .trip_carbon import local_tool
        tool = local_tool(origin, destination, city, budget, mode)
    output = tool.execute(origin=origin['name'], destination=destination['name'], city=city,
                          user_id='', location={}, mode=mode, include_access_combinations=False)
    if budget.cancel_event is not None and budget.cancel_event.is_set():
        raise JobCancelled()
    data = output.data or {}
    candidates = [deepcopy(route) for route in data.get('routes', []) if _valid_route(route)]
    routes, mode_filter = filter_routes(candidates, mode)
    # Do not expose driving as the default city-tour suggestion. It remains a
    # transparent baseline when supplied, with its historical factor evidence.
    lower_impact = [route for route in routes if route.get('type') in {'步行', '公交', '地铁', '公交+地铁', '骑行'}]
    short_walk = [route for route in lower_impact if route.get('type') == '步行'
                  and float(route['distance_km']) <= 0.5]
    if short_walk:
        lower_impact = [route for route in lower_impact if route.get('type') != '骑行']
    recommendation = min(lower_impact, key=lambda route: (
        route.get('type') == '骑行' and float(route['distance_km']) > 8,
        float(route['duration_min']))) if lower_impact else None
    return {'origin': origin['id'], 'destination': destination['id'],
            'routes': routes, 'recommended': deepcopy(recommendation),
            'status': 'verified' if routes else 'unavailable',
            'source': '高德路径规划 API', 'weather_status': 'unavailable',
            'recommendation_basis': '可用步行、公共交通和普通骑行方案的时间比较；未宣称本地实测最低碳',
            'error_code': '' if routes else ('MODE_ROUTE_UNAVAILABLE' if candidates and mode != 'all'
                                             else str(data.get('code') or 'ROUTE_UNAVAILABLE')),
            'mode_filter': mode_filter}


_HOTEL_NAME = re.compile(r"酒店|宾馆|旅馆|民宿|客栈|度假村|公寓")
_HOTEL_TYPE = re.compile(r"宾馆酒店|住宿服务|酒店")


def _hotel_anchor(days, city):
    """Use only the final confirmed public place on arrival day as a center."""
    for day in days or []:
        if not isinstance(day, dict) or day.get('day') != 1 or _city(day.get('city')) != _city(city):
            continue
        for point in reversed(day.get('places') or []):
            if not isinstance(point, dict) or point.get('selection_status') != 'user_confirmed':
                continue
            if (point.get('status') != 'verified' or point.get('coordinate_system') != 'gcj02'
                    or not _matches_city({'adcode': point.get('adcode'),
                                           'cityname': point.get('city')}, city)):
                continue
            lng, lat = point.get('lng'), point.get('lat')
            if (type(lng) in (int, float) and type(lat) in (int, float)
                    and math.isfinite(lng) and math.isfinite(lat)
                    and -180 <= lng <= 180 and -90 <= lat <= 90):
                return {'lng': lng, 'lat': lat, 'name': str(point.get('name') or '')[:60]}
        break
    return None


def _site_keys(point, city):
    """Identity only for discovery. Never use these keys to geocode or authorize."""
    name = re.sub(r'\s+', '', str(point.get('name') or ''))
    # Preserve the parent attraction before _name can strip a scenic-area prefix.
    name = re.split(r'(?<=景区)[-－—·]|(?<=公园)[-－—·]|(?<=博物馆)[-－—·]|(?<=风景名胜区)[-－—·]', name)[0]
    name = re.sub(r'[（(].*?[）)]$', '', name)
    name = re.sub(r'(?<=馆)[东西南北新老总本]馆$|(?:[-－—·]?[东西南北正]大?门|主入口)$', '', name)
    stem = _match_key(name, city) or name
    values = {('name', stem)}
    for key in ('id', 'parent_id'):
        if point.get(key):
            values.add(('id', point[key]))
    if all(type(point.get(k)) in (int, float) for k in ('lng','lat')):
        values.add(('location', float(point['lng']), float(point['lat'])))
    return {hashlib.sha256(json.dumps([_city(city), *v],ensure_ascii=False).encode()).hexdigest() for v in values}


def _offer_local_alternatives(days, pending, model, key, budget, *, history=None, pool=()):
    day = next(d for d in days if d['day'] == pending['day'])
    index = pending['place_index']
    name = day['requested_places'][index-1]
    entry = next((p for p in day['places'] + day['unresolved_places'] if p.get('place_index') == index), None)
    if not entry or not day['city']:
        return
    if name in (model.get('user_constraint_text') or ''):
        entry['candidate_scope'] = 'address_check'
        return
    city = day['city']
    slot = f"{day['day']}.{index}"
    history = history if history is not None else {}
    blocked = {k for other, keys in history.items() if other != slot for k in keys}
    reserved = set()
    for other in days:
        if _city(other.get('city')) != _city(city):
            continue
        for point in other['places']:
            if point is entry:
                continue
            target = blocked if point.get('selection_status') == 'user_confirmed' or point.get('provenance') == 'user_constraint' else reserved
            target.update(_site_keys(point, city))
        for n in other['requested_places']:
            reserved.update(_site_keys({'name':n}, city))
    existing = []
    seen = set()
    def include(point, supplemental=False):
        keys = _site_keys(point, city)
        if keys & (blocked | seen) or (supplemental and keys & reserved):
            return
        seen.update(keys)
        existing.append(point)
    for point in entry.get('candidate_alternatives') or ([deepcopy(entry)] if entry.get('id') else []):
        if len(existing) < 8:
            include(point)
    entry['candidate_scope'] = 'distinct_sites'
    entry['candidate_alternatives'] = existing
    history[slot] = sorted(seen)
    if len(existing) >= 8 or not key or getattr(budget, 'reason', ''):
        return
    anchor = next((p for p in day['places'] if p.get('place_index') == index-1
                   and p.get('selection_status') == 'user_confirmed'), None)
    from .styles import STYLES
    style = model.get('trip_style')
    params = {'key': key, 'types': '110000', 'offset': 10, 'page': 1, 'extensions': 'base'}
    if style in ('nature', 'culture'):
        params.update(types='110000|140100|140400', keywords=STYLES[style][1])
    try:
        if anchor:
            params.update(location=f"{anchor['lng']:.6f},{anchor['lat']:.6f}", radius=3000, sortrule='distance')
            data = budget.request('/v3/place/around', params)
        else:
            params.update(city=day['city'], citylimit='true', keywords=params.get('keywords', '公园|博物馆|风景名胜'))
            data = budget.request('/v3/place/text', params)
    except (JobCancelled, *RUN_STOP_ERRORS):
        raise
    except Exception:
        data = {}
    pois = data.get('pois') if isinstance(data, dict) and data.get('status') == '1' else []
    for poi in [*(pois if isinstance(pois,list) else []), *pool]:
        if not isinstance(poi, dict) or not str(poi.get('typecode','')).startswith(('11', '1401', '1404')):
            continue
        point = _point(poi, str(poi.get('name') or ''), city)
        if not point:
            continue
        if anchor and _straight_line_m(anchor['lng'], anchor['lat'], point['lng'], point['lat']) > 3000:
            continue
        include(point, supplemental=True)
        if len(existing) >= 8:
            break
    history[slot] = sorted(seen)


def _straight_line_m(a_lng, a_lat, b_lng, b_lat):
    left, right = math.radians(a_lat), math.radians(b_lat)
    delta_lat, delta_lng = right - left, math.radians(b_lng - a_lng)
    hav = math.sin(delta_lat / 2) ** 2 + math.cos(left) * math.cos(right) * math.sin(delta_lng / 2) ** 2
    return 2 * 6371000 * math.asin(min(1.0, math.sqrt(hav)))


def lookup_hotels(city, key, budget, *, limit=3, anchor=None):
    """按目的地城市检索住宿候选。

    只取提供商给出的名称与地址,不推断价格、房态、开放时间或星级。
    """
    if not city or not key:
        return []
    nearby = isinstance(anchor, dict) and all(type(anchor.get(k)) in (int, float)
        and math.isfinite(anchor[k]) for k in ('lng', 'lat'))
    if nearby:
        nearby = -180 <= anchor['lng'] <= 180 and -90 <= anchor['lat'] <= 90
    try:
        if nearby:
            payload = budget.request('/v3/place/around', {'key': key, 'keywords': '酒店',
                'location': f"{anchor['lng']:.6f},{anchor['lat']:.6f}", 'radius': 5000,
                'sortrule': 'distance', 'offset': 10, 'page': 1, 'extensions': 'all'})
        else:
            payload = budget.request('/v3/place/text', {'key': key, 'keywords': '酒店',
                'city': city, 'citylimit': 'true', 'offset': 10, 'page': 1, 'extensions': 'all'})
    except _StopBatch:
        return []
    except (JobCancelled, *RUN_STOP_ERRORS):
        raise
    except Exception:
        return []
    if not isinstance(payload, dict) or payload.get('status') != '1':
        return []
    hotels, seen = [], set()
    for poi in payload.get('pois') or []:
        if not isinstance(poi, dict) or not _matches_city(poi, city):
            continue
        identity = str(poi.get('id') or '')
        if not identity or len(identity) > 80 or identity in seen:
            continue
        name = str(poi.get('name') or '')
        if not name or not (_HOTEL_NAME.search(name) or _HOTEL_TYPE.search(str(poi.get('type') or ''))):
            continue
        try:
            lng, lat = [float(value) for value in str(poi.get('location', '')).split(',')]
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lng) and math.isfinite(lat) and -180 <= lng <= 180 and -90 <= lat <= 90):
            continue
        distance_m = _straight_line_m(anchor['lng'], anchor['lat'], lng, lat) if nearby else None
        if distance_m is not None and distance_m > 5000:
            continue
        seen.add(identity)
        hotel = {'id': identity, 'name': name[:60],
                       'address': str(poi.get('address') or '')[:120],
                       'lng': lng, 'lat': lat, 'city': str(poi.get('cityname') or ''),
                       'adcode': str(poi.get('adcode') or ''),
                       'coordinate_system': 'gcj02', 'status': 'verified',
                       'source': PLACE_SOURCE,
                       'verified_at': datetime.now(timezone.utc).isoformat(),
                       'provenance': 'provider_lookup',
                       'search_scope': 'confirmed_stop_nearby' if nearby else 'city'}
        if nearby:
            hotel.update(straight_line_km=round(distance_m / 1000, 2),
                         search_radius_m=5000, anchor_name=anchor.get('name') or '')
        hotels.append(hotel)
    if nearby:
        hotels.sort(key=lambda hotel: (hotel['straight_line_km'], hotel['name'], hotel['id']))
    return hotels[:max(0, min(int(limit), 10))]


def day_signature(city, names, preferences, confirmed):
    """Exact existing evidence input identity, shared with pure reprojection."""
    return hashlib.sha256(json.dumps([city, names, preferences or {}, confirmed or {}],
        ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def _pending_points(model, previous, same_task, old, city, names, confirmed, now):
    """Reuse unique provider matches only across one owned, sequential stop choice.

    The newly selected stop changes that day's signature. Check the old signature
    against the *pre-choice* confirmed set. Never reuse a branch choice, a
    recommendation around the old anchor, a failed search, or a road.
    """
    if (not same_task or not old or previous.get('choice_stage') != 'stop'
            or model.get('choice_first') is not True or model.get('_selected_stop') is not True
            or previous['task_version'] + 1 != model['task_version']
            or old.get('requested_places') != names or old.get('city') != city):
        return {}
    from .selection import first_pending_stop
    pending = first_pending_stop(previous)
    if not pending:
        return {}
    selection = ((model.get('confirmed_places') or {}).get(str(pending['day'])) or {}).get(str(pending['place_index']))
    if not selection or selection.get('selection_status') != 'user_confirmed':
        return {}
    baseline = dict(confirmed)
    if old.get('day') == pending['day']:
        baseline.pop(str(pending['place_index']), None)
    if old.get('signature') != day_signature(city, names, model.get('route_preferences'), baseline):
        return {}
    reusable = {}
    for point in old.get('places') or []:
        index = point.get('place_index')
        if (type(index) is not int or not 1 <= index <= len(names)
                or str(index) in confirmed or point.get('candidate_alternatives')
                or point.get('selection_status') not in (None, 'normalized_name')
                or point.get('source') != PLACE_SOURCE or point.get('status') != 'verified'
                or point.get('provenance') != 'assistant_proposal'
                or point.get('coordinate_system') != 'gcj02'
                or not _matches_city({'cityname': point.get('city'), 'adcode': point.get('adcode')}, city)
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', str(point.get('id') or ''))
                or point.get('requested_name') != names[index-1] or not _safe_name(point.get('name'))
                or _match_key(point['name'], city) != _match_key(names[index-1], city)
                or any(type(point.get(field)) not in (int, float) or not math.isfinite(point[field])
                       or abs(point[field]) > bound for field, bound in [('lng', 180), ('lat', 85)])):
            continue
        try:
            stamp = datetime.fromisoformat(point['verified_at'].replace('Z', '+00:00'))
            if not stamp.tzinfo or not 0 <= now - stamp.timestamp() <= REUSE_SECONDS:
                continue
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError, OSError):
            continue
        reusable[index] = deepcopy(point)
    return reusable


def build_journey(model, text, *, cancel_event=None, previous=None, on_observation=None,
                  on_evidence=None, defer_confirmed_hotel=False, shared_budget=None):
    """Build at most eight public POIs and four adjacent legs within 45 seconds.

    The caller supplies a copied itinerary with task_id/task_version from the
    owned envelope. Reuse requires both that identity and each day's exact input
    signature; no identity means no reuse. This function never writes a store.
    """
    model = deepcopy(model or {})
    selected_mode = normalize_mode((model.get('route_preferences') or {}).get('mode', 'all'))
    budget = shared_budget or _Budget(cancel_event)
    try:
        budget.check()
    except _StopBatch:
        pass
    task_id = str(model.get('task_id') or '')
    result = {'schema_version': 1, 'task_id': task_id, 'task_version': model.get('task_version'),
              'days': [], 'coverage': {}, 'missing_fields': [], 'observations': []}
    def observe(day, index, status, candidate_count=0):
        record = {'day': day, 'place_index': index, 'status': status, 'candidate_count': candidate_count}
        result['observations'].append(record)
        if on_observation:
            on_observation(deepcopy(record))
    if not model.get('origin'):
        result['missing_fields'].append('departure')
    result['missing_fields'].append('hotel')
    key = os.environ.get('GAODE_API_KEY', '')
    count = model.get('duration_days')
    count = count if type(count) is int and 1 <= count <= 90 else 1
    old_days = {day.get('day'): day for day in (previous or {}).get('days', [])
                if isinstance(day, dict)} if isinstance(previous, dict) else {}
    same_task = bool(task_id and isinstance(previous, dict) and previous.get('task_id') == task_id
                     and type(model.get('task_version')) is int
                     and type(previous.get('task_version')) is int
                     and previous['task_version'] <= model['task_version'])
    pool = []
    places_used = legs_used = reused = reused_points = 0
    from .proposal import execution_days, ProposalError
    invalid_proposal = bool(model.get('proposal_error'))
    try:
        structured_days = execution_days(model)
    except ProposalError:
        structured_days = {}
        invalid_proposal = True
    result['proposal_format'] = ('invalid_structured' if invalid_proposal else
        'mixed_structured' if model.get('proposal_legacy_days') else
        'structured' if structured_days is not None else 'legacy_compatibility')
    sections = _sections(str(text or '')) if structured_days is None else {}
    unplanned_days = 0
    requested_places = requested_legs = verified_places = verified_legs = 0
    limited = False
    for day_number in range(1, count + 1):
        try:
            budget.check()
        except _StopBatch:
            limited = True
        if structured_days is None:
            saved = (model.get('day_suggestions') or {}).get(str(day_number)) or {}
            section = str(saved.get('text') or '') if _candidate_names(str(saved.get('text') or '')) else sections.get(day_number) or ''
            if not _candidate_names(section) and saved.get('text'):
                section = str(saved['text'])
            all_names = _candidate_names(section)
        else:
            all_names = [stop['name'] for stop in structured_days.get(day_number, {}).get('stops', [])]
        if not all_names:
            unplanned_days += 1
        names = all_names[:MAX_PLACES_PER_DAY]
        if len(all_names) > len(names):
            limited = True
        stops = ((model.get('day_stops') or {}).get(str(day_number)) or {}).get('stops') or []
        city = str(stops[0] if stops and _city(stops[0]) in _administrative_prefixes()
                   else model.get('base_city') or '').strip()
        confirmed = (model.get('confirmed_places') or {}).get(str(day_number)) or {}
        signature = day_signature(city, all_names, model.get('route_preferences'), confirmed)
        old = old_days.get(day_number)
        try:
            old_age = time.time() - float(old.get('observed_at', 0)) if old else float('inf')
        except (TypeError, ValueError):
            old_age = float('inf')
        unaffected_edit = bool(model.get('invalidated_days') and day_number not in model['invalidated_days']) or day_number in (model.get('reuse_partial_days') or [])
        reusable_evidence = bool((old or {}).get('places')) and (unaffected_edit or (not invalid_proposal and not (old or {}).get('unresolved_places')
                and not (old or {}).get('unloaded_leg_count')
                and all(leg.get('status') == 'verified' for leg in (old or {}).get('legs', []))))
        reusable_modes = all(routes_match_mode(leg.get('routes'), selected_mode)
                             for leg in (old or {}).get('legs', []) if leg.get('status') == 'verified')
        # Deferred days have points but no roads. Reconstruct them on final confirmation.
        if (same_task and old and not previous.get('choice_stage') and old.get('signature') == signature and old.get('city') == city
                and 0 <= old_age <= REUSE_SECONDS and reusable_evidence and reusable_modes):
            copied = deepcopy(old)
            if len(copied.get('places', [])) + places_used <= MAX_PLACES and len(copied.get('legs', [])) + legs_used <= MAX_LEGS:
                result['days'].append(copied)
                places_used += len(copied.get('places', [])); legs_used += len(copied.get('legs', [])); reused += 1
                requested_places += len(all_names); requested_legs += max(0, len(all_names)-1)
                verified_places += len(copied.get('places', []))
                verified_legs += sum(leg.get('status') == 'verified' for leg in copied.get('legs', []))
                continue
        day = {'day': day_number, 'city': city, 'signature': signature, 'observed_at': time.time(),
               'places': [], 'legs': [], 'unresolved_places': [],
               'requested_places': names,
               'unloaded_place_count': len(all_names) - len(names)}
        reuse = (_pending_points(model, previous, same_task, old, city, all_names,
                                 confirmed, day['observed_at'])
                 if 0 <= old_age <= REUSE_SECONDS and not invalid_proposal else {})
        result['days'].append(day)
        requested_places += len(all_names); requested_legs += max(0, len(all_names)-1)
        # Keep positional slots: an unresolved middle POI must never create a
        # new route between non-adjacent original proposals.
        day['_ordered'] = []
        for place_index, name in enumerate(names, 1):
            alternatives = []
            reused_point = False
            if places_used >= MAX_PLACES or budget.reason:
                limited = True; day['_ordered'].append(None)
                day['unresolved_places'].append({'name': name, 'status': 'not_loaded', 'place_index': place_index})
                continue
            places_used += 1
            if not city or not key:
                point, status = None, 'city_required' if not city else 'provider_not_configured'
            else:
                try:
                    chosen = confirmed.get(str(place_index))
                    if (chosen and chosen.get('requested_name') == name and chosen.get('city') == city
                            and _matches_city({'adcode':chosen.get('adcode'), 'cityname':city}, city)):
                        point, status = deepcopy(chosen), 'verified'
                        point.update(selection_status='user_confirmed', provenance='user_confirmation')
                    elif place_index in reuse:
                        point, status = reuse[place_index], 'verified'
                        # Keep the conservative age of the oldest observation for selection guards.
                        day['observed_at'] = min(float(old['observed_at']),
                            datetime.fromisoformat(point['verified_at'].replace('Z', '+00:00')).timestamp(),
                            day['observed_at'])
                        reused_point = True
                        reused_points += 1
                    else:
                        point, status = _resolve(name, city, key, budget, alternatives=alternatives, pool=pool,
                            allow_proposal=(model.get('allow_proposed_candidates') is True
                                            and name not in str(model.get('user_constraint_text') or '')))
                except _StopBatch:
                    limited = True; point, status = None, 'not_loaded'
                except RUN_STOP_ERRORS:
                    raise
                except Exception:
                    if time.monotonic() >= budget.deadline:
                        budget.reason = 'deadline'; limited = True
                    point, status = None, 'provider_unavailable'
            day['_ordered'].append(point)
            if point:
                point.update(place_index=place_index, requested_name=name)
                day['places'].append(point); verified_places += 1
            else:
                day['unresolved_places'].append({'name': name, 'status': status,
                    'place_index': place_index, 'candidate_alternatives': alternatives})
            if reused_point:
                continue
            if on_evidence and (not point or point.get('selection_status') != 'user_confirmed'):
                on_evidence({'kind': 'point' if point else 'place_status', 'day': day_number,
                             'position': place_index, 'signature': signature,
                             **({'point': deepcopy(point)} if point else
                                {'status': status, 'candidate_count': len(alternatives)})})
            observe(day_number, place_index, point.get('selection_status', 'verified') if point else status, len(alternatives))
    # Resolve every permitted point before spending remaining capacity on roads.
    from .selection import first_pending_stop
    choosing = model.get('choice_first') is True
    if choosing:
        from .styles import STYLES, annotate
        selected_count = sum(1 for item in result['days'] for point in item['places']
                             if point.get('selection_status') == 'user_confirmed'
                             or point.get('provenance') == 'user_constraint')
        result['choice_progress'] = {'confirmed': selected_count, 'total': requested_places,
                                     'remaining': max(0, requested_places - selected_count)}
        if model.get('trip_style') in STYLES:
            result['style_name'] = STYLES[model['trip_style']][0]
        if model.get('nightly_limit'):
            result['nightly_limit'] = model['nightly_limit']
        if count == 1 or model.get('accommodation_request') not in ('recommend', '推荐'):
            result['missing_fields'].remove('hotel')
        pending = first_pending_stop(result)
        if pending:
            result['choice_stage'] = 'stop'
            history = deepcopy(previous.get('_shown_sites') or {}) if same_task else {}
            _offer_local_alternatives(result['days'], pending, model, key, budget, history=history, pool=pool)
            result['_shown_sites'] = history
            active = next(d for d in result['days'] if d['day'] == pending['day'])
            anchor = next((p for p in active['places'] if p.get('place_index') == pending['place_index']-1
                           and p.get('selection_status') == 'user_confirmed'), None)
            for entry in active['places'] + active['unresolved_places']:
                if entry.get('place_index') == pending['place_index']:
                    annotate(entry, anchor, model, _straight_line_m)
        elif unplanned_days or not requested_places:
            result['choice_stage'] = 'missing'
        elif count > 1 and model.get('accommodation_request') in ('recommend','推荐') and not (
                model.get('selected_hotel') or {}).get('id'):
            result['choice_stage'] = 'hotel'
    if places_used and (not choosing or count > 1) and result.get('choice_stage') not in ('stop', 'missing') and str(model.get('accommodation_request') or '') in ('recommend', '推荐') and model.get('base_city'):
        anchor = _hotel_anchor(result['days'], model['base_city'])
        if (choosing or defer_confirmed_hotel) and (model.get('selected_hotel') or {}).get('id'):
            result['hotels'] = [deepcopy(model['selected_hotel'])]
            result['missing_fields'].remove('hotel')
        elif defer_confirmed_hotel and first_pending_stop(result):
            # Resolve the public anchor before spending a separate provider call.
            pass
        elif defer_confirmed_hotel and anchor is not None:
            result['hotel_search_deferred'] = True
        else:
            hotels = lookup_hotels(model['base_city'], key, budget, anchor=anchor)
            if hotels:
                result['hotels'] = hotels
                if 'hotel' in result['missing_fields']:
                    result['missing_fields'].remove('hotel')
    for day in result['days']:
        ordered = day.pop('_ordered', None)
        if ordered is None or result.get('choice_stage'):
            continue
        for place_index, (origin, destination) in enumerate(zip(ordered, ordered[1:]), 1):
            if not origin or not destination:
                continue
            if origin['id'] == destination['id']:
                continue
            leg = {'origin': origin['id'], 'destination': destination['id'], 'routes': [],
                   'recommended': None, 'status': 'not_loaded'}
            if legs_used >= MAX_LEGS:
                limited = True
                day['unloaded_leg_count'] = day.get('unloaded_leg_count', 0) + 1
                continue
            legs_used += 1
            if budget.reason:
                limited = True; day['legs'].append(leg)
                continue
            try:
                leg = (_route(origin, destination, day['city'], budget, mode=selected_mode)
                       if selected_mode != 'all' else _route(origin, destination, day['city'], budget))
            except _StopBatch:
                limited = True
            except RUN_STOP_ERRORS:
                raise
            except Exception:
                leg['status'] = 'unavailable'
            if on_evidence and leg.get('status') in ('verified', 'unavailable'):
                on_evidence({'kind': 'leg', 'day': day['day'], 'position': place_index,
                             'signature': day['signature'], 'origin': deepcopy(origin),
                             'destination': deepcopy(destination), 'leg': deepcopy(leg),
                             'observed_at': datetime.now(timezone.utc).isoformat()})
            day['legs'].append(leg)
            verified_legs += leg['status'] == 'verified'
    if any(not day['places'] for day in result['days']):
        result['missing_fields'].append('verified_places')
    if any(not day['city'] for day in result['days']):
        result['missing_fields'].append('destination_city')
    partial = (bool(result.get('choice_stage')) or verified_places < requested_places or verified_legs < requested_legs or limited
               or bool(budget.reason) or bool(unplanned_days) or invalid_proposal)
    result['coverage'] = {'places_requested': requested_places, 'places_verified': verified_places,
        'legs_requested': requested_legs, 'legs_verified': verified_legs, 'reused_days': reused,
        'reused_pending_places': reused_points,
        'http_calls': budget.calls, 'budget_limited': limited or bool(budget.reason),
        'budget_reason': budget.reason, 'partial': partial,
        'unplanned_days': unplanned_days,
        'status': 'partial' if partial else 'verified' if verified_places else 'unavailable',
        'scope': '仅已标示公共景点及相邻段；不含私人起点、酒店、入城或返程全程核算'}
    return result
