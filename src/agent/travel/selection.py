"""Resolve a UI choice against this task's provider evidence, never client coordinates."""
from copy import deepcopy
import math
import re
import time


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
            if entry.get('id'): records.append(entry)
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
    result = {k:deepcopy(point[k]) for k in ('id','name','lng','lat','adcode','coordinate_system','status','source','verified_at','address') if k in point}
    result.update(city=city,requested_name=names[index-1],place_index=index,
                  provenance='user_confirmation',selection_status='user_confirmed',
                  selection_note='你已从本轮地图候选中确认这个公共地点。')
    return result


def selection_demand(state, action, *, user_id, conversation_id):
    from agent.routing.demand import Demand
    task = (state.get('task_envelopes') or {}).get('travel') or {}
    if (state.get('active_domain') != 'travel' or task.get('user_id') != str(user_id)
            or task.get('conversation_id') != str(conversation_id)):
        raise ValueError('selection outside current owned travel task')
    point = selected_point(task,action)
    patch={'op':'select_poi','selection':deepcopy(action),'base_task_id':task['task_id'],
           'base_version':task['version'],'user_id':str(user_id),'conversation_id':str(conversation_id)}
    return Demand(domain='travel',act='update',intent='travel_planning',relation='continue',
        rule='itinerary_candidate_choice',message='确认公共地点：'+point['name'],itinerary_change=patch)
