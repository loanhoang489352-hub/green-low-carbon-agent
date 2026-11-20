"""Optional graph contracts with controlled invoke, no graph/model service."""
from asyncio import CancelledError
import sqlite3
from types import SimpleNamespace
import pytest
from agent.langgraph_agent import LangGraphAgent,LangGraphResponse
from agent.trace import JobCancelled
from agent.tool_runtime import RuntimeLimit
from agent.commands import CommandConflict
from tests.test_experience_chat_entry_20261028 import chat


def graph_agent(value=None,error=None):
    agent=LangGraphAgent.__new__(LangGraphAgent)
    def invoke(state,config):
        if error is not None:raise error
        return value or {'response_message':'合成正常graph回答','intent':'greeting'}
    agent.graph=SimpleNamespace(invoke=invoke)
    return agent


def test_plain_graph_error_is_failure_and_never_public_exception_text():
    with pytest.raises(RuntimeError) as caught:
        graph_agent(error=ValueError('synthetic-private-provider-detail')).chat('synthetic-a','你好','graph-66')
    assert caught.value.code=='GRAPH_EXECUTION_FAILED'
    assert 'synthetic-private' not in str(caught.value)


@pytest.mark.parametrize('error',[CancelledError(),JobCancelled(),RuntimeLimit('RUN_DEADLINE','synthetic')])
def test_control_exception_retains_same_object(error):
    with pytest.raises(type(error)) as caught:graph_agent(error=error).chat('synthetic-a','你好','graph-66')
    assert caught.value is error


def test_normal_graph_response_stays_compatible():
    value=graph_agent().chat('synthetic-a','你好','graph-66')
    assert value.message=='合成正常graph回答' and value.intent=='greeting'
    assert value.conversation_id=='graph-66' and value.metadata=={}


@pytest.mark.parametrize('failure',['invoke','intent','metadata','malformed_metadata'])
def test_enhanced_graph_failure_seals_failed_run_command_and_no_fake_artifact(chat,monkeypatch,failure):
    agent,provider=chat
    agent.use_langgraph=True
    if failure=='invoke':agent.langgraph_agent=graph_agent(error=ValueError('synthetic-private-66'))
    else:
        response=LangGraphResponse(message='synthetic-failed',conversation_id='unused',intent='error' if failure=='intent' else 'greeting',
                                   metadata={'error':'synthetic-private-66'} if failure=='metadata' else [] if failure=='malformed_metadata' else {})
        def legacy(user,message,cid):response.conversation_id=cid;return response
        agent.langgraph_agent=SimpleNamespace(chat=legacy)
    with pytest.raises(RuntimeError) as caught:
        agent.chat_enhanced('synthetic-a','你好',start_new=True,command_id='6'*32)
    assert getattr(caught.value,'code',None)=='GRAPH_EXECUTION_FAILED'
    with sqlite3.connect(agent._dialogue_store.path) as conn:
        assert conn.execute('SELECT status FROM agent_runs').fetchone()[0]=='failed'
        assert conn.execute('SELECT status,result_hash FROM agent_commands').fetchone()==('failed',None)
        assert conn.execute('SELECT COUNT(*) FROM agent_public_plan_snapshots').fetchone()[0]==0
    with pytest.raises(CommandConflict):agent.chat_enhanced('synthetic-a','你好',start_new=True,command_id='6'*32)
    assert provider.transit()==[]


def test_enhanced_normal_graph_completes_and_replays(chat):
    agent,_=chat;agent.use_langgraph=True;agent.langgraph_agent=graph_agent()
    first=agent.chat_enhanced('synthetic-a','你好',start_new=True,command_id='7'*32)
    replay=agent.chat_enhanced('synthetic-a','你好',start_new=True,command_id='7'*32)
    assert first.message==replay.message=='合成正常graph回答'
    assert first.personalization_info['run']['status']=='done'
    assert replay.personalization_info['command']['replayed'] is True


@pytest.mark.parametrize('error',[CancelledError(),JobCancelled(),RuntimeLimit('RUN_DEADLINE','synthetic-control-66')])
def test_enhanced_control_never_turns_into_graph_success(chat,error):
    agent,_=chat;agent.use_langgraph=True;agent.langgraph_agent=graph_agent(error=error)
    with pytest.raises(type(error)) as caught:
        agent.chat_enhanced('synthetic-a','你好',start_new=True,command_id='8'*32)
    assert caught.value is error
    expected='failed' if isinstance(error,RuntimeLimit) else 'cancelled'
    with sqlite3.connect(agent._dialogue_store.path) as conn:
        assert conn.execute('SELECT status FROM agent_runs').fetchone()[0]==expected
        assert conn.execute('SELECT status,result_hash FROM agent_commands').fetchone()==(expected,None)


def test_actual_graph_error_response_cannot_leave_done_command(chat):
    agent,_=chat;agent.use_langgraph=True;agent.langgraph_agent=graph_agent(error=ValueError('synthetic-private-graph-66'))
    try:
        agent.chat_enhanced('synthetic-a','你好',start_new=True,command_id='9'*32)
    except RuntimeError as error:
        assert getattr(error,'code',None)=='GRAPH_EXECUTION_FAILED'
    with sqlite3.connect(agent._dialogue_store.path) as conn:
        assert conn.execute('SELECT status FROM agent_runs').fetchone()[0]=='failed'
        assert conn.execute('SELECT status,result_hash FROM agent_commands').fetchone()==('failed',None)
