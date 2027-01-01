"""Compare fixed-order, provider-backed itineraries without inventing connections."""
import math
from .mode_constraint import MODE_TYPES, normalize_mode
from .comparable_carbon import carbon_choices, compare_common, footprint, route_label


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def changes(route):
    if route.get('type') in ('步行', '骑行', '自驾'):
        return 0
    if type(route.get('transfer_count')) is int and route['transfer_count'] >= 0:
        return route['transfer_count']
    rides = sum(leg.get('mode') in ('transit','rail','taxi') for leg in route.get('journey_legs') or [])
    return rides-1 if rides else None


def summary(route):
    return ' · '.join([route['type'], f"{route['duration_min']:g} 分钟", route_label(route)])


def eligible(routes, mode):
    items = [r for r in routes if isinstance(r, dict) and isinstance(r.get('type'),str)
             and r.get('recommendation_eligible') is not False
             and (mode == 'all' or r['type'] in MODE_TYPES[mode])
             and number(r.get('duration_min')) and number(r.get('distance_km'))
             and (mode == 'driving' or r.get('type') != '自驾')]
    short = any(r['type']=='步行' and r['distance_km'] <= .5 for r in items)
    return [r for r in items if r['type']!='骑行' or not short and r['distance_km'] <= 8]


def measured_segments(journey, mode):
    arrival = journey.get('arrival_plan') or {}
    if arrival:
        yield '单程到达目的城市', eligible(arrival.get('routes', []), mode) if arrival.get('status')=='verified' else []
    for day in journey['days']:
        legs = {(leg['origin'], leg['destination']):leg for leg in day.get('legs') or [] if leg.get('status')=='verified'}
        points = sorted(day.get('places') or [], key=lambda p:p.get('place_index',0))
        for start, end in zip(points,points[1:]):
            leg = legs.get((start['id'], end['id'])) or {}
            yield f"第{day['day']}天 {start['name']} → {end['name']}", eligible(leg.get('routes', []), mode)


def _identity(route):
    if not route:
        return ()
    return (route['type'], str(route.get('line') or ''), route['duration_min'], route.get('distance_km'))


def _choose(segments, field, diagnostics=None):
    from .objectives import walking_km
    if field == 'carbon':
        routes, reason = carbon_choices(segments)
        if diagnostics is not None and reason:
            diagnostics['reason'] = reason
        return routes
    chosen = []
    for name, routes in segments:
        if not routes:
            chosen.append(None)
            continue
        def value(route):
            if field == 'changes':
                return changes(route)
            if field == 'walk':
                return walking_km(route)
            if field == 'fare' and name == '单程到达目的城市':
                return route.get('cost_yuan')
            return route['duration_min']
        ranked = [(value(r), r['duration_min'], r) for r in routes]
        valid = [row for row in ranked if number(row[0])]
        if not valid:
            return None
        chosen.append(min(valid, key=lambda row: row[:2])[2])
    if field == 'fare' and (segments[0][0] != '单程到达目的城市' or not chosen[0]):
        return None
    return chosen if any(chosen) else None


def _alternative(segments, baseline):
    """One real substitution, preferring a local connection over another long haul."""
    options = []
    for i, ((name, routes), current) in enumerate(zip(segments, baseline)):
        if not current:
            continue
        for route in routes:
            if _identity(route) == _identity(current):
                continue
            extra = route['duration_min'] - current['duration_min']
            if extra > max(20, current['duration_min'] * .35):
                continue
            if route['type'] == current['type'] and route.get('line') == current.get('line'):
                continue
            options.append(((name == '单程到达目的城市', extra), i, route))
    if not options:
        return None
    _, index, replacement = min(options, key=lambda item: item[0])
    return baseline[:index] + [replacement] + baseline[index+1:]


def _describe(segments, chosen, label):
    from .objectives import walking_km
    available = [r for r in chosen if r]
    metrics = [f"覆盖 {len(available)}/{len(segments)} 段", f"乘行约 {sum(r['duration_min'] for r in available):.0f} 分钟"]
    if segments[0][0] == '单程到达目的城市' and chosen[0]:
        fare = chosen[0].get('cost_yuan')
        if number(fare):
            metrics.append(f'跨城票价参考 {fare:g} 元')
    carbon = footprint(segments, chosen)
    metrics.append(carbon['reason'])
    if all(changes(r) is not None for r in available):
        metrics.append(f"段内换乘 {sum(changes(r) for r in available)} 次")
    walks = [walking_km(r) for r in available]
    if all(number(km) for km in walks):
        metrics.append(f'已查步行 {sum(walks):.2f} 公里')
    lines = [name+' · '+(summary(r)+' · '+str(r.get('line') or '')[:120] if r else '暂无合适交通')
             for (name,_),r in zip(segments,chosen)]
    return dict(title=label, description=' · '.join(metrics), steps=lines, carbon=carbon)


def _reorder_after_observation(options, segments, baseline, decider, trace):
    from .objectives import walking_km
    from agent.turn_runtime import domain_tool
    if not decider or len(options)<2:
        return options
    useful = []
    for goal, _ in options:
        if goal=='alternative':
            if _alternative(segments,baseline):
                useful.append(goal)
            continue
        for i, (_,routes) in enumerate(segments):
            if not baseline[i] or goal=='fare' and i>0:
                continue
            measure = walking_km if goal=='walk' else lambda r:r.get('cost_yuan')
            values = [measure(r) for r in routes if number(measure(r))]
            current = measure(baseline[i])
            if values and number(current) and min(values)<current:
                useful.append(goal)
                break
    if len(useful)<2:
        return options
    observation = dict(distinct=1, segments=len(segments), alternatives=sum(max(0,len(rs)-1) for _,rs in segments),
                       preference=next((goal for goal,origin in options if origin=='model_if_single'),None))
    choice = domain_tool('compare.replan',decider.replan_comparison,useful,observation)
    if choice not in useful:
        return options
    if trace is not None:
        trace.add('react','根据已核验走法重新选择比较目标',{
            'summary':'初次比较只得到一组，模型根据可选路线的差异重新决定比较顺序。',
            'public_args':dict(observation,allowed=useful,decision=choice)})
    return [(choice,'model_replan')]+[pair for pair in options if pair[0]!=choice]


def compare(journey, model, *, trace=None):
    from agent.turn_runtime import domain_tool
    from .objectives import LABELS, followups, policy
    mode = normalize_mode((model.get('route_preferences') or {}).get('mode','all'))
    segments = list(measured_segments(journey, mode))
    if not segments or not any(routes for _, routes in segments):
        return []
    result, checked, log = {}, set(), []
    baseline = None

    def evaluate(field, origin):
        nonlocal baseline
        checked.add(field)
        diagnostics = {}
        if field == 'alternative':
            chosen = domain_tool('compare.alternative', _alternative, segments, baseline)
        else:
            chosen = domain_tool('compare.' + field, _choose, segments, field, diagnostics)
        label = LABELS[field]
        outcome = '缺少同口径数据'
        if chosen:
            identity = tuple(_identity(r) for r in chosen)
            if identity in result:
                result[identity]['title'] += ' / ' + label
                outcome = '与已有组合相同，已合并'
            else:
                if baseline is None:
                    baseline = chosen
                result[identity] = _describe(segments, chosen, label)
                outcome = '新增组合'
            if diagnostics.get('reason'):
                result[identity]['description'] += ' · ' + diagnostics['reason']
        log.append({'action':field, 'origin':origin, 'result':outcome, **diagnostics})

    for field, origin in policy(model):
        evaluate(field, origin)
    # A single candidate is an observation, not a reason to relabel it.
    if len(result) == 1 and baseline is not None:
        from agent.turn_runtime import runtime
        from agent.loop.deciders import ModelDecider
        options = list(followups(model, checked, intercity=bool(journey.get('arrival_plan'))))
        decider = getattr(runtime().loop,'decider',None)
        if isinstance(decider,ModelDecider):
            options = _reorder_after_observation(options,segments,baseline,decider,trace)
        for field, origin in options:
            if trace is not None:
                trace.add('react', '仅有一组走法，调整比较计划', {
                    'summary': f'已核验的组合重合或缺少数据，追加{LABELS[field]}比较。',
                    'public_args': {'distinct_before': 1, 'next': field, 'origin': origin}})
            evaluate(field, origin)
            if len(result) >= 2:
                break
    if trace is not None:
        trace.add('react', '按已确认路线比较交通方案', {
            'summary': f'比较了 {len(log)} 个目标，得到 {len(result)} 组不同走法。'
                       + ('没有找到第二组适合当前条件的路线。' if len(result)==1 else ''),
            'public_args': {'checks':log, 'distinct':len(result)}})
    items = list(result.values())
    compare_common(items)
    return items


def _rail_point(name, coord, adcode, hotel):
    from .journey import _matches_city, _straight_line_m
    import re
    if not isinstance(coord, str) or not re.fullmatch(
            r'\s*-?\d+(?:\.\d+)?(?:\s*,\s*|\s+)-?\d+(?:\.\d+)?\s*', coord):
        return None
    if adcode and not _matches_city({'adcode': adcode, 'cityname':hotel['city']}, hotel['city']):
        return None
    lng, lat = map(float, coord.replace(',', ' ').split())
    if not (-180 <= lng <= 180 and -90 <= lat <= 90):
        return None
    if not all(number(hotel.get(key)) for key in ('lng','lat')):
        return None
    if _straight_line_m(lng, lat, hotel['lng'], hotel['lat']) > 50000:
        return None
    return dict(name=name, id='rail-arrival', lng=lng, lat=lat, city=hotel['city'], adcode=adcode)


def station(journey, hotel, budget=None):
    """Use the final rail leg only. Never infer a station from the city name."""
    import os
    import re
    from .journey import _matches_city, _StopBatch
    arrival = journey.get('arrival_plan') or {}
    if arrival.get('status') != 'verified':
        return
    missing = None
    for route in arrival.get('routes', []):
        if route.get('recommendation_eligible') is False:
            continue
        rails = [leg for leg in route.get('journey_legs') or [] if leg.get('mode')=='rail']
        if not rails:
            continue
        leg = rails[-1]
        name = leg.get('arrival_stop')
        if not isinstance(name, str) or not re.fullmatch(r'[\u3400-\u9fffA-Za-z0-9·]{2,40}', name):
            continue
        adcode = str(leg.get('arrival_adcode') or '')
        if adcode and not _matches_city({'adcode':adcode,'cityname':hotel['city']}, hotel['city']):
            continue
        coord = leg.get('destination_coord')
        if coord:
            point = _rail_point(name, coord, adcode, hotel)
            if point:
                return point
        elif not missing:
            missing = name if name.endswith('站') else name + '站'
    key = os.environ.get('GAODE_API_KEY')
    if not (key and missing and budget and not budget.reason):
        return
    try:
        payload = budget.request('/v3/place/text', dict(key=key, keywords=missing, city=hotel['city'],
                                 types='150200', citylimit='true', offset=10, page=1))
    except (_StopBatch, OSError, ValueError):
        return
    if not isinstance(payload, dict) or payload.get('status') != '1':
        return
    candidates = [p for p in (payload.get('pois') or []) if isinstance(p, dict)
                  and p.get('name') == missing and p.get('id')
                  and str(p.get('typecode') or '').startswith('1502') and _matches_city(p, hotel['city'])]
    if len(candidates) == 1:
        poi = candidates[0]
        return _rail_point(missing, poi.get('location'), str(poi.get('adcode')), hotel)


def transfers(journey, model, budget):
    from .journey import _city, _route, _StopBatch, MAX_HTTP
    from agent.provider_runtime import RUN_STOP_ERRORS
    from agent.trace import JobCancelled
    hotel = model.get('selected_hotel') or {}
    if hotel.get('status') != 'verified' or not all(k in hotel for k in ('id','name','city','lng','lat','adcode')):
        return []
    mode = normalize_mode((model.get('route_preferences') or {}).get('mode','all'))
    pairs = []
    rail = None
    days = journey['days']
    for today, tomorrow in zip(days,days[1:]):
        if today['places'] and tomorrow['places']:
            pairs.extend([(f"第{today['day']}天末站",today['places'][-1],hotel),
                          (f"第{tomorrow['day']}天首站",hotel,tomorrow['places'][0])])
    # Even the station lookup must wait until the required overnight legs.
    pairs.append(None)
    rows = []
    calls = 0
    for pair in pairs:
        if pair is None:
            if calls >= 3:
                continue
            rail = station(journey,hotel,budget)
            if not rail:
                continue
            pair = ('铁路到站备选',rail,hotel)
        label,start,end = pair
        title = label+' · '+start['name']+' → '+end['name']
        row = dict(title=title, description='尚未核验，未计入合计',
                   role='rail_alternative' if start is rail else 'overnight',
                   origin_id=start['id'], destination_id=end['id'])
        rows.append(row)
        if (calls >= 3 or budget.reason or budget.calls >= MAX_HTTP or
                _city(start.get('city')) != _city(end.get('city')) or start['name']==end['name']):
            continue
        try:
            calls += 1
            if getattr(budget,'prioritize_connections',False):
                from .trip_carbon import _connector
                route = _connector(start,end,budget,mode,False)
                candidates = [route] if route else []
            else:
                leg = _route(start,end,hotel['city'],budget,mode=mode)
                candidates = eligible(leg['routes'],mode) if leg.get('status')=='verified' else []
            if candidates:
                route = min(candidates,key=lambda r:r['duration_min'])
                from .comparable_carbon import _leg
                row['carbon'] = _leg(route)
                row.update(description=summary(route), steps=[str(s)[:160] for s in (route.get('steps') or [route.get('line')])[:12] if s],
                           status='verified')
        except (JobCancelled, *RUN_STOP_ERRORS):
            raise
        except _StopBatch:
            continue
        except (ValueError, TypeError, KeyError, OSError, RuntimeError):
            row['description'] = '接驳服务暂不可用，未计入合计'
    return rows

