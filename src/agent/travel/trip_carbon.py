"""Account once for each connected leg of a confirmed intercity itinerary."""
import math
import re
from urllib.parse import urlsplit

from carbon.accounting import factor_registry
from agent.provider_runtime import RUN_STOP_ERRORS
from agent.trace import JobCancelled
from .comparable_carbon import _basis, _leg, _value, summarize_legs
from .journey import _ResolvedRouteTool, _city, _matches_city, _administrative_prefixes
from .strategies import eligible, summary


def assumptions(model, text, days):
    """Use only this task's explicit counts, never a household profile."""
    digits = '零一二三四五六七八九十'
    def count(suffix, default):
        found = re.findall(r'(?<![\d.一二三四五六七八九十])([0-9]{1,3}|[一二两三四五六七八九十])\s*' + suffix, text)
        if not found:
            return default, True
        raw = found[-1].replace('两','二')
        return (int(raw) if raw.isdigit() else digits.index(raw)), False
    people, p = count(r'(?:人(?!民|均|次|口|工)|位同行)', 1)
    rooms, r = count(r'间(?!隔|距)', 1)
    nights, n = count(r'晚(?!上|餐|点)', max(0,days-1))
    scope = model.get('trip_scope')
    direction = re.findall(r'(?:不(?:含|用|算|需要|安排|要)?|无需)(?:返程|往返)|单程|往返|来回|含返程|需要返程', text)
    back = (direction[-1] in ('往返','来回','含返程','需要返程') if direction else scope != 'one_way')
    return dict(people=people, rooms=rooms, nights=nights, include_return=back,
                assumed=[k for k,v in [('人数',p),('房间数',r),('晚数',n),
                         ('往返',not direction and scope not in ('round_trip','one_way'))] if v])


def lodging(model, counts, days):
    hotel = model.get('selected_hotel') or {}
    people, rooms, nights = (counts[k] for k in ('people','rooms','nights'))
    if nights == 0 and days == 1 and not hotel:
        return dict(status='excluded', description='当日不计住宿', per_person_kg=0.)
    city = _city(hotel.get('city'))
    adcode = str(hotel.get('adcode') or '')
    if (hotel.get('status') != 'verified' or not hotel.get('id') or not city
            or city != _city(model.get('base_city')) or city not in _administrative_prefixes()
            or not re.fullmatch('[0-9]{6}', adcode) or adcode[:2] in ('71','81','82')
            or not _matches_city(dict(adcode=adcode,cityname=city), city)):
        return dict(status='unavailable', description='未确认适用中国大陆房晚均值的酒店，住宿待核实')
    if not (1 <= rooms <= people <= 99 and 1 <= nights <= 31):
        return dict(status='unavailable', description='请核对入住人数、房间数和住宿晚数')
    factor = factor_registry()['hotel_mainland_cn']
    total = round(rooms * nights * factor['value'], 4)
    each = round(total / people, 4)
    return dict(status='scenario', total_kg=total, per_person_kg=each, unit='CO₂e',
                source_ref=factor['source_url'], factor_version=factor['version'], factor=factor['value'],
                description=f"住宿 {rooms} 间 × {nights} 晚 × {factor['value']:g} = {total:g} kg CO₂e，"
                            f"{people} 人均摊约 {each:g} kg CO₂e/人。按 DESNZ 2025 中国大陆酒店均值，非该店实测。")


class _ConnectorTool(_ResolvedRouteTool):
    """Reuse verified endpoints. Do not geocode a homonymous stop or request unused modes."""
    def _read_json(self, url, attempts=1):
        path = urlsplit(url).path
        if path not in self.allowed:
            return {}
        if path.endswith('/walking') and getattr(self,'skip_long_walk',False) and getattr(self,'has_transit',False):
            return {}
        payload = super()._read_json(url, attempts)
        if path.endswith('/transit/integrated'):
            self.has_transit = bool((payload.get('route') or {}).get('transits'))
        return payload


def local_tool(start, end, city, budget, mode, *, connector=False):
    """Distance only gates requests. All durations and emissions still use provider routes."""
    from .journey import _straight_line_m
    tool = _ConnectorTool(start, end, city, budget)
    meters = _straight_line_m(start['lng'], start['lat'], end['lng'], end['lat'])
    tool.allowed = set()
    tool.skip_long_walk = connector and meters > 1000
    if mode in ('all','transit'):
        tool.allowed.add('/v3/direction/transit/integrated')
    if mode == 'walking' or mode == 'all' and meters <= 10000:
        tool.allowed.add('/v3/direction/walking')
    if mode == 'driving':
        tool.allowed.add('/v3/direction/driving')
    if mode == 'cycling' or mode == 'all' and not connector and 500 < meters <= 8000:
        tool.allowed.add('/v4/direction/bicycling')
    return tool


def _connector(start, end, budget, mode, reverse):
    from .request import TravelRequest
    from .route_handler import _valid_observations
    if not all(type(p.get(k)) in (float,int) and math.isfinite(p[k]) and abs(p[k])<=limit
               for p in (start,end) for k,limit in (('lng',180),('lat',90))):
        return None
    if not start.get('city') or not end.get('city') or start['name']==end['name']:
        return None
    tool = local_tool(start, end, start['city'], budget, mode, connector=True)
    if reverse and mode=='all':
        tool.allowed.discard('/v3/direction/walking')
    args = dict(origin=start['name'], destination=end['name'], mode=mode)
    result = tool.execute(**args, city=start['city'], user_id='', location={}, include_access_combinations=False)
    if budget.cancel_event is not None and budget.cancel_event.is_set():
        raise JobCancelled()
    if not result.success or not _valid_observations(result.data, TravelRequest(kind='route', **args)):
        return None
    if any(_city(result.data.get(k)) != _city(p['city'])
           for k,p in [('origin_city',start),('destination_city',end)]):
        return None
    routes = eligible(result.data['routes'],mode)
    return min(routes,key=lambda r:r['duration_min'],default=None)


def endpoints(journey, budget, mode, include_return):
    arrival = journey['arrival_plan']
    days = journey['days']
    if (arrival.get('status') != 'verified' or not days or not days[0].get('places')
            or not days[-1].get('places') or not budget):
        return {}
    first, last = days[0]['places'][0], days[-1]['places'][-1]
    city, origin = arrival.get('destination_city'), arrival.get('origin_city')
    if not city or not origin or _city(city) == _city(origin) or _city(city) != _city(first.get('city')):
        return {}
    def place(key, label, town):
        coord = arrival.get(key)
        return dict(name=label,city=town,adcode='', **{k:coord.get(k) for k in ('lng','lat')}) if isinstance(coord,dict) else {}
    pairs = [('access', place('destination_coord',city+'到达参考点',city), first)]
    if include_return:
        pairs.append(('return',last,place('origin_coord',origin+'原出发点',origin)))
    result = {}
    for key, start, end in pairs:
        if budget.reason:
            break
        try:
            route = _connector(start,end,budget,mode,key=='return')
            if route:
                result[key] = dict(_leg(route), description=summary(route), line=str(route.get('line') or '')[:220],
                                   distance_km=route['distance_km'], source='高德路径规划 API')
        except (JobCancelled, *RUN_STOP_ERRORS):
            raise
        except (TypeError, ValueError, KeyError, OSError, RuntimeError):
            continue
    return result


def _overnights(journey):
    rows = [r for r in journey.get('transfers') or [] if r.get('role')=='overnight']
    hotel = (journey.get('selected_hotel') or {}).get('id')
    for today, tomorrow in zip(journey['days'],journey['days'][1:]):
        for name, a,b in [(f"第{today['day']}天末站到酒店", (today.get('places') or [{}])[-1].get('id'),hotel),
                          (f"酒店到第{tomorrow['day']}天首站",hotel,(tomorrow.get('places') or [{}])[0].get('id'))]:
            key = f"第{today['day']}天末站" if b == hotel else f"第{tomorrow['day']}天首站"
            row = next((r for r in rows if a and b and r.get('origin_id')==a and r.get('destination_id')==b
                        and r['title'].startswith(key+' · ') and r.get('status')=='verified'),{})
            yield dict(row.get('carbon') or _leg(None), name=name)


def account(journey, model, counts, links):
    days = len(journey['days'])
    stay = lodging(model, counts, days)
    overnight = list(_overnights(journey))
    reports = []
    for i, plan in enumerate(journey['strategies'],1):
        initial = plan['carbon']['legs']
        legs = [initial[0],dict(links.get('access') or _leg(None),name='城市到达点至首站')]
        legs.extend(initial[1:])
        legs.extend(overnight)
        if counts['include_return']:
            legs.append(dict(links.get('return') or _leg(None),name='末站返程至原出发点'))
        transport = summarize_legs(legs)
        scope = '往返' if counts['include_return'] else '单程'
        gaps = [leg['name'] for leg in legs if not _basis(leg)]
        if transport['status']=='incompatible':
            gaps.append('交通因子口径不一致')
        if stay['status']=='unavailable':
            gaps.append('住宿')
        if counts['nights'] != days-1 or days != model.get('duration_days',days):
            gaps.append('住宿晚数与日程未对齐')
        if (journey.get('unplanned_days') or any(not d.get('places') or d.get('unresolved_places')
                or len(d.get('requested_places') or []) > len(d['places']) for d in journey['days'])):
            gaps.append('日程缺站')
        if stay['status']=='scenario' and any(
                leg.get('unit')!='直接运行' and (leg.get('unit')!='CO₂e' or
                leg.get('boundary')!='transport_passenger_lifecycle_reference') for leg in legs if _basis(leg)):
            gaps.append('交通与住宿核算单位或边界不适合合计')
        record = dict(title=f'方案 {i} · {scope}与住宿', status='partial', carbon=transport, lodging=stay,
                      total_kg=None, low=None, high=None, assumptions=counts, missing_fields=gaps)
        detail = [stay['description']]
        if counts['assumed']:
            defaults = dict(人数=f"{counts['people']} 人", 房间数=f"{counts['rooms']} 间",
                            晚数=f"{counts['nights']} 晚", 往返='原地往返')
            detail.append('默认按'+'、'.join(defaults[k] for k in counts['assumed'])+'估算。可说明单程或往返、几人、几间、住几晚。')
        for leg in legs:
            if leg.get('description'):
                label = leg['description'] + ' ' + leg.get('line','')
            elif _basis(leg):
                label = '车辆直接运行 0' if leg['unit']=='直接运行' else _value(leg)+' kg '+leg['unit']+'/人'
            elif leg.get('status')=='partial':
                label = f"仅已知部分 {leg['known_carbon_kg']:g} kg {leg['unit']}/人"
            else:
                label = '待核实'
            detail.append(leg['name']+' · '+label)
        detail.append('交通取已选组合，另查接驳及返程按可用方式中用时较短者。步行骑行只计车辆直接运行。'
                      '住宿与交通分项相加仅供规划，未计游览、餐饮，不作减排认证或排名。')
        if stay.get('source_ref'):
            detail.append('酒店因子出处 · Hotel stay 第 35 行 · '+stay['source_ref'])
        if gaps:
            description = '仅分项 · '+transport['reason']+'。待核对'+'、'.join(gaps)
        else:
            low,high = (round(transport[k]+stay['per_person_kg'],4) for k in ('low','high'))
            unit = 'CO₂e' if stay['status']=='scenario' else transport['unit']
            record.update(status='scenario', low=low, high=high, unit=unit,
                          total_kg=low if low==high else None)
            description = f"规划情景约 {_value(record)} kg {unit}/人 · 交通 {transport['covered_legs']} 段 · 住宿 {counts['nights']} 晚"
        record.update(description=description, steps=detail)
        reports.append(record)
    return reports
