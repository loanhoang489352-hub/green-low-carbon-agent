"""Evidence-bound daily mobility eligibility and two-ended access combinations.

No booking service, inferred timetable or new recommendation weights. Provider
I/O is injected by the caller and bounded there; this module is deterministic.
"""
from copy import deepcopy
import hashlib
import math
import json
from pathlib import Path

from .request import normalize_city


def access_enabled():
    try:
        value=json.loads((Path(__file__).resolve().parents[3]/'config/travel_mobility.json').read_text(encoding='utf-8'))
        return value.get('version')=='M1-20261115' and value.get('access_combinations') is True
    except (OSError,ValueError,TypeError,AttributeError):
        return False


def scope(origin_city, destination_city):
    a, ac = normalize_city(origin_city)
    b, bc = normalize_city(destination_city)
    if not a or not b:
        return 'unknown'
    if ac == bc:
        return 'local'
    return 'cross_province' if ac[:2] != bc[:2] else 'intercity'


def apply_eligibility(routes, travel_scope, mode='all'):
    for route in routes:
        if route.get('composition'):
            continue
        excluded = travel_scope == 'cross_province' and mode == 'all' and route.get('type') in ('骑行', '步行')
        route['recommendation_eligible'] = not excluded
        route['recommendation_note'] = ('跨省普通出行不默认推荐全程步行/骑行；如需骑游或徒步请明确选择。'
                                        if excluded else '')
    return routes


def _num(value):
    try:
        result = float(value) if not isinstance(value, bool) else None
        return result if result is not None and math.isfinite(result) and result >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _coord(value):
    if not isinstance(value, str):
        return None
    try:
        parts=value.split(',')
        if len(parts)!=2:return None
        a,b=map(float,parts)
        return value if math.isfinite(a) and math.isfinite(b) and -180<=a<=180 and -90<=b<=90 else None
    except (ValueError,TypeError,OverflowError):
        return None


def describe_transit(segments):
    """Copy the chosen busline only; source alternatives are not successive legs."""
    result=[]
    for segment in segments:
        walk=segment.get('walking') or {}
        if walk:
            steps=walk.get('steps') or []
            geometry=[s['polyline'] for s in steps if isinstance(s.get('polyline'),str) and s['polyline']]
            distance=_num(walk.get('distance'))
            if distance is None and steps:
                amounts=[_num(s.get('distance')) for s in steps]
                distance=sum(amounts) if all(x is not None for x in amounts) else None
            duration=_num(walk.get('duration'))
            result.append({'mode':'walking','type':'步行','line':'步行接驳','role':'transfer',
                           'distance_km':distance/1000 if distance is not None else None,
                           'duration_min':duration/60 if duration is not None else None,
                           'origin_coord':geometry[0].split(';')[0] if geometry else None,
                           'destination_coord':geometry[-1].split(';')[-1] if geometry else None,
                           'geometry_segments':geometry,
                           'steps':[s.get('instruction') for s in steps if isinstance(s.get('instruction'),str)]})
        for key in ('bus','metro','railway','taxi'):
            payload=segment.get(key) or {}
            lines=payload.get('buslines') or []
            payload=lines[0] if lines else payload
            if not payload:continue
            departure=payload.get('departure_stop') or {};arrival=payload.get('arrival_stop') or {}
            name=payload.get('name') or payload.get('trip') or {'bus':'公交','metro':'地铁','railway':'铁路','taxi':'出租车'}[key]
            distance=_num(payload.get('distance'));duration=_num(payload.get('duration'))
            polyline=payload.get('polyline')
            result.append({'mode':'rail' if key=='railway' else 'taxi' if key=='taxi' else 'transit',
                           'type':str(name),'line':str(name),'role':'trunk',
                           'boarding_stop':departure.get('name') if isinstance(departure,dict) else None,
                           'arrival_stop':arrival.get('name') if isinstance(arrival,dict) else None,
                           'origin_coord':departure.get('location') if isinstance(departure,dict) else None,
                           'destination_coord':arrival.get('location') if isinstance(arrival,dict) else None,
                           **({'arrival_adcode':str(arrival['adcode'])} if key == 'railway'
                              and isinstance(arrival, dict) and arrival.get('adcode') else {}),
                           'distance_km':distance/1000 if distance is not None else None,
                           'duration_min':duration/60 if duration is not None else None,
                           'geometry_segments':[polyline] if isinstance(polyline,str) and polyline else [],
                           'verification_status':'provider_route_not_ticket_or_connection_verified' if key=='railway' else 'provider_observed'})
    if result and result[0]['mode']=='walking':result[0]['role']='access'
    if len(result)>1 and result[-1]['mode']=='walking':result[-1]['role']='egress'
    return result


def build_access_options(base, lookup):
    """At most two real lookups, then at most three evidence-derived candidates."""
    legs=base.get('journey_legs') or []
    if not legs or not any(x.get('mode')=='transit' for x in legs) or any(x.get('mode') in ('rail','taxi') for x in legs):
        return []
    replacements={}
    for index in (0,len(legs)-1):
        leg=legs[index]
        if leg.get('mode')!='walking' or leg.get('role') not in ('access','egress'):continue
        # The adjacent provider segment binds the stop to its walking access.
        # A station centroid is not its entrance; do not fabricate that connector.
        neighbor=legs[index+1] if index==0 and len(legs)>1 else legs[index-1] if index>0 else {}
        station=neighbor.get('origin_coord') if index==0 else neighbor.get('destination_coord')
        join=leg.get('destination_coord') if index==0 else leg.get('origin_coord')
        if not _coord(station) or not _coord(join):continue
        origin,destination=leg.get('origin_coord'),leg.get('destination_coord')
        if not _coord(origin) or not _coord(destination) or origin==destination:continue
        if _num(leg.get('distance_km')) is None or _num(leg.get('duration_min')) is None:continue
        found=lookup(origin,destination)
        if not isinstance(found,dict) or any(_num(found.get(k)) is None for k in ('distance_km','duration_min')):continue
        geometry=found.get('geometry_segments') or ([found['polyline']] if found.get('polyline') else [])
        if not geometry or not _coord(geometry[0].split(';')[0]) or not _coord(geometry[-1].split(';')[-1]):continue
        exact = (tuple(map(float,geometry[0].split(';')[0].split(',')))==tuple(map(float,origin.split(','))) and
                 tuple(map(float,geometry[-1].split(';')[-1].split(',')))==tuple(map(float,destination.split(','))))
        bound = found.get('query_origin')==origin and found.get('query_destination')==destination
        if not exact and not bound:continue
        replacements[index]={**deepcopy(found),'mode':'cycling','type':'骑行接驳','line':'骑行接驳',
                             'role':leg['role'],'origin_coord':origin,'destination_coord':destination,
                             'geometry_segments':geometry,'verification_status':'route_observed_bike_availability_unknown'}
    if not replacements:return []
    subsets=[(k,) for k in replacements]
    if len(replacements)==2:subsets.append(tuple(replacements))
    output=[]
    for selected in subsets:
        distance=_num(base.get('route_distance_raw_km',base.get('distance_km')))
        duration=_num(base.get('duration_min'))
        if distance is None or duration is None:continue
        newlegs=deepcopy(legs)
        for index in selected:
            original=newlegs[index];replacement=replacements[index]
            distance+=replacement.get('route_distance_raw_km',replacement['distance_km'])-original['distance_km']
            duration+=replacement['duration_min']-original['duration_min'];newlegs[index]=deepcopy(replacement)
        if not math.isfinite(distance) or not math.isfinite(duration) or distance<0 or duration<0:continue
        route=deepcopy(base)
        label='骑行接驳＋公共交通' if len(selected)==1 else '双端骑行＋公共交通'
        route.update(type=label,journey_legs=newlegs,distance_km=None,route_distance_raw_km=None,
                     duration_min=None,known_distance_km=round(distance,3),known_duration_min=round(duration,2),
                     cost_yuan=None,fare_status='bike_rental_unknown',
                     cost_note='公共交通票价沿原查询；共享单车租费与车辆可用性未核验，未合计总价。',
                     route_source='基于真实公交方案与独立骑行接驳路线组合，非提供商原始完整方案',
                     composition={'status':'derived_from_provider','replaced_ends':[legs[k]['role'] for k in selected],
                                  'bike_availability':'unknown','connection_status':'parking_and_station_connection_unknown',
                                  'total_status':'partial_known_legs_only'},
                     line=' → '.join(x.get('line') or x.get('type') or '路段' for x in newlegs),
                     steps=[str(step) for x in newlegs for step in (x.get('steps') or [x.get('line') or x.get('type')]) if step],
                     geometry_segments=[g for x in newlegs for g in x.get('geometry_segments',[])],
                     recommendation_eligible=False,recommendation_note='组合候选：共享单车可用性、进站换乘与额外耗时待确认；不参与当前默认推荐。')
        route['polyline']=';'.join(route['geometry_segments'])
        route['id']='access-'+hashlib.sha256(str((base.get('line'),selected)).encode()).hexdigest()[:12]
        # A zero direct-operation cycling leg replaces a zero walking term;
        # retain bus/metro factors without inventing lifecycle bike emissions.
        calc=route.get('carbon_calculation') or {};terms=calc.get('terms') or []
        if route.get('carbon_kg') is not None and terms:
            valid=True
            walk_indices=[i for i,t in enumerate(terms) if t.get('mode')=='walk']
            for index in selected:
                term_index=walk_indices[0] if index==0 and walk_indices else walk_indices[-1] if walk_indices else None
                if term_index is None or terms[term_index].get('factor')!=0:valid=False;break
                terms[term_index].update(mode='cycling',distance_km=replacements[index].get('route_distance_raw_km',replacements[index]['distance_km']),emission_kg=0)
            if valid:
                calc['covered_distance_km']=sum(t['distance_km'] for t in terms)
                calc['distance_residual_km']=max(0,distance-calc['covered_distance_km'])
                route['carbon_assumptions']=list(route.get('carbon_assumptions') or [])+['骑行接驳只按车辆直接运行零排放边界；未计车辆生产与运维。']
            else:
                route.update(carbon_kg=None,carbon_status='unknown',carbon_calculation=None)
        route['known_carbon_kg']=route.get('carbon_kg')
        route['carbon_kg']=None
        route['carbon_kg_range']=None
        route['carbon_note']='仅对已查询接驳和公交路段有情景小计；停车/站内衔接未齐备，不给完整总量。'
        output.append(route)
    return output
