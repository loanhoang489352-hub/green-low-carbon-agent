"""Unseen station, trade-off, graph and recovery cases with no provider access."""
from types import SimpleNamespace

import pytest

from agent.travel import strategies
from agent.travel.handler import graph_pair
from agent.travel.proposal import parse_proposal, install_proposal
from agent.turn_runtime import TurnRuntime, PolicyViolation, call, domain_tool
from agent.run_context import RunContext, activate_run, bind_run_journal
from agent.trace import JobCancelled, Trace


def route(line, duration, fare, count=1):
    return dict(type='公共交通（含铁路）', duration_min=duration, distance_km=180,
                line=line, transfer_count=count, cost_yuan=fare, journey_legs=[
                    dict(mode='rail',arrival_stop='合成东',destination_coord='120.12 30.18',arrival_adcode='330102')])


def sample():
    return {'days':[], 'arrival_plan':{'status':'verified',
        'routes':[route('快线',110,150), route('普线',142,76,2)]}}


HOTEL = dict(name='合成住宿',id='a',city='杭州市',lng=120.11,lat=30.20,
             status='verified',adcode='330102')


@pytest.mark.parametrize('coord,ok', [('120.12 30.18',True),(' 120.12, 30.18 ',True),
    ('120.12 30.18 extra',False),('nan,30',False),('0,0',False),('30.18,120.12',False)])
def test_station_only_uses_plausible_local_destination(coord,ok):
    journey=sample()
    for r in journey['arrival_plan']['routes']:
        r['journey_legs'][0]['destination_coord']=coord
    assert bool(strategies.station(journey,HOTEL))==ok
    for r in journey['arrival_plan']['routes']:
        r['journey_legs'][0]['arrival_adcode']='110101'
    assert not strategies.station(journey,HOTEL)


def test_missing_station_coordinate_requires_unambiguous_city_and_rail(monkeypatch):
    monkeypatch.setenv('GAODE_API_KEY','test')
    journey=sample()
    for r in journey['arrival_plan']['routes']:
        del r['journey_legs'][0]['destination_coord']
    points=[dict(name='合成东站',typecode='150200',cityname='杭州',adcode='330102',id='poi',location='120.12,30.18')]
    budget=SimpleNamespace(reason='',request=lambda *args:dict(status='1',pois=points))
    assert strategies.station(journey,HOTEL,budget)['name']=='合成东站'
    points.append(dict(points[0],id='other'))
    assert strategies.station(journey,HOTEL,budget) is None
    points.pop()
    points[0]['typecode']='120000'
    assert strategies.station(journey,HOTEL,budget) is None


def test_observed_duplicate_triggers_different_fare_and_respects_mode():
    journey=sample()
    trace=Trace()
    items=strategies.compare(journey,{},trace=trace)
    assert len(items)==2 and '76 元' in items[1]['description']
    assert trace.to_dict()[-1]['detail']['public_args']['checks'][-1]['origin']=='fallback'
    journey['arrival_plan']['routes'][1]['recommendation_eligible']=False
    assert len(strategies.compare(journey,{}))==1
    assert not strategies.compare(journey,dict(route_preferences={'mode':'walking'}))


def test_validated_model_order_is_executed_in_runtime(monkeypatch):
    monkeypatch.setenv('GREEN_AGENT_LOOP_DECIDER','model')
    monkeypatch.setenv('GREEN_AGENT_CENTRAL_LOOP','1')
    model=dict(duration_days=1,base_city='杭州')
    proposal=dict(schema_version=1,days=[dict(day=1,city='杭州',stops=[dict(name='西湖')])],
                  compare_by=['fare','duration'])
    install_proposal(model,parse_proposal(proposal,model))
    rt=TurnRuntime()
    def policy():
        return (yield call('domain.finalize',domain_tool,'travel.compare',strategies.compare,sample(),model))
    items=rt.drive(policy())
    assert items[0]['title'].startswith('跨城票价') and len(items)==2
    assert [n['action'] for n in rt.events][2:4]==['compare.fare','compare.duration']
    assert any(n['action']=='compare.carbon' for n in rt.events)
    with pytest.raises(PolicyViolation):
        rt.invoke(call('compare.walk',lambda:None))
    for invalid in (['report.check'], ['fare','fare'], [{'tool':'write'}], 'fare', ['fare']*5):
        proposal['compare_by']=invalid
        assert 'compare_by' not in parse_proposal(proposal,model)
    monkeypatch.setenv('GREEN_AGENT_LOOP_DECIDER','rules')
    assert '普线' not in str(strategies.compare(sample(),model)[0])


def test_paired_graph_comparison_holds_pins_constant_and_counts_only_rendered():
    actions=[{'action':a,'basis':'普通'} for a in ['提醒一','步行路线','公交提醒','铁路提醒','骑行提醒']]
    actions.insert(1,{'action':'固定偏好','basis':'本次选择的自然游'})
    shown,control=graph_pair(actions,set())
    assert shown[0]['action']=='固定偏好' and not control['changed']
    _,below=graph_pair(actions,{'公交'},limit=2)
    assert below['selection_changed'] and below['positions_changed']==1
    shown,paired=graph_pair(actions,{'步行'})
    assert paired['changed'] and not paired['selection_changed']
    assert [x['action'] for x in shown[:2]]==['固定偏好','步行路线']
    _,hidden=graph_pair(actions,{'自然'},limit=1)
    assert not hidden['changed']


def test_wal_reader_detects_external_cancellation_and_closes(tmp_path,monkeypatch):
    import paths
    from agent.routing.demand import DialogueStateStore,initialize_dialogue_wal
    from agent.run_cancellation import request_run_cancel
    monkeypatch.setattr(paths,'DATA_DIR',tmp_path)
    assert initialize_dialogue_wal()
    store=DialogueStateStore()
    ctx=RunContext('fixture','chat')
    with pytest.raises(JobCancelled):
        with activate_run(ctx):
            bind_run_journal(store)
            ctx.checkpoint()
            ctx.record_step(dict(step='react',id=1,status='done'))
            assert not ctx.journal._reader.in_transaction and not ctx.journal._step_writer.in_transaction
            request_run_cancel(store.path,'fixture','chat',ctx.run_id)
            ctx.checkpoint()
    assert ctx.journal._reader is None and ctx.journal._step_writer is None


def test_stream_status_and_phase_rollback_together(tmp_path):
    import sqlite3
    from contextlib import closing
    from server.stream_runs import StreamRunStore
    store=StreamRunStore(tmp_path/'runs.db')
    sid,_=store.start_run('fixture','request',{'message':'test'})
    with closing(store._connect()) as db:
        db.execute("CREATE TRIGGER block BEFORE UPDATE OF phase ON stream_runs WHEN NEW.phase='fail' BEGIN SELECT RAISE(ABORT,'test'); END")
    with store.event_writer():
        with pytest.raises(sqlite3.IntegrityError):
            store.append_event(sid,'status',{'phase':'fail'})
        assert store.events_since(sid)==[]
        assert store.append_event(sid,'status',{'phase':'ok'})==1
        assert store.get_run(sid)['phase']=='ok'
    assert not hasattr(store._event_worker,'connection')


def test_terminal_visible_after_release_even_if_result_publication_fails(tmp_path,monkeypatch):
    import threading
    from server import stream_runs,chat_jobs
    store=stream_runs.StreamRunStore(tmp_path/'stream.db')
    jobs=chat_jobs.ChatJobStore(max_running=1,max_queued=1)
    monkeypatch.setattr(chat_jobs,'get_chat_job_store',lambda:jobs)
    sid,_=store.start_run('fixture','request',{'message':'test'})
    entered,finish=threading.Event(),threading.Event()
    # The result row and terminal event now commit atomically. Inject a failure
    # at the remaining post-commit boundary, the in-memory notification.
    hub=stream_runs.get_hub()
    publish=hub.publish
    def faulty(stream_id,event):
        if stream_id == sid and event.type == stream_runs.EVENT_RESULT:
            entered.set()
            finish.wait(5)
            raise RuntimeError('synthetic event error after durable commit')
        return publish(stream_id,event)
    monkeypatch.setattr(hub,'publish',faulty)
    agent=SimpleNamespace(chat_enhanced=lambda *a,**kw:SimpleNamespace(message='synthetic',conversation_id='chat'))
    try:
        stream_runs.spawn_run(sid,'fixture',{'message':'test'},agent,store=store)
        assert entered.wait(4)
        assert store.get_run(sid)['status']=='done' and not jobs.account_busy('fixture')
        result_events=[e for e in store.events_since(sid) if e['type']==stream_runs.EVENT_RESULT]
        assert len(result_events)==1 and result_events[0]['data']['message']=='synthetic'
        replacement=jobs.reserve_stream_turn('fixture')
    finally:
        finish.set()
        jobs.shutdown(wait=True)
    assert jobs.account_busy('fixture')
    replacement()
    assert store.get_run(sid)['status']=='done'

