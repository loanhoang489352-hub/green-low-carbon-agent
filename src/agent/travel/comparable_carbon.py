"""Per-passenger planning scenarios. Never convert gases or rank missing data."""
from __future__ import annotations

import math
from collections import defaultdict


def _number(value):
    return type(value) in (int, float) and 0 <= value <= 1e8 and math.isfinite(value)


def _leg(route):
    """Keep zero, ranges, and absent data distinct even for older snapshots."""
    if not route:
        return dict(status='unavailable', reason='路段尚未核实')
    amount = route.get('carbon_kg')
    if route.get('type') in ('步行', '骑行') and _number(amount) and amount == 0:
        return dict(status='point', low=0., high=0., carbon_kg=0., unit='直接运行',
                    boundary='direct_vehicle_operation_only', reason='仅计车辆直接运行')
    unit = str(route.get('carbon_unit') or '').replace('₂','2').lower()
    gas = {'kgco2/人次':'CO₂', 'kgco2e/人次':'CO₂e'}.get(unit)
    if not gas:
        return dict(status='unavailable', reason='缺少每人次排放单位或适用分段数据')
    assessment = dict(unit=gas, boundary=route.get('carbon_boundary'),
                      factor_version=route.get('carbon_factor_version'),
                      source_ref=route.get('carbon_factor_source'))
    if route.get('carbon_status') == 'partial':
        if _number(route.get('known_carbon_kg')):
            return dict(assessment, status='partial', known_carbon_kg=route['known_carbon_kg'],
                        reason=route.get('carbon_note') or '部分里程未计入')
        return dict(status='unavailable', reason='缺少已核实分段里程')
    interval = route.get('carbon_kg_range')
    if interval is None and _number(amount):
        interval = dict(low=amount, high=amount)
    if isinstance(interval, dict):
        low, high = interval.get('low'), interval.get('high')
        if _number(low) and _number(high) and low <= high:
            # A composition midpoint is for the legacy route score only.
            if low < high or amount is None:
                return dict(assessment, status='range', low=low, high=high, reason='分段里程或方式不全')
            if _number(amount) and amount == low:
                return dict(assessment, status='point', low=low, high=high, carbon_kg=amount)
    return dict(status='unavailable', reason='缺少有效分段排放值或区间')


def _basis(leg):
    if leg['status'] not in ('point', 'range'):
        return None
    if leg['unit'] == '直接运行':
        return ('直接运行',)
    key = tuple(leg.get(k) for k in ('unit', 'boundary', 'factor_version', 'source_ref'))
    return key if all(isinstance(v, str) and v.strip() for v in key) else None


def _value(leg):
    low, high = leg['low'], leg['high']
    def fmt(value):
        if 0 < value < 0.0001:
            return '<0.0001'
        return f'{value:.2f}' if value == round(value, 2) else f'{value:.4f}'.rstrip('0').rstrip('.')
    return fmt(low) if low == high else f'{fmt(low)}–{fmt(high)}'


def route_label(route):
    leg = _leg(route)
    if leg['status'] == 'unavailable':
        return f"碳量待核实（{leg['reason']}）"
    if leg['status'] == 'partial':
        return f"已知部分约 {leg['known_carbon_kg']:g} 千克{leg['unit']}/人次（{leg['reason']}）"
    if leg['unit'] == '直接运行':
        return '车辆直接运行排放 0'
    label = '情景范围' if leg['status'] == 'range' else '情景估算'
    calculation = route.get('carbon_calculation') or {}
    modes = {t.get('mode') for t in calculation.get('terms') or [] if isinstance(t, dict)}
    if 'taxi' in modes:
        label += '，接驳按柴油出租车'
    if 'high_speed_rail' in modes:
        label += '，高铁按北京均值'
    if 'rail_conventional' in modes:
        label += '，普铁按综合客运'
    residual = calculation.get('distance_residual_km')
    if calculation.get('method') == 'segment_sum' and type(residual) in (int, float) and abs(residual) >= .001:
        label += f'，总分里程差 {abs(residual):.3f} 公里'
    if not _basis(leg):
        label += '，因子依据不全'
    return f"{_value(leg)}千克{leg['unit']}/人次（{label}）"


def _groups(routes):
    groups = defaultdict(list)
    for route in routes:
        leg = _leg(route)
        basis = _basis(leg)
        if basis and route.get('recommendation_eligible') is not False:
            groups[basis].append((route, leg))
    return groups


def _winner(rows):
    ordered = sorted(rows, key=lambda pair:(pair[1]['high'], pair[1]['low']))
    route, best = ordered[0]
    if any(best['high'] >= leg['low'] for _,leg in ordered[1:]):
        return None
    return route


def choose_carbon(routes):
    """For arrival choices only compare peers with a matching accounting basis."""
    for rows in sorted(_groups(routes).values(), key=len, reverse=True):
        if len(rows) >= 2:
            winner = _winner(rows)
            if winner:
                return winner
    return None


def carbon_choices(segments):
    """A carbon priority requires at least one actual within-basis comparison."""
    chosen, compared, excluded = [], [], 0
    issue = '同口径候选不足两条'
    for index, (_, routes) in enumerate(segments, 1):
        if not routes:
            return None, '仍有路段未核实'
        groups = _groups(routes)
        winner = choose_carbon(routes)
        if winner:
            compared.append(str(index))
            excluded += len(routes) - len(groups[_basis(_leg(winner))])
            chosen.append(winner)
        else:
            if not groups:
                issue = '部分路段缺少完整排放依据'
            elif any(len(rows) >= 2 for rows in groups.values()):
                issue = '情景区间重叠或相同，无法判定更低'
            elif len(groups) > 1:
                issue = '同段候选口径不同，保留分段值'
            chosen.append(min(routes, key=lambda r:r['duration_min']))
    if not compared:
        return None, issue
    details = []
    if len(compared) < len(segments):
        details.append('仅第' + '、'.join(compared) + '段按同口径比较，其余按时间')
    if excluded:
        details.append(f'另有{excluded}条口径或依据不符，未参与碳排比较')
    return chosen, '，'.join(details)


def footprint(segments, chosen):
    record = _complete_legs(segments, chosen)
    # A partially measured train route must stay visible even when the only
    # complete legs are walks. Its known emissions are never used as a total.
    partial = [
        f"第{i}段已知部分约 {leg['known_carbon_kg']:g} kg {leg['unit']}/人次"
        for i, leg in enumerate(record['legs'], 1) if leg['status'] == 'partial'
    ]
    if partial:
        record['reason'] = '，'.join(partial[:2]) + '，全程无法合计。' + record['reason']
    return record


def _complete_legs(segments, chosen):
    legs = [dict(_leg(route), name=name) for (name,_),route in zip(segments,chosen)]
    return summarize_legs(legs)


def summarize_legs(legs):
    verified = [leg for leg in legs if _basis(leg)]
    bases = {_basis(leg) for leg in verified} - {('直接运行',)}
    record = dict(covered_legs=len(verified), required_legs=len(legs), legs=legs,
                  total_kg=None, low=None, high=None, unit=None)
    if not verified:
        return dict(record, status='unavailable', reason='碳排缺项，暂不能合计')
    if len(bases) > 1:
        return dict(record, status='incompatible', reason='碳排口径不同，分段列示')
    unit = next(iter(bases))[0] if bases else '直接运行'
    partial = len(verified) < len(legs)
    status = 'partial' if partial else 'range' if any(l['status']=='range' for l in verified) else 'point'
    low = round(sum(l['low'] for l in verified), 4)
    high = round(sum(l['high'] for l in verified), 4)
    record.update(status=status, low=low, high=high, unit=unit,
                  total_kg=low if status=='point' else None)
    scope = f"碳排缺项，仅 {len(verified)}/{len(legs)} 段" if partial else '已查段'
    if unit == '直接运行':
        record['reason'] = scope + '车辆直接运行排放 0'
    else:
        kind = '情景范围' if status == 'range' or low != high else '情景估算'
        record['reason'] = f"{scope}{kind} {_value(record)} kg {unit}/人次"
    return record


def compare_common(results):
    """Show a delta only over the same measured legs with non-overlapping bounds."""
    for other in results[1:]:
        common = [(a,b) for a,b in zip(results[0]['carbon']['legs'], other['carbon']['legs'])
                  if a['name'] == b['name'] and _basis(a) and _basis(a) == _basis(b)
                  and a['unit'] != '直接运行']
        if not common or len({_basis(a) for a,b in common}) != 1:
            continue
        lo = round(sum(b['low'] - a['high'] for a,b in common), 4)
        hi = round(sum(b['high'] - a['low'] for a,b in common), 4)
        if lo <= 0 <= hi:
            continue
        difference = _value(dict(low=min(abs(lo), abs(hi)), high=max(abs(lo), abs(hi))))
        unit = common[0][0]['unit']
        names = '、'.join('第'+str(i)+'段' for i,leg in enumerate(other['carbon']['legs'],1)
                          if any(leg is b for a,b in common))
        other['description'] += (f" · 仅比{names}，较方案1估算{'多' if lo > 0 else '少'}"
                                 f" {difference} kg {unit}/人次")
