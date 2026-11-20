"""Synthetic route failures: context recovery must stay owned and deliberate."""
from copy import deepcopy
import pytest
from agent.travel.recovery import recovery_demand, remember_route_failure


@pytest.fixture
def state():
    return {'active_domain':'travel','task_envelopes':{'travel':{
        'user_id':'u','conversation_id':'c','task_id':'t','status':'active',
        'goal':'从合成校园南门到合成商场坐公交'}}}


def fail(state):
    remember_route_failure(state,'从合成校园南门到合成商场坐公交',{'routes':[],'error_category':'unavailable'},user_id='u',conversation_id='c')


def demand(state,text,uid='u',cid='c'):
    return recovery_demand(state,text,user_id=uid,conversation_id=cid)


@pytest.mark.parametrize('text',['重试路线查询','重新查询路线','请重试','再查一次路线'])
def test_explicit_retry_restores_executed_request(state,text):
    fail(state)
    result=demand(state,text)
    assert result and result.message=='从合成校园南门到合成商场坐公交'
    assert result.relation=='resume'


def test_feedback_does_not_execute_and_confirmation_is_scoped(state):
    fail(state)
    assert demand(state,'是') is None
    result=demand(state,'当前存在上下文丢失')
    assert result.act=='clarify' and '合成校园南门' in result.question
    assert demand(state,'是').rule=='owned_route_retry'
    for text in ['否','不用','是，但终点改为车站','当前位置可以用','随便']:
        assert demand(state,text) is None


def test_deferred_retry_does_not_execute_or_schedule(state):
    fail(state)
    assert demand(state,'稍后重试路线查询').act=='clarify'
    assert demand(state,'是') is None
    assert demand(state,'重试路线查询').act=='plan'


def test_confirmation_expires_after_another_message_or_version(state):
    fail(state);demand(state,'上下文丢失')
    assert demand(state,'先说别的') is None
    assert demand(state,'是') is None
    state['task_envelopes']['travel']['version']=2
    assert demand(state,'重试') is None


@pytest.mark.parametrize('change',['owner','session','task','cancel','switch'])
def test_no_cross_owner_task_or_cancel_recovery(state,change):
    fail(state)
    task=state['task_envelopes']['travel']
    if change=='owner': assert demand(state,'重试',uid='other') is None;return
    if change=='session': assert demand(state,'重试',cid='other') is None;return
    if change=='task':task['task_id']='new'
    if change=='cancel':task['status']='cancelled'
    if change=='switch':state['active_domain']='energy'
    assert demand(state,'重试') is None


def test_success_clears_failed_request_and_empty_endpoints_not_stored(state):
    fail(state)
    remember_route_failure(state,'从合成校园南门到合成商场坐公交',{'routes':[{'mode':'transit'}]},user_id='u',conversation_id='c')
    assert 'travel_retry' not in state
    remember_route_failure(state,'到合成商场怎么走',{'routes':[]},user_id='u',conversation_id='c')
    assert 'travel_retry' not in state


def test_itinerary_never_ranks_lifecycle_and_operating_emissions_together(monkeypatch):
    from agent.core import GreenAgent
    from agent.travel import carbon
    def assessment(mode,*args):
        return {'carbon_kg':0 if mode=='步行' else .2,
                'carbon_boundary':'lifecycle' if mode=='公交' else 'operation',
                'carbon_factor_unit':'kgCO2e/人·km' if mode=='公交' else 'kgCO2/人·km',
                'carbon_factor_source':'https://example.invalid/reference'}
    monkeypatch.setattr(carbon,'assess_route_carbon',assessment)
    result=GreenAgent.__new__(GreenAgent)._build_itinerary_carbon_block('合成城市')
    assert 'lifecycle' in result and 'operation' in result
    assert '不能直接排序或相加' in result
    assert '仅用于排序' not in result
