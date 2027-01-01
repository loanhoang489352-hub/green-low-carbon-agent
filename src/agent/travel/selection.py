"""Resolve a UI choice against this task's provider evidence, never client coordinates."""
from copy import deepcopy
import math
import re
import time


def first_pending_stop(journey):
    """Map verification is not consent; find the earliest stop needing a choice."""
    for day in sorted(journey.get('days') or [], key=lambda d: d.get('day', 0)):
        records = {p.get('place_index'): p for p in (day.get('places') or [])}
        names = day.get('requested_places') or []
        positions = range(1, len(names) + 1) if names else sorted(k for k in records if type(k) is int)
        for index in positions:
            point = records.get(index) or {}
            if point.get('selection_status') == 'user_confirmed' or point.get('provenance') == 'user_constraint':
                continue
            return {'day': day.get('day'), 'place_index': index}
    return None


def selected_point(task, action):
    from .journey import _matches_city, _safe_name
    if (not isinstance(action, dict) or action.get('type') != 'travel_place'
            or set(action) - {'type','task_id','task_version','day','place_index','poi_id'}
            or task.get('status') != 'active'
            or action.get('task_id') != task.get('task_id')
            or type(action.get('task_version')) is not int or action['task_version'] != task.get('version')
            or any(type(action.get(k)) is not int or not 1 <= action[k] <= 90 for k in ('day','place_index'))
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', str(action.get('poi_id') or ''))):
        raise ValueError('stale or invalid place selection')
    journey = (task.get('itinerary') or {}).get('journey') or {}
    if journey.get('task_id') != task['task_id'] or journey.get('task_version') != task['version']:
        raise ValueError('outdated place evidence')
    pending = first_pending_stop(journey)
    if any(day.get('day') == action['day'] and
           any(point.get('place_index') == action['place_index'] and
               (point.get('selection_status') == 'user_confirmed' or point.get('provenance') == 'user_constraint')
               for point in day.get('places') or [])
           for day in journey.get('days') or []):
        raise ValueError('place already confirmed')
    if pending and (action['day'], action['place_index']) > (pending['day'], pending['place_index']):
        raise ValueError('confirm earlier stop first')
    day = next((d for d in journey.get('days', []) if d.get('day') == action['day']), None)
    if not day:
        raise ValueError('day not in current evidence')
    age=time.time()-float(day.get('observed_at',0))
    if not 0 <= age <= 1800:
        raise ValueError('expired provider candidates')
    names = day.get('requested_places') or []
    index = action['place_index']
    if index > len(names):
        raise ValueError('place outside evidence')
    records=[]
    for entry in [*(day.get('places') or []), *(day.get('unresolved_places') or [])]:
        if entry.get('place_index') == index:
            records.extend(entry.get('candidate_alternatives') or [])
            if entry.get('id') and entry.get('candidate_scope') != 'distinct_sites': records.append(entry)
    point = next((p for p in records if p.get('id') == action['poi_id']), None)
    city = day.get('city')
    if not city and journey.get('destination_status') == 'ambiguous' and point:
        city = point.get('city')
    if (not point or point.get('status') != 'verified' or point.get('coordinate_system') != 'gcj02'
            or not _safe_name(point.get('name'))
            or not _matches_city({'adcode':point.get('adcode'),'cityname':point.get('city')},city)):
        raise ValueError('choice not in current provider evidence')
    if any(type(point.get(k)) not in (int,float) or not math.isfinite(point[k]) or abs(point[k]) > limit
           for k,limit in (('lng',180),('lat',85))):
        raise ValueError('invalid provider coordinates')
    result = {k:deepcopy(point[k]) for k in ('id','name','lng','lat','adcode','coordinate_system','status','source','verified_at','address','parent_id') if k in point}
    result.update(city=city,requested_name=names[index-1],place_index=index,
                  provenance='user_confirmation',selection_status='user_confirmed',
                  selection_note='你已从本轮地图候选中确认这个公共地点。')
    return result


def selected_points_batch(task, action):
    """Wave 11: Validate a 1-shot batch of pending stop confirmations against current provider evidence."""
    if (not isinstance(action, dict) or action.get('type') != 'travel_place_batch'
            or set(action) - {'type', 'task_id', 'task_version', 'choices'}
            or task.get('status') != 'active'
            or action.get('task_id') != task.get('task_id')
            or type(action.get('task_version')) is not int or action['task_version'] != task.get('version')):
        raise ValueError('stale or invalid batch place selection')
    raw_choices = action.get('choices')
    if not isinstance(raw_choices, list) or not (1 <= len(raw_choices) <= 12):
        raise ValueError('invalid batch choices count')
    sim_task = deepcopy(task)
    confirmed = []
    for item in raw_choices:
        if not isinstance(item, dict) or set(item) - {'day', 'place_index', 'poi_id'}:
            raise ValueError('invalid batch choice item')
        single = {
            'type': 'travel_place',
            'task_id': action['task_id'],
            'task_version': action['task_version'],
            'day': item.get('day'),
            'place_index': item.get('place_index'),
            'poi_id': item.get('poi_id'),
        }
        pt = selected_point(sim_task, single)
        # Advance simulated journey state so sequential pending check passes for subsequent stops
        j_days = ((sim_task.get('itinerary') or {}).get('journey') or {}).get('days') or []
        for jd in j_days:
            if jd.get('day') == single['day']:
                placed = False
                for p in jd.get('places') or []:
                    if p.get('place_index') == single['place_index']:
                        p['selection_status'] = 'user_confirmed'
                        placed = True
                if not placed:
                    jd.setdefault('places', []).append({
                        'place_index': single['place_index'],
                        'selection_status': 'user_confirmed',
                    })
        pt['day'] = single['day']
        confirmed.append(pt)
    return confirmed


def selection_demand(state, action, *, user_id, conversation_id):
    from agent.routing.demand import Demand
    task = (state.get('task_envelopes') or {}).get('travel') or {}
    if (state.get('active_domain') != 'travel' or task.get('user_id') != str(user_id)
            or task.get('conversation_id') != str(conversation_id)):
        raise ValueError('selection outside current owned travel task')
    if isinstance(action, dict) and action.get('type') == 'travel_hotel':
        if (set(action) != {'type', 'task_id', 'task_version', 'hotel_id'}
                or action.get('task_id') != task.get('task_id')
                or action.get('task_version') != task.get('version')
                or type(action.get('task_version')) is not int):
            raise ValueError('stale or invalid hotel selection')
        journey = (task.get('itinerary') or {}).get('journey') or {}
        if journey.get('task_id') != task['task_id'] or journey.get('task_version') != task['version']:
            raise ValueError('outdated hotel evidence')
        if first_pending_stop(journey):
            raise ValueError('confirm stops before choosing accommodation')
        hotel = next((item for item in journey.get('hotels') or []
                      if isinstance(item, dict) and item.get('id') == action.get('hotel_id')
                      and item.get('status') == 'verified' and item.get('source') == '高德地点检索 API'), None)
        if hotel is None:
            raise ValueError('hotel not in current provider evidence')
        from agent.travel.request import normalize_city
        city = (task.get('itinerary') or {}).get('base_city')
        if normalize_city(hotel.get('city'))[0] != normalize_city(city)[0]:
            raise ValueError('hotel city mismatch')
        patch = {'op': 'select_hotel', 'selection': deepcopy(action),
                 'base_task_id': task['task_id'], 'base_version': task['version'],
                 'user_id': str(user_id), 'conversation_id': str(conversation_id)}
        return Demand(domain='travel', act='update', intent='travel_planning', relation='continue',
            rule='itinerary_hotel_choice', message='确认住宿候选：' + hotel['name'], itinerary_change=patch)
    if isinstance(action, dict) and action.get('type') == 'travel_place_batch':
        points = selected_points_batch(task, action)
        patch = {
            'op': 'select_poi_batch',
            'selection': deepcopy(action),
            'base_task_id': task['task_id'],
            'base_version': task['version'],
            'user_id': str(user_id),
            'conversation_id': str(conversation_id),
        }
        names_preview = '、'.join(p['name'] for p in points[:4]) + ('等' if len(points) > 4 else '')
        return Demand(
            domain='travel', act='update', intent='travel_planning', relation='continue',
            rule='itinerary_candidate_choice',
            message=f'一键确认全部推荐站点（共{len(points)}站）：{names_preview}',
            itinerary_change=patch,
        )
    point = selected_point(task,action)
    patch={'op':'select_poi','selection':deepcopy(action),'base_task_id':task['task_id'],
           'base_version':task['version'],'user_id':str(user_id),'conversation_id':str(conversation_id)}
    return Demand(domain='travel',act='update',intent='travel_planning',relation='continue',
        rule='itinerary_candidate_choice',message='确认公共地点：'+point['name'],itinerary_change=patch)
