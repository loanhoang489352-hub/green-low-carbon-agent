import asyncio
from types import SimpleNamespace
import pytest
from agent.core import EnhancedAgentResponse
from agent.commands import CommandLedger
from server.errors import APIError
from tests.test_chat_polling import routes, Handler, call
from tests.test_experience_chat_entry_20261028 import chat

KEY='6'*32

@pytest.fixture
def entry(chat,routes,monkeypatch):
    agent,provider=chat
    registry,_,_=routes
    calls=[]
    def business(user_id,message,cid,**kwargs):
        calls.append((user_id,message,cid))
        return EnhancedAgentResponse(message='合成统一回答',conversation_id=cid,intent='knowledge_query',suggestions=['合成建议'])
    monkeypatch.setattr(agent,'_chat_enhanced_impl',business)
    monkeypatch.setattr(agent,'chat',lambda *a,**kw:pytest.fail('legacy basic execution entered'))
    return registry,Handler(user='synthetic-a',agent=agent),agent,provider,calls

def test_basic_http_uses_persistent_command_run_and_cold_replay(entry):
    registry,handler,agent,provider,calls=entry
    body={'message':'合成问题','command_id':KEY,'start_new':True,'user_id':'synthetic-b'}
    first=call(registry,handler,'POST','/api/chat',body)[1]
    assert {'message','conversation_id','intent','suggestions','tool_result'}<=set(first)
    assert first['personalization']['run']['status']=='done'
    assert first['personalization']['command']['replayed'] is False
    record=CommandLedger(agent._dialogue_store).get('synthetic-a',KEY)
    assert record['status']=='done'
    from memory.short_term import ShortTermMemory
    agent.short_term_memory=ShortTermMemory(agent.short_term_memory.db_path)
    second=call(registry,handler,'POST','/api/chat',body)[1]
    assert second['personalization']['command']['replayed'] is True
    assert second['personalization']['run']['run_id']==first['personalization']['run']['run_id']
    assert len(calls)==1 and calls[0][0]=='synthetic-a'
    assert len(agent.short_term_memory.get_archived_history(first['conversation_id'],user_id='synthetic-a'))==2
    assert not provider.requests

def test_basic_http_same_command_changed_input_conflicts(entry):
    registry,handler,agent,provider,calls=entry
    call(registry,handler,'POST','/api/chat',{'message':'合成一','command_id':KEY,'start_new':True})
    with pytest.raises(APIError) as exc:
        call(registry,handler,'POST','/api/chat',{'message':'合成二','command_id':KEY,'start_new':True})
    assert exc.value.status==409 and len(calls)==1 and not provider.requests

@pytest.mark.parametrize('body',[{}, {'message':''},{'message':'   '},{'message':'x','command_id':'bad'},{'message':'x'*8001}])
def test_invalid_basic_inputs_never_enter_business(entry,body):
    registry,handler,_,provider,calls=entry
    with pytest.raises(APIError) as exc:call(registry,handler,'POST','/api/chat',body)
    assert exc.value.status in (400,413) and not calls and not provider.requests

def test_basic_without_command_remains_supported(entry):
    registry,handler,_,provider,calls=entry
    value=call(registry,handler,'POST','/api/chat',{'message':'合成兼容'})[1]
    assert value['message']=='合成统一回答' and len(calls)==1 and not provider.requests

def test_basic_cancellation_keeps_structured_conflict(entry,monkeypatch):
    registry,handler,agent,_,calls=entry
    def cancelled(*a,**kw):raise asyncio.CancelledError('private-value')
    monkeypatch.setattr(agent,'_chat_enhanced_impl',cancelled)
    with pytest.raises(APIError) as exc:call(registry,handler,'POST','/api/chat',{'message':'合成取消','command_id':KEY})
    assert exc.value.status==409 and exc.value.extra['reason_code']=='COMMAND_CANCELLED'
    assert 'private-value' not in str(exc.value)
    assert CommandLedger(agent._dialogue_store).get('synthetic-a',KEY)['status']=='cancelled'

def test_foreign_conversation_fails_before_basic_execution(entry):
    registry,handler,agent,provider,calls=entry
    foreign=agent.conversation_store.get_or_create('synthetic-b','foreign-synthetic')
    with pytest.raises(APIError) as exc:
        call(registry,handler,'POST','/api/chat',{'message':'合成问题','conversation_id':foreign.conversation_id,'command_id':KEY})
    assert exc.value.status==403 and not calls and not provider.requests

def test_basic_browser_location_reaches_same_trusted_enrichment(entry,monkeypatch):
    registry,handler,agent,provider,calls=entry
    import utils.geolocate
    seen=[]
    monkeypatch.setattr(utils.geolocate,'best_location',lambda **kw:SimpleNamespace(to_dict=lambda:{'source':'synthetic','lat':1,'lng':2}))
    def enhanced(*args,**kwargs):
        seen.append(kwargs)
        return EnhancedAgentResponse(message='合成',conversation_id='synthetic-location',intent='knowledge_query')
    monkeypatch.setattr(agent,'chat_enhanced',enhanced)
    loc={'lat':1,'lng':2,'accuracy':3,'timestamp':100,'coordinate_system':'wgs84'}
    call(registry,handler,'POST','/api/chat',{'message':'合成位置问题','location':loc,'start_new':True,'command_id':KEY})
    assert handler._browser_location==loc and seen[0]['user_location']=={'source':'synthetic','lat':1,'lng':2}
    assert seen[0]['start_new'] is True and seen[0]['command_id']==KEY
    assert not calls and not provider.requests

@pytest.mark.parametrize('path',['/api/chat/stream','/api/agent/react'])
def test_unvalidated_standalone_engines_fail_closed_before_io(routes,path,monkeypatch):
    registry,_,_=routes
    def forbidden(*a,**kw):pytest.fail('unvalidated execution or I/O entered')
    import llm,utils.geolocate
    monkeypatch.setattr(llm,'get_llm_client',forbidden)
    monkeypatch.setattr(utils.geolocate,'best_location',forbidden)
    handler=Handler(user='synthetic-a',agent=SimpleNamespace(chat_enhanced=forbidden))
    handler.send_response=handler.send_header=handler.end_headers=forbidden
    with pytest.raises(APIError) as exc:call(registry,handler,'POST',path,{'message':'合成请求'})
    assert exc.value.status==503 and exc.value.extra['reason_code']=='EXECUTION_PROTOCOL_NOT_READY'
    assert registry.find('POST',path).auth_required

