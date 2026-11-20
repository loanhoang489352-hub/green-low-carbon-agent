"""Current public itinerary modes are validated on new and reused roads."""
from copy import deepcopy
import json
import time
from types import SimpleNamespace

import pytest

from tests.test_agent_stage_tasks_loop11 import runtime, task


@pytest.fixture(autouse=True)
def isolated_query_cache(tmp_path, monkeypatch):
    from agent.cache import query_cache
    monkeypatch.setattr(query_cache, '_cache_instance', None)
    monkeypatch.setattr(query_cache, 'DATA_DIR', tmp_path)


def candidate(kind,duration=20):
    return {'type':kind,'distance_km':2.0,'duration_min':duration,'polyline':'120.15,30.24;120.16,30.26'}


def test_city_leg_filters_returned_modes_before_original_recommendation(monkeypatch):
    from agent.travel import journey
    original=[candidate('步行',5),candidate('公交+地铁',20)]
    monkeypatch.setattr(journey._ResolvedRouteTool,'execute',lambda *args,**kwargs:SimpleNamespace(data={'routes':deepcopy(original)}))
    leg=journey._route({'id':'a','name':'甲博物馆'},{'id':'b','name':'乙公园'},'杭州',journey._Budget(None),mode='transit')
    assert [route['type'] for route in leg['routes']]==['公交+地铁']
    assert leg['routes']==original[1:] and leg['recommended']==original[1]


def three_point_partial(runtime,monkeypatch):
    original=runtime.model.chat
    def three(*args,**kwargs):
        response=original(*args,**kwargs);value=json.loads(response.content)
        value['days'][0]['stops'].append({'name':'灵隐寺'})
        response.content=json.dumps(value,ensure_ascii=False);return response
    monkeypatch.setattr(runtime.model,'chat',three)
    runtime.provider.route_failure=True
    response=runtime.agent.chat_enhanced('synthetic-a','杭州一日游，只坐公交',start_new=True)
    runtime.provider.route_failure=False
    model=task(runtime,response.conversation_id)['itinerary']
    assert model['route_preferences']['mode']=='transit'
    return response,model


def test_continuation_rejects_old_verified_road_outside_frozen_mode(runtime,monkeypatch):
    from agent.travel import journey
    from agent.travel.road_continuation import continue_journey,RoadContinuationRejected
    response,model=three_point_partial(runtime,monkeypatch)
    day=model['journey']['days'][0]
    day['legs'][0]={'origin':day['places'][0]['id'],'destination':day['places'][1]['id'],
        'routes':[candidate('步行',5)],'status':'verified','source':'高德路径规划 API','recommended':candidate('步行',5)}
    model['journey']['coverage']['legs_verified']=1
    calls=[]
    def route(origin,destination,*args,**kwargs):
        calls.append(True)
        return {'origin':origin['id'],'destination':destination['id'],'routes':[candidate('公交+地铁')],
            'status':'verified','source':'高德路径规划 API'}
    monkeypatch.setattr(journey,'_route',route)
    with pytest.raises(RoadContinuationRejected):continue_journey(model)
    assert calls==[]


@pytest.mark.parametrize('mode,kinds', [
    ('transit', ['公交+地铁','公交','地铁','公共交通（含铁路）']),
    ('cycling', ['骑行']), ('walking', ['步行']), ('driving', ['自驾']),
    ('all', ['步行','骑行','公交+地铁','公交','地铁','公共交通（含铁路）','自驾']),
])
def test_filter_preserves_original_values_order_and_bounded_decisions(mode,kinds):
    from agent.travel.mode_constraint import filter_routes,routes_match_mode
    original=[candidate(kind,index+1) for index,kind in enumerate(
        ['步行','骑行','公交+地铁','公交','地铁','公共交通（含铁路）','自驾'])]
    frozen=deepcopy(original)
    routes,record=filter_routes(original,mode)
    assert [r['type'] for r in routes]==kinds
    assert routes==[r for r in frozen if r['type'] in kinds]
    assert record['kept_positions']==[i for i,r in enumerate(frozen,1) if r['type'] in kinds]
    assert record['candidate_count']==7 and record['requested_mode']==mode
    assert routes_match_mode(routes,mode)
    routes[0]['duration_min']=999
    assert original==frozen
    assert set(record)=={'schema_version','scope','requested_mode','candidate_count','kept_positions','excluded'}
    assert '120.15' not in json.dumps(record)


@pytest.mark.parametrize('mode',[None,'','hovercraft',1,{}])
def test_invalid_mode_rejected_before_provider(monkeypatch,mode):
    from agent.travel import journey
    monkeypatch.setattr(journey._ResolvedRouteTool,'execute',lambda *a,**kw:pytest.fail('invalid mode queried'))
    with pytest.raises(ValueError):
        journey._route({'id':'a','name':'甲'},{'id':'b','name':'乙'},'杭州',journey._Budget(None),mode=mode)


def test_no_matching_result_is_missing_without_fallback_or_recommendation(monkeypatch):
    from agent.travel import journey
    calls=[]
    def execute(*args,**kwargs):
        calls.append(kwargs['mode'])
        return SimpleNamespace(data={'routes':[candidate('步行',5)]})
    monkeypatch.setattr(journey._ResolvedRouteTool,'execute',execute)
    leg=journey._route({'id':'a','name':'甲'},{'id':'b','name':'乙'},'杭州',journey._Budget(None),mode='transit')
    assert calls==['transit'] and leg['routes']==[] and leg['recommended'] is None
    assert leg['status']=='unavailable' and leg['error_code']=='MODE_ROUTE_UNAVAILABLE'
    assert leg['mode_filter']['excluded']==[{'position':1,'type':'步行'}]


def test_geometry_validation_precedes_privacy_bounded_mode_record(monkeypatch):
    from agent.travel import journey
    bad=candidate('公交');bad['polyline']='invalid'
    secret=candidate('private raw provider text')
    monkeypatch.setattr(journey._ResolvedRouteTool,'execute',lambda *a,**kw:SimpleNamespace(
        data={'routes':[bad,secret,candidate('公交')]}))
    leg=journey._route({'id':'a','name':'甲'},{'id':'b','name':'乙'},'杭州',journey._Budget(None),mode='transit')
    assert leg['mode_filter']['candidate_count']==2 and leg['mode_filter']['kept_positions']==[2]
    assert leg['mode_filter']['excluded']==[{'position':1,'type':'unsupported'}]
    assert leg['routes']==[candidate('公交')]


def test_existing_public_route_capacity_rejects_instead_of_truncation():
    from agent.travel.mode_constraint import filter_routes
    with pytest.raises(ValueError):filter_routes([candidate('公交')]*9,'transit')


def test_normal_transit_turn_preserves_original_acquisition_and_replays(runtime):
    first=runtime.agent.chat_enhanced('synthetic-a','杭州一日游，只坐公交',start_new=True,command_id='a'*32)
    info=first.personalization_info['mode_execution'];current=task(runtime,first.conversation_id)
    assert info=={'schema_version':1,'scope':'public_adjacent_legs_only','requested_mode':'transit',
        'source':'task_route_preferences','task_id':current['task_id'],'task_version':current['version']}
    assert [p for p,q in runtime.provider.requests]==['/v3/place/text','/v3/place/text',
        '/v3/direction/transit/integrated','/v4/direction/bicycling','/v3/direction/driving','/v3/direction/walking']
    leg=first.tool_result['itinerary']['days'][0]['legs'][0]
    assert leg['status']=='verified' and [r['type'] for r in leg['routes']]==['公交+地铁']
    assert leg['mode_filter']['excluded']==[] and '全天步行负担仍待核实' in first.message
    before=len(runtime.model.calls),len(runtime.provider.requests)
    second=runtime.agent.chat_enhanced('synthetic-a','杭州一日游，只坐公交',start_new=True,command_id='a'*32)
    assert second.personalization_info['mode_execution']==info and second.message==first.message
    assert second.tool_result==first.tool_result and second.personalization_info['run']==first.personalization_info['run']
    assert second.personalization_info['command']['replayed'] is True
    assert before==(len(runtime.model.calls),len(runtime.provider.requests))


@pytest.mark.parametrize('corrupt',[False,True])
def test_same_signature_cache_requires_verified_routes_match_mode(runtime,monkeypatch,corrupt):
    from agent.travel.journey import build_journey
    first=runtime.agent.chat_enhanced('synthetic-a','杭州一日游，只坐公交',start_new=True)
    envelope=task(runtime,first.conversation_id);model=deepcopy(envelope['itinerary'])
    model.update(task_id=envelope['task_id'],task_version=envelope['version'],allow_proposed_candidates=True)
    previous=deepcopy(model['journey']);day=previous['days'][0]
    if corrupt:
        day['legs'][0]['routes']=[candidate('步行',5)];day['legs'][0]['recommended']=candidate('步行',5)
    frozen=deepcopy(previous);events=[];count=len(runtime.provider.requests)
    result=build_journey(model,'',previous=previous,on_evidence=events.append)
    assert previous==frozen
    if corrupt:
        assert len(runtime.provider.requests)>count and events
        assert [r['type'] for r in result['days'][0]['legs'][0]['routes']]==['公交+地铁']
    else:
        assert result['days']==previous['days'] and len(runtime.provider.requests)==count and events==[]


def test_mode_update_uses_new_task_mode_with_existing_task_identity(runtime):
    first=runtime.agent.chat_enhanced('synthetic-a','杭州一日游，只坐公交',start_new=True)
    before=task(runtime,first.conversation_id);count=len(runtime.provider.requests)
    second=runtime.agent.chat_enhanced('synthetic-a','这次只步行',conversation_id=first.conversation_id)
    after=task(runtime,first.conversation_id)
    assert after['task_id']==before['task_id'] and after['version']>before['version']
    assert after['itinerary']['route_preferences']['mode']=='walking'
    assert second.personalization_info['mode_execution']['requested_mode']=='walking'
    assert second.personalization_info['mode_execution']['task_version']==after['version']
    routes=second.tool_result['itinerary']['days'][0]['legs'][0]['routes']
    assert [r['type'] for r in routes]==['步行']
    assert [p for p,q in runtime.provider.requests[count:] if p!='/v3/place/text']==[
        '/v3/direction/transit/integrated','/v4/direction/bicycling','/v3/direction/driving','/v3/direction/walking']


@pytest.mark.parametrize('message',['杭州一日游','杭州一日游，不是只坐公交','杭州一日游，只坐公交或骑行'])
def test_default_and_negated_or_multiple_modes_remain_unrestricted(runtime,message):
    result=runtime.agent.chat_enhanced('synthetic-a',message,start_new=True)
    record=result.personalization_info['mode_execution']
    assert record['requested_mode']=='all' and record['source']=='default_or_unrestricted'
    assert '按当前任务保存的' not in result.message
    assert len(result.tool_result['itinerary']['days'][0]['legs'][0]['routes'])>1


def test_nonmatching_controlled_tool_results_keep_points_and_partial_run(runtime,monkeypatch):
    from agent.travel import journey
    monkeypatch.setattr(journey._ResolvedRouteTool,'execute',lambda *a,**kw:SimpleNamespace(data={'routes':[candidate('步行',5)]}))
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游，只坐公交',start_new=True)
    value=result.tool_result['itinerary'];leg=value['days'][0]['legs'][0]
    assert value['coverage']['places_verified']==2 and value['coverage']['legs_verified']==0
    assert leg['error_code']=='MODE_ROUTE_UNAVAILABLE' and leg['routes']==[]
    assert result.personalization_info['run']['status']=='partial'
    assert '不自动换成另一种方式' in result.message


@pytest.mark.parametrize('path',['/api/chat/enhanced','/api/chat/stream-trace','/api/chat/jobs'])
def test_explicit_transit_continuation_keeps_mode_in_all_response_transports(runtime,monkeypatch,path):
    from tests.test_road_continuation_loop29 import MESSAGE,action,http_call
    import server.chat_jobs as jobs_module
    jobs=jobs_module.ChatJobStore(max_running=1)
    monkeypatch.setattr(jobs_module,'get_chat_job_store',lambda:jobs)
    runtime.provider.route_failure=True
    first=runtime.agent.chat_enhanced('synthetic-a','杭州一日游，只坐公交',start_new=True,command_id='a'*32)
    runtime.provider.route_failure=False
    before=len(runtime.model.calls),len(runtime.provider.requests)
    data={'message':MESSAGE,'conversation_id':first.conversation_id,'plan_action':action(first),'command_id':'b'*32}
    try:
        output,host=http_call(runtime,path,data,monkeypatch)
        if path.endswith('enhanced'):value=output[-1]
        elif path.endswith('stream-trace'):
            stream=host.wfile.getvalue().decode('utf-8')
            assert 'event: error' not in stream
            value=json.loads(stream.split('event: done\ndata: ',1)[1].split('\n\n',1)[0])
        else:
            deadline=time.monotonic()+8
            while True:
                polled=jobs.poll('synthetic-a',output[-1]['job_id'])
                if polled['status']!='running':break
                assert time.monotonic()<deadline
                time.sleep(.01)
            assert polled['status']=='done';value=polled['result']
        info=value['personalization']['mode_execution']
        assert info==first.personalization_info['mode_execution']
        assert [r['type'] for r in value['tool_result']['itinerary']['days'][0]['legs'][0]['routes']]==['公交+地铁']
        assert len(runtime.model.calls)==before[0]
        assert [p for p,q in runtime.provider.requests[before[1]:]]==[
            '/v3/direction/transit/integrated','/v4/direction/bicycling','/v3/direction/driving','/v3/direction/walking']
        history=runtime.agent.short_term_memory.get_conversation_history(first.conversation_id)
        assert history[-1]['content']==value['message'] and '全天步行负担仍待核实' in value['message']
        from agent.commands import read_command_status
        assert read_command_status('synthetic-a','b'*32)['result']['personalization']['mode_execution']==info
    finally:jobs.shutdown(wait=True)
