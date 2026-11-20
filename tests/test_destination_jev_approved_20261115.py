"""Approved destination-only routing policy, using only MockTransport."""
import pytest
from agent.intent import IntentRecognizer
from agent.routing import Router
from tests.test_trace_profile_jev import jev


def test_new_destination_hits_travel_choice_once(jev):
    calls,control=jev;control['choice']='travel_plan'
    demand=Router(IntentRecognizer()).understand('我要去国家图书馆')
    assert (demand.source,demand.domain,demand.act,demand.rule)==('jev','travel','plan','explicit_route')
    assert demand.routing['applied'] is True and demand.routing['choice']=='travel_plan' and len(calls)==1


@pytest.mark.parametrize('failure',['low_confidence','http_402','conflict','connection_error'])
def test_destination_provider_failure_preserves_route_and_clarification(jev,monkeypatch,failure):
    calls,control=jev;control['choice']='travel_plan'
    if failure=='low_confidence':control['confidence']=.5
    if failure=='http_402':control['status']=402
    if failure=='conflict':control['choice']='energy_plan'
    if failure=='connection_error':
        import agent.routing.jev as module
        import httpx
        def offline(*a,**kw):raise httpx.ConnectError('synthetic')
        monkeypatch.setattr(module.httpx,'Client',offline)
    demand=Router(IntentRecognizer()).understand('我要去国家图书馆')
    assert (demand.source,demand.domain,demand.act,demand.rule)==('rules','travel','plan','explicit_route')
    assert demand.routing['applied'] is False and demand.routing['outcome']==('rule_conflict' if failure=='conflict' else failure)
    assert len(calls)==(0 if failure=='connection_error' else 1)


@pytest.mark.parametrize('mode',['off','shadow'])
def test_destination_still_respects_operating_mode(jev,monkeypatch,mode):
    calls,control=jev;control['choice']='travel_plan';monkeypatch.setenv('JEV_ROUTING_MODE',mode)
    demand=Router(IntentRecognizer()).understand('我要去国家图书馆')
    assert demand.source=='rules' and demand.domain=='travel' and demand.routing['applied'] is False
    assert len(calls)==(0 if mode=='off' else 1)


@pytest.mark.parametrize('text',['取消这次出行','取消','继续'])
def test_controls_do_not_start_jev(jev,text):
    calls,_=jev
    Router(IntentRecognizer()).understand(text,{'active_domain':'travel'})
    assert not calls


def test_existing_travel_confirmation_does_not_start_jev(jev):
    calls,_=jev
    Router(IntentRecognizer()).understand('确认',{'active_domain':'travel','travel_state':{'origin':'合成起点','destination':'合成终点'}})
    assert not calls
