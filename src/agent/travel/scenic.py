"""Explicit landmark itineraries use provider identity before any model geography."""
from copy import deepcopy
import os
import time
import urllib.parse

from agent.provider_runtime import RUN_STOP_ERRORS
from agent.run_context import admit_tool, checkpoint_current_run
from .request import normalize_city, TravelRequest
from agent.tools.extended import TravelPlanningTool


class ArrivalPlanningTool(TravelPlanningTool):
    """Request-scoped destination binding from this execution's verified POI."""
    def __init__(self, point, budget):
        super().__init__()
        self._scenic_point = deepcopy(point)
        self._budget = budget

    def _read_json(self, url, attempts=1):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != 'https' or parsed.hostname != 'restapi.amap.com':
            raise ValueError('scenic arrival uses the fixed public route provider only')
        return self._budget.request(parsed.path, dict(urllib.parse.parse_qsl(parsed.query)))

    def _fetch_weather_at(self, coord, city):
        return None

    def _fetch_weather(self, city):
        return None

    def _gaode_geocode(self, address, api_key, city=None, *, details=False, provider_status=None):
        point = self._scenic_point
        target = str(point['lng']) + ',' + str(point['lat'])
        if address == target:
            value = {'location': target, 'city': point['city'], 'adcode': point['adcode']}
            return value if details else target
        return super()._gaode_geocode(address, api_key, city, details=details, provider_status=provider_status)


def applies(request):
    return bool(request.kind == 'itinerary' and request.destination
                and not normalize_city(request.destination)[0])


def resolve_destination(name, city, budget, key):
    """Adopt exactly one matching public POI; never a nearest/fuzzy winner."""
    from .journey import _safe_name, _point, _attraction
    from .request import lookup_province
    prov, suggested_cities = lookup_province(name)
    if prov and not city:
        return {'status': 'province_disambiguation', 'province': prov, 'suggested_cities': suggested_cities, 'candidates': []}
    if not _safe_name(name):
        return {'status': 'invalid_destination', 'candidates': []}
    parameters = {'key': key, 'keywords': name, 'offset': 10, 'page': 1, 'extensions': 'all',
                  'citylimit': 'true' if city else 'false'}
    if city:
        parameters['city'] = city
    payload = budget.request('/v3/place/text', parameters)
    if payload.get('status') != '1':
        return {'status': budget.reason or 'provider_unavailable', 'candidates': []}
    candidates = {}
    for poi in payload.get('pois', []) if isinstance(payload.get('pois'), list) else []:
        if not isinstance(poi, dict) or not _attraction(poi):
            continue
        provider_city, _ = normalize_city(poi.get('cityname'))
        if not provider_city or city and normalize_city(city)[0] != provider_city:
            continue
        point = _point(poi, name, provider_city)
        if point is not None:
            point.update(provenance='user_constraint', requested_name=name, place_index=1)
            candidates[point['id']] = point
    if len(candidates) == 1:
        return {'status': 'verified', 'point': next(iter(candidates.values())), 'candidates': []}
    return {'status': 'ambiguous' if candidates else 'unmatched', 'candidates': list(candidates.values())[:6]}


def build(work, services):
    from .journey import _Budget, _StopBatch
    from .route_handler import _valid_observations
    from utils.geolocate import can_route_current_location, normalize_browser_location
    request, model = work.request, work.model
    budget = _Budget(work.invocation.cancel_event)
    found = {'status': 'provider_not_configured', 'candidates': []}
    key = os.environ.get('GAODE_API_KEY', '')
    chosen = ((model.get('confirmed_places') or {}).get('1') or {}).get('1')
    if chosen and chosen.get('requested_name') == request.destination:
        found = {'status': 'verified', 'point': deepcopy(chosen), 'candidates': []}
    elif key:
        try:
            admit_tool()
            found = resolve_destination(request.destination, request.city, budget, key)
        except RUN_STOP_ERRORS:
            raise
        except _StopBatch:
            found['status'] = budget.reason or 'budget_limited'
        except Exception:
            checkpoint_current_run()
            found['status'] = 'provider_unavailable'
    checkpoint_current_run()
    point = found.get('point')
    day = {'day': 1, 'city': point['city'] if point else request.city or '',
           'places': [deepcopy(point)] if point else [], 'legs': [],
           'requested_places': [request.destination], 'unresolved_places': [],
           'observed_at': time.time(), 'unloaded_place_count': 0}
    if not point:
        day['unresolved_places'] = [{'name': request.destination, 'place_index': 1,
            'status': found['status'], 'candidate_alternatives': found['candidates']}]
    journey = {'schema_version': 1, 'task_id': work.task.get('task_id'),
        'task_version': work.task.get('version'), 'days': [day], 'proposal_format': 'structured',
        'observations': [], 'missing_fields': [], 'coverage': {'places_requested': 1,
            'places_verified': int(bool(point)), 'legs_requested': 0, 'legs_verified': 0,
            'reused_days': 0, 'http_calls': budget.calls, 'budget_limited': bool(budget.reason),
            'budget_reason': budget.reason, 'partial': True, 'status': 'partial',
            'scope': 'public_destination_and_separate_arrival_not_internal_roads_or_round_trip'}}
    model['destination_place'] = request.destination
    model.pop('proposal_error', None)
    if point:
        model['base_city'] = normalize_city(point['city'])[0]
        model['scenic_destination'] = deepcopy(point)
    else:
        model.pop('scenic_destination', None)
        journey['missing_fields'].append('verified_places')
    arrival = {'status': 'not_requested', 'routes': []}
    location = deepcopy(services.current_location or {})
    if location.get('source') in ('browser', 'gps'):
        try:
            location = normalize_browser_location(location).to_dict()
        except (ValueError, TypeError):
            location = {}
    current_ok = can_route_current_location(location)
    origin, origin_kind = request.origin, request.origin_kind
    if not origin and current_ok:
        origin, origin_kind = '当前位置', 'current'
    scope = model.get('trip_scope', 'unspecified')
    if scope not in ('onsite', 'round_trip', 'unspecified'):
        scope = 'unspecified'
    if point and scope != 'onsite':
        if not origin or origin_kind == 'current' and not current_ok:
            arrival['status'] = 'origin_required'
        elif origin_kind == 'home':
            arrival['status'] = 'public_origin_required'
        elif services.route_tool_factory is not None:
            target = str(point['lng']) + ',' + str(point['lat'])
            route_request = TravelRequest(kind='route', origin=origin, origin_kind=origin_kind,
                                         destination=target, mode=request.mode)
            try:
                checkpoint_current_run()
                admit_tool()
                response = services.route_tool_factory(point, budget).execute(origin=origin, destination=target,
                    mode=request.mode, city=location.get('city') or '', user_id=work.invocation.user_id,
                    location=location, include_access_combinations=False)
                checkpoint_current_run()
                if response.success is True and _valid_observations(response.data, route_request):
                    arrival = deepcopy(response.data)
                    arrival.update(status='verified', request_kind='route',
                                   destination=point['name'], origin_kind=origin_kind)
                else:
                    arrival.update(status='unavailable', code=(response.data or {}).get('code', 'ROUTE_UNAVAILABLE'))
            except RUN_STOP_ERRORS:
                raise
            except Exception:
                checkpoint_current_run()
                arrival.update(status='unavailable', code='ROUTE_SERVICE_UNAVAILABLE')
    elif scope == 'onsite':
        arrival['status'] = 'onsite_only'
    arrival['scope'] = 'one_way_arrival_only'
    journey['coverage'].update(http_calls=budget.calls, budget_limited=bool(budget.reason), budget_reason=budget.reason)
    journey.update(arrival_plan=arrival, destination_status=found['status'], trip_scope=scope,
                   trip_date=model.get('trip_date'), duration_days=request.days or model.get('duration_days') or 1)
    journey['schedule'] = [
        {'title': '出发前', 'description': '确认游玩日期、官方开放与预约要求；入园时段、门票和景区交通尚未核验。'},
        {'title': '抵达与入园', 'description': '到达路线仅到地图上的公共地点；入口、安检与换乘景区交通需要另行确认。'},
        {'title': '景区游览', 'description': '围绕已确认的目的地游玩，依据景区官方游览线路与体力安排步行或允许的公共交通；未编造内部道路。'},
        {'title': '离园与返程', 'description': '出发前确认末班接驳与返程时段；当前到达查询不代表已验证返程或一天能够往返。'},
    ] if point else []
    model['journey'] = journey
    return journey


def render(journey, requested):
    from .request import lookup_province
    day = journey['days'][0]
    point = next(iter(day['places']), None)
    if not point:
        status = journey['destination_status']
        prov, suggested_cities = lookup_province(requested)
        if status == 'province_disambiguation' or prov:
            pname = prov or requested
            days = journey.get('duration_days') or 2
            city_list = '、'.join(suggested_cities[:5]) if suggested_cities else '省内具体地级市'
            return (
                f'「{pname}」是省级行政区，省内各城市间距离较远，无法把整省作为单个景区核验。'
                f'请先选定本次 {days} 日游想去的 1–2 个具体城市（如：**{city_list}**），'
                '直接点下方快捷按钮或回复城市名，我立即通过高德地图为你拉取当地真实景点与低碳交通方案。'
            )
        if status == 'ambiguous':
            choices = day['unresolved_places'][0].get('candidate_alternatives') or []
            names = '；'.join(p['name'] + '（' + p['city'] + '）' for p in choices)
            return '已保留目的地“' + requested + '”。地图找到多个同名公共地点：' + names + '。请补充所在城市或景区完整名称，我会继续当前行程。'
        return ('已保留目的地“' + requested + '”和游玩天数，但本次未取得唯一有效的地图地点（' +
                {'unmatched': '名称尚未匹配', 'invalid_destination': '地点名称需补充',
                 'provider_not_configured': '地图服务未配置'}.get(status, '地点服务暂不可用') +
                '）。请补充所在省市或公共景区的完整名称；不会清空当前任务，也不会编造道路或碳排。')
    days = journey['duration_days']
    text = ('已确认目的地：**' + point['name'] + '**（' + point['city'] + '）。\n\n' +
            ('先安排景区内1天的游览框架，往返交通单独核对。' if days == 1 else
             f'已保留{days}天计划；目前核实了目的地，第2天及以后需要进一步补充，不重复复制同一天。'))
    if journey.get('trip_date'):
        text += '\n游玩日期：' + journey['trip_date'] + '；到达路线为本次查询观测，不保证该日班次与开放。'
    for item in journey['schedule']:
        text += '\n\n**' + item['title'] + '**\n' + item['description']
    arrival = journey['arrival_plan']
    if arrival['status'] == 'verified':
        recommended = arrival.get('recommended') or {}
        text += '\n\n**到达交通**\n已查询到' + str(len(arrival['routes'])) + '个真实路线候选，详情和地图见到达卡片。'
        if recommended.get('duration_min') is not None:
            text += f' 当前推荐单程约{recommended["duration_min"]:g}分钟，未计入景区游玩、排队及返程。'
        text += ' 碳排仅按已查询到达路段及既有因子核算，景区内和整趟往返尚未计算。'
    elif arrival['status'] in ('origin_required', 'public_origin_required'):
        text += '\n\n**出发点**\n当前没有满足路线精度与时效要求的起点；已收到的粗略定位不能冒充准确起点。请重新定位或提供附近公共车站。'
    elif arrival['status'] == 'unavailable':
        text += '\n\n**到达交通**\n本次未取得有效到达路线；目的地地图仍保留，不生成直线道路或虚构碳排。'
    if journey['trip_scope'] == 'unspecified':
        text += ('\n\n你说的一日游是“景区内游玩一天”，还是“包含从出发地往返的一天”？另请补充游玩日期，便于继续核对接驳与时间可行性。' if days == 1 else '\n\n请补充游玩日期，以及这几天是否包含往返交通。')
    elif journey['trip_scope'] == 'round_trip':
        text += '\n\n已记住包含往返；当前仅核验单程到达，返回交通与游玩时长尚未齐备，不能确认一天内可行。请补充日期、最晚返回时间。'
    else:
        text += '\n\n已记住仅规划目的地内游玩，不把当前位置到景区计入这一天。请补充游玩日期和可入园时段。'
    return text
