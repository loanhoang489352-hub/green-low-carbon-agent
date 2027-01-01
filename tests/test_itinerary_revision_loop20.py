"""Finite observation-driven revision on normally constructed isolated runtime."""
import json
from copy import deepcopy
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
import pytest

from tests.test_agent_stage_tasks_loop11 import runtime


MISSING='未匹配的合成展览馆'


def candidates(runtime,monkeypatch,names):
    # Exercise post-intake revision directly, independent of the intake UI.
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')
    def chat(messages,**kwargs):
        runtime.model.calls.append(messages)
        return SimpleNamespace(content=json.dumps({'schema_version':1,'days':[{'day':1,'city':'杭州',
            'stops':[{'name':name} for name in names]}],'assumptions':['住宿与起点待确认']},ensure_ascii=False),
            error=None,model=runtime.model.model)
    monkeypatch.setattr(runtime.model,'chat',chat)


@pytest.mark.parametrize('names',[['西湖博物馆',MISSING,'断桥'],['西湖博物馆',MISSING]])
def test_unmatched_automatic_candidate_is_removed_from_current_artifact(runtime,monkeypatch,names):
    candidates(runtime,monkeypatch,names)
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='f'*32)
    task=runtime.agent._dialogue_store.load('synthetic-a',result.conversation_id)['task_envelopes']['travel']
    assert MISSING not in result.message
    assert MISSING not in json.dumps(task['itinerary']['proposal'],ensure_ascii=False)
    assert MISSING not in json.dumps(result.tool_result,ensure_ascii=False)
    assert result.personalization_info['domain_execution']['revision']=={'status':'applied','passes':1}
    journey=result.tool_result['itinerary']
    assert journey['coverage']['http_calls']==len(names)==len(runtime.provider.requests)
    assert len(runtime.model.calls)==1
    assert result.personalization_info['run']['budget']['model_calls']==1
    assert result.personalization_info['run']['budget']['tool_calls']==1
    assert journey['days'][0]['legs']==[]
    assert journey['coverage']['partial'] is (len(names)==3)
    assert [p['place_index'] for p in journey['days'][0]['places']]==list(range(1,len(names)))
    assert ('verified_routes' in journey['missing_fields']) is (len(names)==3)
    assert result.personalization_info['domain_execution']['phases']==[
        'prepare','propose','execute','validate','revise','execute','validate','finalize']
    from server.conversation_archive import read_history
    history=read_history('synthetic-a',result.conversation_id)
    assert history[-1]['content']==result.message
    assert MISSING not in json.dumps(history[-1]['metadata']['presentation'],ensure_ascii=False)
    before_requests,before_models=len(runtime.provider.requests),len(runtime.model.calls)
    again=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='f'*32)
    assert again.message==result.message and again.tool_result==result.tool_result
    assert (len(runtime.provider.requests),len(runtime.model.calls))==(before_requests,before_models)


@pytest.fixture
def observed_work(monkeypatch):
    """Real journey parser over a controlled public provider; no DB or network."""
    from agent.domain_execution import DomainInvocation
    from agent.travel.handler import ItineraryWork
    from agent.travel.itinerary import seed_itinerary,save_day_suggestions
    from agent.travel.proposal import install_proposal, render_proposal
    from agent.travel import journey
    from tests.test_itinerary_map_entry_20261029 import PublicPlaces
    import socket
    def deny(*args,**kwargs): pytest.fail('uncontrolled network')
    monkeypatch.setattr(socket.socket,'connect',deny)
    provider=PublicPlaces()
    monkeypatch.setattr(journey,'urlopen',provider.open)
    monkeypatch.setattr(journey,'MIN_REQUEST_INTERVAL',0)
    monkeypatch.setenv('GAODE_API_KEY','synthetic-key')
    def build(names=None,*,second=False):
        model=seed_itinerary('杭州两日游' if second else '杭州一日游')
        names=names or ['西湖博物馆',MISSING,'断桥']
        days=[{'day':1,'city':'杭州','stops':[{'name':name} for name in names]}]
        if second: days.append({'day':2,'city':'杭州','stops':[{'name':'灵隐寺'},{'name':'飞来峰'}]})
        install_proposal(model,{'schema_version':1,'days':days,
            'assumptions':[MISSING+'停留时间待确认','住宿与起点待确认']})
        text=render_proposal(model['proposal'],model['duration_days'])
        save_day_suggestions(model,text)
        task={'task_id':'synthetic-task','version':3,'status':'active','user_id':'synthetic-a',
              'conversation_id':'synthetic-chat','goal':'杭州两日游' if second else '杭州一日游','updates':[]}
        value=deepcopy(model);value.update(task_id=task['task_id'],task_version=3,allow_proposed_candidates=True)
        evidence=journey.build_journey(value,text)
        work=ItineraryWork(DomainInvocation('synthetic-a','synthetic-chat','安排杭州景点'),SimpleNamespace(),
                           model=model,task=task,text=text,journey=evidence)
        return work,provider
    return build


def test_reprojection_keeps_point_sources_time_and_other_day_geometry_without_io(observed_work):
    from agent.travel.revision import propose_revision
    from agent.travel.selection import selected_point
    work,provider=observed_work(second=True)
    original=deepcopy(work)
    requests=len(provider.requests)
    revised=propose_revision(work)
    assert work==original and revised.removed_count==1 and revised.changed_days==(1,)
    assert len(provider.requests)==requests
    assert revised.journey['days'][1]==original.journey['days'][1]
    old,new=original.journey['days'][0],revised.journey['days'][0]
    assert new['observed_at']==old['observed_at'] and new['signature']!=old['signature']
    for before,after in zip(old['places'],new['places']):
        assert {k:v for k,v in before.items() if k!='place_index'}=={k:v for k,v in after.items() if k!='place_index'}
    assert new['legs']==[] and new['unloaded_leg_count']==1
    assert revised.journey['coverage']['http_calls']==work.journey['coverage']['http_calls']
    assert revised.journey['coverage']['reused_days']==0
    assert revised.journey['coverage']['legs_verified']==1
    assert MISSING not in json.dumps(revised.model['proposal'],ensure_ascii=False)
    task={**work.task,'itinerary':revised.model}
    action={'type':'travel_place','task_id':task['task_id'],'task_version':3,'day':1,'place_index':3,'poi_id':'b'}
    with pytest.raises(ValueError): selected_point(task,action)
    with pytest.raises(ValueError, match='earlier'):
        selected_point(task,{**action,'place_index':2})
    first = task['itinerary']['journey']['days'][0]['places'][0]
    first['selection_status'] = 'user_confirmed'
    assert selected_point(task,{**action,'place_index':2})['id']=='b'


@pytest.mark.parametrize('names',[[MISSING,'西湖博物馆','断桥'],['西湖博物馆','断桥',MISSING]])
def test_end_removal_preserves_existing_adjacent_road_exactly(observed_work,names):
    from agent.travel.revision import propose_revision
    work,provider=observed_work(names)
    old=deepcopy(work.journey)
    result=propose_revision(work)
    assert result.journey['days'][0]['legs']==old['days'][0]['legs']
    assert result.journey['coverage']['status']=='verified'
    assert len(provider.requests)==old['coverage']['http_calls']


@pytest.mark.parametrize('case',[
    'rule','selection','wiki_enabled','wiki_text','wiki_sources','wiki_error','wiki_unknown',
    'task_owner','task_chat','paused','task_version','journey_version','journey_task','legacy','mixed',
    'proposal_error','budget','budget_reason','unplanned','confirmed','required','goal','update','message',
    'old_observation','no_fresh_observation','alternatives','unknown_status','pending_point','confirmed_point',
    'no_retained_point','bad_position','bad_coordinates','stale_proposal','incomplete_days','unaffected_edit'])
def test_constraints_or_insufficient_evidence_prevent_automatic_removal(observed_work,case):
    from agent.travel.revision import propose_revision
    work,provider=observed_work()
    day=work.journey['days'][0]
    if case=='rule': work.generation='rule'
    elif case=='selection': work.selection_only=True
    elif case=='wiki_enabled': work.invocation=replace(work.invocation,wiki_context={'enabled':True})
    elif case=='wiki_text': work.invocation=replace(work.invocation,wiki_context={'enabled':False,'context':'synthetic'})
    elif case=='wiki_sources': work.invocation=replace(work.invocation,wiki_context={'enabled':False,'sources':['synthetic']})
    elif case=='wiki_error': work.invocation=replace(work.invocation,wiki_context={'enabled':False,'error':'unavailable'})
    elif case=='wiki_unknown': work.invocation=replace(work.invocation,wiki_context=SimpleNamespace())
    elif case=='task_owner': work.task['user_id']='other'
    elif case=='task_chat': work.task['conversation_id']='other'
    elif case=='paused': work.task['status']='paused'
    elif case=='task_version': work.task['version']=True
    elif case=='journey_version': work.journey['task_version']=2
    elif case=='journey_task': work.journey['task_id']='other'
    elif case in ('legacy','mixed'): work.journey['proposal_format']=case
    elif case=='proposal_error': work.model['proposal_error']='invalid_model_output'
    elif case=='budget': work.journey['coverage']['budget_limited']=True
    elif case=='budget_reason': work.journey['coverage']['budget_reason']='deadline'
    elif case=='unplanned': work.journey['coverage']['unplanned_days']=1
    elif case=='confirmed': work.model['confirmed_places']={'1':{'1':deepcopy(day['places'][0])}}
    elif case=='required': work.model['day_stops']={'1':{'stops':['西湖博物馆',MISSING,'断桥']}}
    elif case=='goal': work.task['goal']+='，要去'+MISSING
    elif case=='update': work.task['updates']=['我想去'+MISSING]
    elif case=='message': work.invocation=replace(work.invocation,message='请保留'+MISSING)
    elif case=='old_observation': day['observed_at']-=1801
    elif case=='no_fresh_observation': work.journey['observations']=[]
    elif case=='alternatives': day['unresolved_places'][0]['candidate_alternatives']=[{'id':'synthetic'}]
    elif case=='unknown_status': day['unresolved_places'][0]['status']='provider_unavailable'
    elif case=='pending_point': day['places'][0]['selection_status']='assistant_proposed_candidate'
    elif case=='confirmed_point': day['places'][0]['selection_status']='user_confirmed'
    elif case=='no_retained_point': day['places']=[]
    elif case=='bad_position': day['places'][0]['place_index']=3
    elif case=='bad_coordinates': day['places'][0]['lng']=float('nan')
    elif case=='stale_proposal': day['requested_places']=['西湖博物馆','断桥']
    elif case=='incomplete_days': work.model['duration_days']=2
    elif case=='unaffected_edit': work.editing=True;work.model['invalidated_days']=[2]
    count=len(provider.requests)
    assert propose_revision(work) is None
    assert len(provider.requests)==count


def test_no_empty_day_and_disabled_wiki_is_distinct_from_wiki_material(observed_work):
    from agent.travel.revision import propose_revision
    work,_=observed_work([MISSING])
    assert propose_revision(work) is None
    work,_=observed_work()
    work.invocation=replace(work.invocation,wiki_context={
        'enabled':False,'context':'','sources':[],'revision':'','fingerprint':''})
    assert propose_revision(work) is not None


@pytest.mark.parametrize('change',['version','task_id','user_id','conversation_id','status','active_domain'])
def test_fresh_store_scope_check_refuses_revision_without_overwriting_work(observed_work,change):
    from agent.travel.handler import ItineraryHandler
    from agent.domain_execution import DomainValidation
    from agent.routing.state_version import StateConflict
    from agent.run_context import RunContext,activate_run
    work,provider=observed_work()
    latest=deepcopy(work.task)
    state={'active_domain':'travel','task_envelopes':{'travel':latest}}
    if change=='active_domain': state['active_domain']='energy'
    elif change=='version': latest['version']+=1
    else: latest[change]='other'
    handler=ItineraryHandler(SimpleNamespace(load_state=lambda *a:state),SimpleNamespace())
    before=deepcopy(work)
    with activate_run(RunContext('synthetic-a','synthetic-chat')):
        with pytest.raises(StateConflict): handler.revise(work,DomainValidation('partial','fixture'))
    assert work==before and len(provider.requests)==3


def test_handler_revision_stays_in_same_run_and_rejects_second_execution(observed_work):
    from agent.travel.handler import ItineraryHandler
    from agent.domain_execution import DomainValidation
    from agent.run_context import RunContext,activate_run
    work,provider=observed_work()
    state={'active_domain':'travel','task_envelopes':{'travel':deepcopy(work.task)}}
    handler=ItineraryHandler(SimpleNamespace(load_state=lambda *a:state),SimpleNamespace())
    validation=DomainValidation('partial','fixture')
    assert handler.revision_requested(work,validation) is False
    assert handler.revise(work,validation).applied is False
    context=RunContext('synthetic-a','synthetic-chat')
    with activate_run(context):
        assert handler.revision_requested(work,validation)
        revised=handler.revise(work,validation)
        assert revised.applied and revised.work is work
        assert handler.execute(work) is work
        assert handler.revision_requested(work,validation) is False
        assert handler.revise(work,validation).applied is False
        with pytest.raises(RuntimeError): handler.execute(work)
        assert context.budget.summary()['model_calls']==context.budget.summary()['tool_calls']==0
    assert len(provider.requests)==3


def test_assumption_dependency_is_removed_from_saved_other_day_display(observed_work):
    from agent.travel.handler import ItineraryHandler
    from agent.domain_execution import DomainValidation
    from agent.run_context import RunContext,activate_run
    work,provider=observed_work(second=True)
    unchanged=deepcopy(work.journey['days'][1])
    assert MISSING in work.model['day_suggestions']['2']['text']
    state={'active_domain':'travel','task_envelopes':{'travel':deepcopy(work.task)}}
    handler=ItineraryHandler(SimpleNamespace(load_state=lambda *a:state),SimpleNamespace())
    with activate_run(RunContext('synthetic-a','synthetic-chat')):
        handler.revise(work,DomainValidation('partial','fixture'))
        handler.execute(work)
    assert work.revision.changed_days==(1,) and work.revision.presentation_days==(1,2)
    assert MISSING not in json.dumps(work.model,ensure_ascii=False)
    assert work.journey['days'][1]==unchanged


def test_post_revision_cas_conflict_preserves_new_state_and_saves_no_reply(runtime,monkeypatch):
    from agent.travel.handler import ItineraryHandler
    from agent.routing.demand import DialogueStateStore
    from agent.routing.state_version import StateConflict
    candidates(runtime,monkeypatch,['西湖博物馆',MISSING,'断桥'])
    original=ItineraryHandler.finalize
    captured=[]
    def finalize(handler,work,validation):
        assert work.revision_executed
        other=DialogueStateStore(runtime.agent._dialogue_store.path)
        state=other.load_for_update('synthetic-a',work.invocation.conversation_id)
        state['external_winner']='new-current-task'
        other.save('synthetic-a',work.invocation.conversation_id,state)
        captured.append(work.invocation.conversation_id)
        return original(handler,work,validation)
    monkeypatch.setattr(ItineraryHandler,'finalize',finalize)
    with pytest.raises(StateConflict):
        runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='f'*32)
    latest=runtime.agent._dialogue_store.load('synthetic-a',captured[0])
    assert latest['external_winner']=='new-current-task'
    assert not latest['task_envelopes']['travel']['itinerary'].get('journey')
    assert not runtime.agent.short_term_memory.get_conversation_history(captured[0])


def revision_handler(*,validation_status='partial',applied=True,hook=lambda name:None):
    from agent.domain_execution import DomainRevision,DomainValidation
    from tests.test_domain_handler_loop7 import Handler
    class Revising(Handler):
        def revision_requested(self,work,validation):
            self.call('revision_requested')
            return True
        def revise(self,work,validation):
            self.call('revise')
            return DomainRevision(work,applied)
        def validate(self,work):
            self.call('validate')
            return DomainValidation(validation_status if self.calls.count('validate')==2 else 'partial','fixture')
    return Revising(hook)


@pytest.mark.parametrize('validation_status',['partial','complete'])
@pytest.mark.parametrize('already_partial',[False,True])
def test_runner_revises_at_most_once_and_final_validation_preserves_prior_partial(validation_status,already_partial):
    from agent.domain_execution import DomainInvocation,run_domain
    from agent.run_context import RunContext,activate_run
    handler=revision_handler(validation_status=validation_status)
    context=RunContext('synthetic-a','synthetic-chat')
    if already_partial: context.completion_status='partial'
    with activate_run(context):
        result=run_domain(handler,DomainInvocation('synthetic-a','synthetic-chat','fixture'))
    assert handler.calls.count('revise')==handler.calls.count('revision_requested')==1
    assert handler.calls.count('execute')==handler.calls.count('validate')==2
    assert result.personalization_info['domain_execution']['validation']['status']==validation_status
    assert context.status==('partial' if already_partial or validation_status=='partial' else 'done')


@pytest.mark.parametrize('stop_at',['revision_requested','revise','second_execute','second_validate'])
@pytest.mark.parametrize('reason',['cancel','deadline'])
def test_stops_during_revision_do_not_finalize_or_reset_parent_budget(stop_at,reason):
    from agent.domain_execution import DomainInvocation,run_domain
    from agent.run_context import RunContext,activate_run
    from agent.tool_runtime import RunBudget,RuntimeLimit
    from agent.trace import JobCancelled
    clock=[0.0];stop=Event();seen={}
    def hook(name):
        seen[name]=seen.get(name,0)+1
        if name==stop_at or (stop_at=='second_'+name and seen[name]==2):
            if reason=='cancel': stop.set()
            else: clock[0]=2.0
    handler=revision_handler(hook=hook)
    context=RunContext('synthetic-a','synthetic-chat',cancel_event=stop,
                       budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0]))
    with pytest.raises(JobCancelled if reason=='cancel' else RuntimeLimit):
        with activate_run(context):
            run_domain(handler,DomainInvocation('synthetic-a','synthetic-chat','fixture',cancel_event=stop))
    assert 'finalize' not in handler.calls and handler.calls.count('revise')<=1


@pytest.mark.parametrize('contract',['request','revision','revalidation','applied'])
def test_invalid_revision_contract_is_rejected_before_delivery(contract):
    from agent.domain_execution import DomainInvocation,DomainRevision,run_domain
    handler=revision_handler()
    if contract=='request': handler.revision_requested=lambda *a:1
    elif contract=='revision': handler.revise=lambda *a:{'applied':True}
    elif contract=='applied': handler.revise=lambda *a:DomainRevision(a[0],1)
    else:
        original=handler.validate
        def validate(work):
            if 'revise' in handler.calls: return {'status':'complete'}
            return original(work)
        handler.validate=validate
    with pytest.raises(TypeError):
        run_domain(handler,DomainInvocation('synthetic-a','synthetic-chat','fixture'))
    assert 'finalize' not in handler.calls


def test_declined_revision_does_not_execute_again():
    from agent.domain_execution import DomainInvocation,run_domain
    handler=revision_handler(applied=False)
    result=run_domain(handler,DomainInvocation('synthetic-a','synthetic-chat','fixture'))
    assert handler.calls.count('execute')==handler.calls.count('validate')==1
    assert result.personalization_info['domain_execution']['revision']=={'status':'not_applied','passes':1}
