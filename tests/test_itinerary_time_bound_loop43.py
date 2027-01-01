"""Public time lower bounds are distinct from a full-trip feasibility claim."""
from copy import deepcopy
import io
import json
import time
from types import SimpleNamespace

import pytest

from tests.test_agent_stage_tasks_loop11 import runtime, task


# This suite measures time bounds, not the preceding intake or place consent.
# Name the two stops returned by ControlledModel so no consent is inferred.
DAY_REQUEST = '杭州一日游，必须去西湖博物馆和断桥'


@pytest.fixture(autouse=True)
def direct_itinerary(monkeypatch):
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')
    # A typed name alone is not consent. Supply the two explicit constraints
    # only after exact resolution in this time-specific synthetic fixture.
    from agent.travel import journey
    resolve = journey._resolve
    def named_constraint(name, *args, **kwargs):
        point, status = resolve(name, *args, **kwargs)
        if point and point.get('name') == name and name in ('西湖博物馆', '断桥'):
            point.update(provenance='user_constraint')
        return point, status
    monkeypatch.setattr(journey, '_resolve', named_constraint)


def long_day(runtime, monkeypatch):
    from agent.travel import journey
    original = runtime.model.chat
    def model(*args, **kwargs):
        result = original(*args, **kwargs)
        value = json.loads(result.content)
        for stop in value['days'][0]['stops']:
            stop['stay_minutes'] = 700
        result.content = json.dumps(value, ensure_ascii=False)
        return result
    monkeypatch.setattr(runtime.model, 'chat', model)
    monkeypatch.setattr(journey._ResolvedRouteTool, 'execute', lambda *a, **kw: SimpleNamespace(data={'routes':[
        {'type':'公交+地铁','distance_km':2.0,'duration_min':100,
         'polyline':'120.15,30.24;120.16,30.26'}]}))


def test_fully_covered_but_over_24h_default_proposal_is_partial(runtime, monkeypatch):
    long_day(runtime, monkeypatch)
    result = runtime.agent.chat_enhanced('synthetic-a',DAY_REQUEST,start_new=True,command_id='a'*32)
    assert result.tool_result['itinerary']['coverage']['partial'] is False
    assert result.personalization_info['domain_execution']['validation']['status'] == 'partial'
    assert result.personalization_info['run']['status'] == 'partial'
    assert '超过24小时' in result.message
    assert result.personalization_info['travel_stage'] != 'confirmed'
    assert not result.personalization_info.get('html_report_url')


def test_missing_stay_durations_are_explicitly_unknown_to_user(runtime):
    result = runtime.agent.chat_enhanced('synthetic-a',DAY_REQUEST,start_new=True)
    assert '全天时间尚未核实' in result.message


@pytest.fixture
def specimen():
    from agent.travel.journey import day_signature
    task = {'task_id':'synthetic-time-task', 'version':1}
    names = ['西湖博物馆', '断桥']
    model = {'base_city':'杭州', 'duration_days':1, 'route_preferences':{'mode':'all'},
        'proposal':{'schema_version':1, 'days':[{'day':1, 'city':'杭州',
            'stops':[{'name':name,'stay_minutes':650} for name in names]}], 'assumptions':[]}}
    points = [{'id':'p'+str(index), 'name':name, 'city':'杭州市', 'adcode':'330100',
        'lng':120.15+index*.01, 'lat':30.24+index*.01, 'coordinate_system':'gcj02',
        'status':'verified', 'source':'高德地点检索 API', 'verified_at':'2026-11-05T00:00:00+00:00',
        'selection_status':'verified','place_index':index,'requested_name':name}
        for index,name in enumerate(names,1)]
    leg = {'origin':'p1','destination':'p2','status':'verified','source':'高德路径规划 API',
        'routes':[{'type':kind,'distance_km':2,'duration_min':duration,
                   'polyline':'120.15,30.24;120.16,30.26'}
                  for kind,duration in [('公交+地铁',100),('步行',200)]]}
    day = {'day':1,'city':'杭州','requested_places':names,'places':points,'legs':[leg],
        'signature':day_signature('杭州',names,model['route_preferences'],{}),'observed_at':1}
    journey = {'schema_version':1,'task_id':task['task_id'],'task_version':1,'proposal_format':'structured',
        'days':[day], 'coverage':{'places_requested':2,'places_verified':2,'legs_requested':1,'legs_verified':1,'partial':False}}
    return task,model,journey


def assess(specimen):
    from agent.travel.time_bound import assess_time_bound
    return assess_time_bound(*specimen)


@pytest.mark.parametrize('stay,route,status', [(650,100,'not_excluded'),(670,100,'not_excluded'),(700,100,'exceeds_day')])
def test_exact_day_bound_and_fastest_current_candidate(specimen, stay, route, status):
    owner,model,journey = specimen
    for stop in model['proposal']['days'][0]['stops']:stop['stay_minutes']=stay
    result = assess(specimen);day=result['days'][0]
    assert result['status']==day['status']==status
    assert day['known_suggested_stay_minutes']==stay*2
    assert day['leg_minima']==[{'position':1,'duration_min':route}]
    assert day['known_lower_bound_minutes']==stay*2+route
    assert result['full_trip_feasible'] is None
    assert result['task_id']==owner['task_id'] and result['task_version']==1


def test_true_zero_is_known_while_absent_stay_is_not_zero(specimen):
    _,model,journey=specimen
    for stop in model['proposal']['days'][0]['stops']:stop['stay_minutes']=0
    for route in journey['days'][0]['legs'][0]['routes']:route['duration_min']=0
    result=assess(specimen)
    assert result['status']=='not_excluded' and result['days'][0]['stays_known']==2
    assert result['days'][0]['known_lower_bound_minutes']==0
    del model['proposal']['days'][0]['stops'][1]['stay_minutes']
    result=assess(specimen)
    assert result['status']=='unknown' and result['days'][0]['stays_known']==1
    assert 'stay_duration_missing' in result['days'][0]['reasons']


@pytest.mark.parametrize('fault',['negative','bool','nan','too_large','no_source','bad_line','wrong_pair','duplicate'])
def test_invalid_or_ambiguous_routes_remain_unknown(specimen,fault):
    _,_,journey=specimen;leg=journey['days'][0]['legs'][0]
    if fault=='negative':leg['routes'][0]['duration_min']=-1
    elif fault=='bool':leg['routes'][0]['duration_min']=True
    elif fault=='nan':leg['routes'][0]['duration_min']=float('nan')
    elif fault=='too_large':leg['routes'][0]['duration_min']=10**10
    elif fault=='no_source':leg['source']='private-provider-diagnostic'
    elif fault=='bad_line':leg['routes'][0]['polyline']='private-coordinate'
    elif fault=='wrong_pair':leg['destination']='missing'
    else:journey['days'][0]['legs'].append(deepcopy(leg))
    result=assess(specimen)
    assert result['status']=='unknown' and result['days'][0]['legs_known']==0
    assert result['full_trip_feasible'] is None
    assert 'private-' not in json.dumps(result)


def three_stops(specimen):
    from agent.travel.journey import day_signature
    _,model,journey=specimen;entry=model['proposal']['days'][0];day=journey['days'][0]
    entry['stops'].append({'name':'灵隐寺','stay_minutes':0})
    point=deepcopy(day['places'][1]);point.update(id='p3',place_index=3,name='灵隐寺',requested_name='灵隐寺')
    day['places'].append(point);day['requested_places']=[p['name'] for p in entry['stops']]
    day['signature']=day_signature('杭州',day['requested_places'],model['route_preferences'],{})
    leg=deepcopy(day['legs'][0]);leg.update(origin='p2',destination='p3');day['legs'].append(leg)
    return entry,day


def test_missing_middle_point_never_uses_a_nonadjacent_bridge(specimen):
    entry,day=three_stops(specimen)
    day['places'].pop(1);day['legs']=[day['legs'][0]]
    day['legs'][0].update(origin='p1',destination='p3')
    result=assess(specimen)
    assert result['status']=='unknown' and result['days'][0]['legs_expected']==2
    assert result['days'][0]['legs_known']==0


def test_mode_incompatible_duration_does_not_enter_bound(specimen):
    from agent.travel.journey import day_signature
    _,model,journey=specimen;day=journey['days'][0]
    model['route_preferences']['mode']='transit'
    day['signature']=day_signature('杭州',day['requested_places'],model['route_preferences'],{})
    result=assess(specimen)
    assert result['status']=='unknown' and result['days'][0]['legs_known']==0
    day['legs'][0]['routes'].pop()
    assert assess(specimen)['status']=='not_excluded'


@pytest.mark.parametrize('fault',['task_version','signature','city','position','place_identity'])
def test_stale_or_mismatched_evidence_is_not_treated_as_current(specimen,fault):
    owner,_,journey=specimen;day=journey['days'][0]
    if fault=='task_version':owner['version']=2
    elif fault=='signature':day['signature']='0'*64
    elif fault=='city':day['city']='苏州'
    elif fault=='position':day['places'][1]['place_index']=1
    else:day['places'][1]['id']='p1'
    result=assess(specimen)
    assert result['status']=='unknown' and result['full_trip_feasible'] is None


def test_city_suffix_alias_keeps_same_verified_model_city(specimen):
    specimen[1]['proposal']['days'][0]['city']='杭州市'
    assert assess(specimen)['status']=='not_excluded'


@pytest.mark.parametrize('kind',['legacy','mixed'])
def test_legacy_proposals_are_not_backfilled(specimen,kind):
    from agent.travel.time_bound import render_time_bound
    if kind=='legacy':specimen[1].pop('proposal')
    else:specimen[1]['proposal_legacy_days']=[1]
    result=assess(specimen)
    assert result['status']=='not_assessed' and result['days']==[]
    assert render_time_bound(result)==''


def test_stay_change_reuses_road_values_but_recomputes_input_hash(specimen):
    first=assess(specimen);roads=deepcopy(specimen[2])
    for stop in specimen[1]['proposal']['days'][0]['stops']:stop['stay_minutes']=700
    second=assess(specimen)
    assert second['status']=='exceeds_day' and first['status']=='not_excluded'
    assert second['input_sha256']!=first['input_sha256'] and specimen[2]==roads


def test_assessment_does_not_modify_or_echo_original_points_or_extra_payloads(specimen):
    specimen[2]['days'][0]['legs'][0]['raw_debug']='private-secret@example.invalid'
    before=deepcopy(specimen);first=assess(specimen);second=assess(specimen)
    assert specimen==before and first==second
    encoded=json.dumps(first)
    assert 'private-secret' not in encoded and '120.15' not in encoded and '西湖博物馆' not in encoded
    assert len(first['input_sha256'])==64


def test_decimal_boundary_uses_original_minima_not_rounded_total(specimen):
    entry,day=three_stops(specimen)
    entry['stops'][0]['stay_minutes']=700;entry['stops'][1]['stay_minutes']=739
    for route in day['legs'][0]['routes']:route['duration_min']=.9
    for route in day['legs'][1]['routes']:route['duration_min']=.1
    assert assess(specimen)['status']=='not_excluded'
    for route in day['legs'][0]['routes']:route['duration_min']=.9000000000000001
    assert assess(specimen)['status']=='exceeds_day'


def test_same_work_is_revalidated_after_proposal_revision(specimen):
    from agent.domain_execution import DomainInvocation
    from agent.travel.handler import ItineraryHandler,ItineraryWork
    owner,model,journey=specimen
    work=ItineraryWork(DomainInvocation('synthetic-a','synthetic-cid','合成行程'),SimpleNamespace(),
                       task=owner,model=model,journey=journey)
    handler=ItineraryHandler(SimpleNamespace(),SimpleNamespace())
    assert handler.validate(work).status=='complete'
    before=work.time_execution['input_sha256']
    for stop in model['proposal']['days'][0]['stops']:stop['stay_minutes']=700
    validation=handler.validate(work)
    assert validation.status=='partial' and 'public_day_time_exceeded' in validation.problems
    assert work.time_execution['input_sha256']!=before


def test_partial_time_record_is_saved_and_replayed_without_calls(runtime,monkeypatch):
    from agent.commands import read_command_status
    long_day(runtime,monkeypatch)
    first=runtime.agent.chat_enhanced('synthetic-a',DAY_REQUEST,start_new=True,command_id='a'*32)
    info=first.personalization_info['time_execution'];before=len(runtime.model.calls),len(runtime.provider.requests)
    assert info['status']=='exceeds_day' and info['days'][0]['known_lower_bound_minutes']==1500
    assert task(runtime,first.conversation_id)['version']==info['task_version']
    recovered=read_command_status('synthetic-a','a'*32)
    assert recovered['status']=='partial' and recovered['result']['personalization']['time_execution']==info
    repeated=runtime.agent.chat_enhanced('synthetic-a',DAY_REQUEST,start_new=True,command_id='a'*32)
    assert repeated.personalization_info['time_execution']==info and repeated.message==first.message
    assert (len(runtime.model.calls),len(runtime.provider.requests))==before
    assert runtime.agent.short_term_memory.get_conversation_history(first.conversation_id)[-1]['content']==first.message


@pytest.mark.parametrize('path',['/api/chat/enhanced','/api/chat/stream-trace','/api/chat/jobs'])
def test_partial_time_record_passes_each_original_transport(runtime,monkeypatch,path):
    import server.chat_jobs as jobs_module
    jobs=jobs_module.ChatJobStore(max_running=1)
    monkeypatch.setattr(jobs_module,'get_chat_job_store',lambda:jobs)
    long_day(runtime,monkeypatch)
    try:
        output,host=new_turn_call(runtime,path,{'message':DAY_REQUEST,'start_new':True,'command_id':'b'*32},monkeypatch)
        if path.endswith('enhanced'):value=output[-1]
        elif path.endswith('stream-trace'):
            stream=host.wfile.getvalue().decode('utf-8');assert 'event: error' not in stream
            value=json.loads(stream.split('event: done\ndata: ',1)[1].split('\n\n',1)[0])
        else:
            deadline=time.monotonic()+8
            while True:
                polled=jobs.poll('synthetic-a',output[-1]['job_id'])
                if polled['status']!='running':break
                assert time.monotonic()<deadline;time.sleep(.01)
            assert polled['status']=='done';value=polled['result']
        assert value['personalization']['time_execution']['status']=='exceeds_day'
        assert value['personalization']['run']['status']=='partial' and '超过24小时' in value['message']
        assert len(runtime.model.calls)==1
    finally:jobs.shutdown(wait=True)


def test_automatic_unmatched_revision_recomputes_and_removes_old_time_warning(runtime,monkeypatch):
    long_day(runtime,monkeypatch);old=runtime.model.chat
    def model(*args,**kwargs):
        result=old(*args,**kwargs);value=json.loads(result.content);stops=value['days'][0]['stops']
        stops[0]['stay_minutes']=500;stops[1]['stay_minutes']=400
        stops.append({'name':'合成待删除景点','stay_minutes':500})
        result.content=json.dumps(value,ensure_ascii=False);return result
    monkeypatch.setattr(runtime.model,'chat',model)
    result=runtime.agent.chat_enhanced('synthetic-a',DAY_REQUEST,start_new=True)
    assert result.personalization_info['domain_execution']['revision']['status']=='applied'
    assert result.personalization_info['time_execution']['status']=='not_excluded'
    assert result.personalization_info['time_execution']['days'][0]['known_lower_bound_minutes']==1000
    assert '超过24小时' not in result.message and '合成待删除景点' not in result.message
    assert result.personalization_info['run']['status']=='done' and len(runtime.model.calls)==1


def new_turn_call(runtime,path,data,monkeypatch):
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    import llm.user_keys
    import utils.geolocate
    monkeypatch.setattr(llm.user_keys,'has_key',lambda *args:True)
    monkeypatch.setattr(utils.geolocate,'best_location',lambda **kwargs:SimpleNamespace(to_dict=lambda:{}))
    registry=RouterRegistry();register_chat_routes(registry);output=[]
    host=SimpleNamespace(current_user={'user_id':'synthetic-a'},agent=runtime.agent,path=path,
        headers={},client_address=('127.0.0.1',0),wfile=io.BytesIO(),send_response=lambda *args:None,
        send_header=lambda *args:None,end_headers=lambda:None,send_json=lambda value,**kwargs:output.append(value))
    registry.find('POST',path).handler(host,data)
    return output,host


def test_bad_journey_schema_is_not_accepted_as_known_time(specimen):
    specimen[2]['schema_version']=True
    assert assess(specimen)['status']=='unknown'


def test_malformed_task_dictionary_does_not_break_optional_assessment(specimen):
    specimen[1]['day_stops']=[{'stops':['杭州']}]
    assert assess(specimen)['status']=='unknown'


def test_expected_day_count_is_part_of_the_assessment_identity(specimen):
    first=assess(specimen)
    specimen[1]['duration_days']=2
    second=assess(specimen)
    assert first['status']=='not_excluded' and second['status']=='unknown'
    assert first['input_sha256']!=second['input_sha256']
    assert second['days_expected']==2
