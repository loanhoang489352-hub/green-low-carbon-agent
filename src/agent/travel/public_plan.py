"""Immutable public journey state snapshots, separate from response delivery."""
from contextlib import closing
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from .observations import canonical, public_point, public_leg, decode_observation, _number, _MISSING
from .observations import MAX_RECORDS, MAX_RECORD_BYTES, MAX_RUN_BYTES

MAX_PLAN_BYTES = 1024 * 1024
SCOPE = 'public_journey_state_snapshot_not_full_plan'
_FORMATS = {'structured', 'mixed_structured', 'legacy_compatibility', 'invalid_structured', 'unknown'}
_MISSING_FIELDS = {'departure', 'hotel', 'verified_places', 'verified_routes', 'destination_city'}
_RUN_STATUSES = {'running', 'done', 'partial', 'waiting_user', 'failed', 'cancelled', 'conflicted', 'interrupted'}
_BINDING = ('snapshot_id', 'run_id', 'task_id', 'task_version', 'state_revision', 'payload_json')


def _id(value):
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value) is None:
        raise ValueError('invalid public snapshot identity')
    return value


def _count(value, maximum=10000, *, nullable=True):
    if nullable and value is None:
        return None
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError('invalid public snapshot count')
    return value


def _flag(value):
    if value is not None and type(value) is not bool:
        raise ValueError('invalid public snapshot flag')
    return value


def _reference(row):
    return {key: row[key] for key in ('observation_id', 'kind', 'day', 'position', 'input_signature', 'payload_sha256')}


def _refs(values, run_id):
    if not isinstance(values, list) or len(values) > MAX_RECORDS:
        raise ValueError('invalid public snapshot references')
    result, seen = [], set()
    for value in values:
        kind, day, position = value.get('kind'), value.get('day'), value.get('position')
        if (kind not in ('point', 'place_status', 'leg') or type(day) is not int or not 1 <= day <= 90
                or type(position) is not int or not 1 <= position <= (2 if kind == 'leg' else 3)
                or value.get('observation_id') != f'{run_id}:travel:{kind}:{day}:{position}'
                or any(not isinstance(value.get(key), str) or re.fullmatch('[a-f0-9]{64}', value[key]) is None
                       for key in ('input_signature', 'payload_sha256'))
                or value['observation_id'] in seen):
            raise ValueError('invalid public snapshot reference binding')
        seen.add(value['observation_id']);result.append(_reference(value))
    return sorted(result, key=lambda value: value['observation_id'])


def _ids(values, allowed):
    if (not isinstance(values, list) or len(values) > MAX_RECORDS
            or any(not isinstance(v, str) or v not in allowed for v in values) or len(set(values)) != len(values)):
        raise ValueError('invalid public snapshot item references')
    return sorted(values)


def normalize_payload(value, run_id):
    if (not isinstance(value, dict) or type(value.get('schema_version')) is not int or value['schema_version'] != 1
            or value.get('scope') != SCOPE or value.get('acquisition_scope') != 'current_run_task_version_only'
            or value.get('proposal_format') not in _FORMATS):
        raise ValueError('invalid public snapshot schema')
    duration = _count(value.get('duration_days'), 90)
    if duration == 0:
        raise ValueError('invalid public snapshot duration')
    refs = _refs(value.get('acquisitions_for_task_version'), run_id)
    allowed = {ref['observation_id'] for ref in refs}
    if not isinstance(value.get('days'), list) or len(value['days']) > 90:
        raise ValueError('invalid public snapshot days')
    days, numbers, points_total, legs_total = [], set(), 0, 0
    for raw in value['days']:
        number = raw.get('day')
        if type(number) is not int or not 1 <= number <= (duration or 90) or number in numbers:
            raise ValueError('invalid public snapshot day')
        numbers.add(number)
        when = raw.get('day_observed_at')
        when = _number(when, 0, 1e12) if when is not None else None
        if not isinstance(raw.get('places'), list) or len(raw['places']) > 3:
            raise ValueError('invalid public snapshot points')
        places, by_position = [], {}
        for item in raw['places']:
            position = item.get('position')
            if type(position) is not int or not 1 <= position <= 3 or position in by_position:
                raise ValueError('invalid public snapshot point position')
            point = public_point(item.get('point'));by_position[position] = point
            places.append({'position': position, 'point': point, 'acquisition_ids': _ids(item.get('acquisition_ids'), allowed)})
        if not isinstance(raw.get('legs'), list) or len(raw['legs']) > 2:
            raise ValueError('invalid public snapshot legs')
        legs, leg_positions = [], set()
        for item in raw['legs']:
            position = item.get('position');origin=by_position.get(position);destination=by_position.get(position+1) if type(position) is int else None
            if (type(position) is not int or position in leg_positions or not origin or not destination
                    or item.get('origin_id') != origin['id'] or item.get('destination_id') != destination['id']):
                raise ValueError('invalid public snapshot adjacency')
            leg_positions.add(position)
            if item.get('status') == 'not_loaded':
                if item.get('routes') != [] or item.get('source') is not None:
                    raise ValueError('unloaded public road cannot claim evidence')
                projected = {'status': 'not_loaded', 'source': None, 'routes': []}
            else:
                projected = public_leg({'origin': origin['id'], 'destination': destination['id'],
                    'status': item.get('status'), 'source': item.get('source'), 'routes': item.get('routes')}, origin, destination)
            legs.append({'position': position, 'origin_id': origin['id'], 'destination_id': destination['id'],
                **{key: projected[key] for key in ('status','source','routes')},
                'acquisition_ids': _ids(item.get('acquisition_ids'), allowed)})
        unresolved = raw.get('unresolved')
        if not isinstance(unresolved, list) or len(unresolved)+len(places) > 3:
            raise ValueError('invalid public snapshot unresolved points')
        missing, positions = [], set()
        for item in unresolved:
            position = item.get('position');status = item.get('status')
            if (status not in _MISSING or position is not None and
                    (type(position) is not int or not 1 <= position <= 3 or position in by_position or position in positions)):
                raise ValueError('invalid public snapshot unresolved status')
            positions.add(position);missing.append({'position': position,'status': status})
        points_total += len(places);legs_total += sum(leg['status']=='verified' for leg in legs)
        days.append({'day':number,'day_observed_at':when,'places':sorted(places,key=lambda p:p['position']),
            'legs':sorted(legs,key=lambda p:p['position']),'unresolved':missing,
            'unloaded_place_count':_count(raw.get('unloaded_place_count'), nullable=False),
            'unloaded_leg_count':_count(raw.get('unloaded_leg_count'), nullable=False)})
    if points_total > 8 or sum(len(day['legs']) for day in days) > 4:
        raise ValueError('public snapshot capacity')
    coverage = value.get('coverage')
    if not isinstance(coverage,dict) or coverage.get('places_verified') != points_total or coverage.get('legs_verified') != legs_total:
        raise ValueError('public snapshot coverage mismatch')
    for key in ('places_verified','legs_verified'):_count(coverage[key],nullable=False)
    counts = {key:_count(coverage.get(key)) for key in ('places_requested','legs_requested')}
    counts.update(places_verified=points_total,legs_verified=legs_total,
        reported_partial=_flag(coverage.get('reported_partial')),budget_limited=_flag(coverage.get('budget_limited')),
        unplanned_days=_count(coverage.get('unplanned_days'),90))
    incomplete = (not points_total or not days or any(not day['places'] for day in days)
        or any(day['unresolved'] or day['unloaded_place_count'] or day['unloaded_leg_count'] for day in days)
        or duration is None or len(days) != duration or any(counts[k] is None for k in ('places_requested','legs_requested'))
        or counts['places_requested'] != points_total or counts['legs_requested'] != legs_total
        or counts['reported_partial'] is not False or counts['budget_limited'] is not False
        or counts['unplanned_days'] != 0 or value['proposal_format'] in ('invalid_structured','unknown'))
    missing = value.get('missing_fields')
    if not isinstance(missing,list) or len(missing)>8 or any(not isinstance(v,str) or v not in _MISSING_FIELDS for v in missing):
        raise ValueError('invalid public snapshot missing fields')
    return {'schema_version':1,'scope':SCOPE,'duration_days':duration,'proposal_format':value['proposal_format'],
        'availability':'no_public_evidence' if not points_total else 'partial_public_coverage' if incomplete else 'complete_public_coverage',
        'coverage':counts,'days':sorted(days,key=lambda d:d['day']),'missing_fields':sorted(set(missing)),
        'acquisition_scope':'current_run_task_version_only','acquisitions_for_task_version':refs}


def _leg_value(day, leg):
    if leg['status']=='not_loaded':return None
    points={p['position']:p['point'] for p in day['places']};position=leg['position']
    return public_leg({'origin':leg['origin_id'],'destination':leg['destination_id'],
        **{key:leg[key] for key in ('status','source','routes')}},points[position],points[position+1])


def link_items(payload, acquisitions):
    for day in payload['days']:
        for kind,items in (('point',day['places']),('leg',day['legs'])):
            for item in items:
                projected=item['point'] if kind=='point' else _leg_value(day,item)
                matches=[]
                for row in acquisitions:
                    if row['kind']!=kind or row['day']!=day['day']:continue
                    observed=row['payload']['point'] if kind=='point' else {key:row['payload'][key] for key in ('origin','destination','status','source','routes')}
                    if projected is not None and canonical(projected)==canonical(observed):matches.append(row['observation_id'])
                item['acquisition_ids']=sorted(matches)
    return payload


def project_task(task, acquisitions, run_id):
    model=task.get('itinerary');journey=model.get('journey') if isinstance(model,dict) else None
    if not isinstance(journey,dict) or type(journey.get('schema_version')) is not int or journey['schema_version']!=1:
        raise ValueError('final public journey unavailable')
    days=journey.get('days');coverage=journey.get('coverage')
    if not isinstance(days,list) or len(days)>90 or not isinstance(coverage,dict):raise ValueError('invalid final public journey')
    for key,expected in (('task_id',task['task_id']),('task_version',task['version'])):
        if key in journey and (journey[key]!=expected or key=='task_version' and type(journey[key]) is not int):
            raise ValueError('final public journey binding mismatch')
        if key not in journey and (days or coverage.get('places_verified')!=0 or coverage.get('legs_verified')!=0):
            raise ValueError('missing public journey binding')
    acquisitions=[row for row in acquisitions if row['task_id']==task['task_id'] and row['task_version']==task['version']]
    output=[]
    for day in days:
        places=[{'position':p.get('place_index'),'point':p,'acquisition_ids':[]} for p in day.get('places',[])]
        legs=[]
        for leg in day.get('legs',[]):
            position=next((p['position'] for p in places if p['point'].get('id')==leg.get('origin')
                and any(q['position']==p['position']+1 and q['point'].get('id')==leg.get('destination') for q in places)),None)
            legs.append({'position':position,'origin_id':leg.get('origin'),'destination_id':leg.get('destination'),
                'status':leg.get('status'),'source':leg.get('source') if leg.get('status')!='not_loaded' else None,
                'routes':leg.get('routes'),'acquisition_ids':[]})
        output.append({'day':day.get('day'),'day_observed_at':day.get('observed_at'),'places':places,'legs':legs,
            'unresolved':[{'position':p.get('place_index'),'status':p.get('status')} for p in day.get('unresolved_places',[])],
            'unloaded_place_count':day.get('unloaded_place_count',0),'unloaded_leg_count':day.get('unloaded_leg_count',0)})
    raw={'schema_version':1,'scope':SCOPE,'duration_days':model.get('duration_days'),
        'proposal_format':journey.get('proposal_format') if journey.get('proposal_format') in _FORMATS else 'unknown',
        'coverage':{'places_requested':coverage.get('places_requested'),'legs_requested':coverage.get('legs_requested'),
            'places_verified':coverage.get('places_verified',0),'legs_verified':coverage.get('legs_verified',0),
            'reported_partial':coverage.get('partial'),'budget_limited':coverage.get('budget_limited'),'unplanned_days':coverage.get('unplanned_days')},
        'days':output,'missing_fields':[v for v in journey.get('missing_fields',[]) if isinstance(v,str) and v in _MISSING_FIELDS],
        'acquisition_scope':'current_run_task_version_only','acquisitions_for_task_version':[_reference(row) for row in acquisitions]}
    return normalize_payload(link_items(normalize_payload(raw,run_id),acquisitions),run_id)


def encode_snapshot(run_id,task_id,task_version,state_revision,payload):
    _id(run_id);_id(task_id)
    if (type(task_version) is not int or task_version<1 or type(state_revision) is not int or state_revision<1):
        raise ValueError('invalid public snapshot version')
    body=canonical(normalize_payload(payload,run_id))
    if len(body.encode('utf-8'))>MAX_PLAN_BYTES:raise ValueError('public snapshot size limit')
    record={'snapshot_id':f'{run_id}:travel:final_public','run_id':run_id,'task_id':task_id,
        'task_version':task_version,'state_revision':state_revision,'payload_json':body}
    record['payload_sha256']=hashlib.sha256(canonical(record).encode('utf-8')).hexdigest()
    return record


def load_acquisitions(conn,run_id,identities=None):
    if identities==[]:return []
    suffix='' if identities is None else ' AND observation_id IN ('+','.join('?' for _ in identities)+')'
    query=('SELECT observation_id,run_id,task_id,task_version,kind,day,position,input_signature,'
        'CASE WHEN length(CAST(payload_json AS BLOB))<=? THEN payload_json ELSE NULL END AS payload_json,'
        'payload_sha256,length(CAST(payload_json AS BLOB)) AS payload_bytes FROM agent_run_observations '
        'WHERE run_id=?'+suffix+' LIMIT ?')
    cursor=conn.execute(query,(MAX_RECORD_BYTES,run_id,*(identities or []),MAX_RECORDS+1));cursor.row_factory=sqlite3.Row
    records=[];size=0
    for row in cursor:
        count=row['payload_bytes']
        if type(count) is not int or not 0<count<=MAX_RECORD_BYTES:raise ValueError('public acquisition size limit')
        size+=count
        if len(records)>=MAX_RECORDS or size>MAX_RUN_BYTES:raise ValueError('public acquisitions limit')
        records.append(decode_observation(dict(row)))
    return records


def read_snapshot(path,user_id,conversation_id,run_id):
    from agent.run_journal import RunJournalUnavailable
    _id(run_id);path=Path(path)
    if not path.is_file():return None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as conn:
            conn.row_factory=sqlite3.Row;conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {'agent_runs','agent_public_plan_snapshots'}<=tables:return None
            owner=conn.execute('SELECT status FROM agent_runs WHERE run_id=? AND user_id=? AND conversation_id=?',
                (run_id,str(user_id),str(conversation_id))).fetchone()
            if owner is None:return None
            if owner['status'] not in _RUN_STATUSES:raise ValueError('invalid public snapshot run status')
            return read_snapshot_in_transaction(conn,run_id,owner['status'])
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError,OverflowError,AttributeError):
        raise RunJournalUnavailable() from None


def read_snapshot_in_transaction(conn, run_id, run_status):
    """Use an existing owned read transaction; caller checks ownership first."""
    row=conn.execute('SELECT snapshot_id,run_id,task_id,task_version,state_revision,payload_sha256,'
        'CASE WHEN length(CAST(payload_json AS BLOB))<=? THEN payload_json ELSE NULL END AS payload_json '
        'FROM agent_public_plan_snapshots WHERE run_id=?',(MAX_PLAN_BYTES,run_id)).fetchone()
    if row is None:return None
    payload=json.loads(row['payload_json']);rebuilt=encode_snapshot(row['run_id'],row['task_id'],row['task_version'],row['state_revision'],payload)
    if any(rebuilt[k]!=row[k] for k in (*_BINDING,'payload_sha256')):raise ValueError('public snapshot integrity')
    receipt=conn.execute('SELECT 1 FROM agent_state_commits WHERE run_id=? AND state_revision=? AND guarded=1',
        (run_id,row['state_revision'])).fetchone()
    if receipt is None:raise ValueError('public snapshot receipt missing')
    refs=payload['acquisitions_for_task_version'];acquisitions=load_acquisitions(conn,run_id,[r['observation_id'] for r in refs])
    if (len(acquisitions)!=len(refs) or any(a['task_id']!=row['task_id'] or a['task_version']!=row['task_version'] for a in acquisitions)
            or sorted((_reference(a) for a in acquisitions),key=lambda r:r['observation_id'])!=refs
            or canonical(link_items(deepcopy(payload),acquisitions))!=row['payload_json']):
        raise ValueError('public snapshot acquisition mismatch')
    return {key:row[key] for key in ('snapshot_id','run_id','task_id','task_version','state_revision','payload_sha256')} | {
        'stage':'state_committed','response_delivery':'unknown','run_status':run_status,'payload':payload}


def archived_day_map(path, user_id, conversation_id, metadata):
    """Recover only verified public days from a bound oversized itinerary.

    This never reads private command results, arbitrary task data or live
    location, and cannot supply a full plan, recompute a choice or issue a call.
    """
    from agent.run_journal import RunJournalUnavailable
    from .public_plan_reference import optional_reference, reference_from_snapshot
    from .presentation import presentation_snapshot

    if not isinstance(metadata, dict) or not path or not user_id or not conversation_id:
        return None
    ref = optional_reference(metadata.get('public_plan_ref'))
    view = metadata.get('presentation')
    info = metadata.get('personalization')
    if (not ref or not isinstance(view, dict) or type(view.get('schema_version')) is not int
            or view['schema_version'] != 1 or view.get('presentation_status') != 'omitted_size_limit'
            or not isinstance(view.get('tool_result'), dict)
            or view['tool_result'].get('request_kind') != 'itinerary'
            or not isinstance(info, dict) or info.get('travel_stage') != 'confirmed'):
        return None
    try:
        record = read_snapshot(path, user_id, conversation_id, ref['run_id'])
        if (not record or record['run_status'] != 'done' or reference_from_snapshot(record) != ref
                or record['payload']['availability'] != 'complete_public_coverage'):
            return None
        data = record['payload']
        days = []
        for day in data['days']:
            places = [dict(item['point'], place_index=item['position'], provenance='user_confirmation')
                      for item in sorted(day['places'], key=lambda p: p['position'])]
            if (not places or any(p['selection_status'] != 'user_confirmed' or p['place_index'] != n
                                  for n, p in enumerate(places, 1))):
                return None
            legs = []
            for n, leg in enumerate(sorted(day['legs'], key=lambda x: x['position']), 1):
                if (leg['position'] != n or leg['status'] != 'verified'
                        or not leg.get('routes') or not all(r.get('polyline') for r in leg['routes'])):
                    return None
                legs.append({'origin': leg['origin_id'], 'destination': leg['destination_id'],
                             'routes': leg['routes'], 'status': leg['status'], 'source': leg['source']})
            if len(legs) != len(places) - 1:
                return None
            days.append({'day': day['day'], 'city': places[0]['city'], 'places': places,
                         'requested_places': [p['name'] for p in places], 'legs': legs,
                         'unresolved_places': [], 'observed_at': day['day_observed_at']})
        coverage = {k: data['coverage'][k] for k in ('places_requested', 'places_verified',
                                                     'legs_requested', 'legs_verified')}
        count = coverage['places_verified']
        itinerary = {'schema_version': 1, 'history_scope': 'public_days', 'days': days,
                     'task_id': ref['task_id'], 'task_version': ref['task_version'],
                     'choice_progress': {'total': count, 'confirmed': count, 'remaining': 0},
                     'coverage': dict(coverage, partial=False, status='verified')}
        # Reapply the display whitelist and the existing independent byte limit.
        snapshot = presentation_snapshot({'intent': 'travel_planning', 'tool_result': {
            'request_kind': 'itinerary', 'travel_stage': 'confirmed', 'itinerary': itinerary}})
        return snapshot if snapshot and not snapshot.get('presentation_status') else None
    except (RunJournalUnavailable, KeyError, TypeError, ValueError, OSError, AttributeError, RecursionError):
        return None
