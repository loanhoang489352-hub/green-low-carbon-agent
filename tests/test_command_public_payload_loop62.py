import pytest
from agent.commands import _stable_command_payload, CommandLedger, CommandUnavailable
from agent.core import EnhancedAgentResponse
from agent.profile_commit import record_commit
from tests.test_experience_chat_entry_20261028 import chat

KEY='c'*32


def stub_turn(agent, monkeypatch, profile_status, existing_understanding=None):
    def impl(user_id,message,cid,*,trace,**kwargs):
        if profile_status!='unchanged':
            record_commit(trace,updated_fields=['synthetic.field'],saved=True,revision=7)
        if profile_status=='failed':
            record_commit(trace,updated_fields=['synthetic.failed'],saved=False)
        original=agent._dialogue_store.load
        def load(*args,**kw):
            state=original(*args,**kw)
            return {**state,'last_decision':{'synthetic_decision':'bounded-test'}}
        monkeypatch.setattr(agent._dialogue_store,'load',load)
        info={'original':'kept'}
        if existing_understanding is not None:info['understanding']=existing_understanding
        return EnhancedAgentResponse(message='合成回答',conversation_id=cid,intent='knowledge_query',
            personalization_info=info,profile_updates={'base':'kept'})
    monkeypatch.setattr(agent,'_chat_enhanced_impl',impl)


@pytest.mark.parametrize('profile_status',['saved','unchanged','failed'])
def test_first_archive_and_cold_replay_have_identical_public_business_payload(chat,monkeypatch,profile_status):
    agent,provider=chat
    stub_turn(agent,monkeypatch,profile_status)
    first=agent.chat_enhanced('synthetic-a','合成提问',start_new=True,command_id=KEY)
    original=_stable_command_payload(first)
    archive=agent.short_term_memory.get_archived_history(first.conversation_id,user_id='synthetic-a')
    artifact=archive[-1]['metadata']['command_result']
    assert artifact['payload']==original
    assert original['personalization_info']['profile_commit']['status']==profile_status
    assert original['personalization_info']['understanding']=={'synthetic_decision':'bounded-test'}
    assert original['profile_updates']==({'base':'kept'} if profile_status=='unchanged' else {'base':'kept','updated_fields':['synthetic.field']})
    from memory.short_term import ShortTermMemory
    agent.short_term_memory=ShortTermMemory(agent.short_term_memory.db_path)
    monkeypatch.setattr(agent,'_chat_enhanced_impl',lambda *args,**kwargs:pytest.fail('replay executed business'))
    replay=agent.chat_enhanced('synthetic-a','合成提问',start_new=True,command_id=KEY)
    assert _stable_command_payload(replay)==original
    assert replay.trace==first.trace
    replay.profile_updates['new']='caller-only'
    assert artifact['payload']==original
    assert not provider.requests


def test_understanding_read_error_cannot_leave_successful_archive_receipt(chat,monkeypatch):
    agent,provider=chat
    def impl(user_id,message,cid,*,trace,**kwargs):
        monkeypatch.setattr(agent._dialogue_store,'load',lambda *args,**kwargs:(_ for _ in ()).throw(RuntimeError('synthetic read failure')))
        return EnhancedAgentResponse(message='合成未交付回答',conversation_id=cid,intent='knowledge_query')
    monkeypatch.setattr(agent,'_chat_enhanced_impl',impl)
    with pytest.raises(RuntimeError,match='synthetic read failure'):
        agent.chat_enhanced('synthetic-a','合成提问',start_new=True,command_id=KEY)
    record=CommandLedger(agent._dialogue_store).get('synthetic-a',KEY)
    assert agent.short_term_memory.get_conversation_history(record['conversation_id'])==[]
    assert record['status']=='failed'
    assert not provider.requests


def test_existing_understanding_is_preserved_in_first_and_replay(chat,monkeypatch):
    agent,provider=chat
    stub_turn(agent,monkeypatch,'unchanged',existing_understanding={'existing':'kept'})
    first=agent.chat_enhanced('synthetic-a','合成提问',start_new=True,command_id=KEY)
    replay=agent.chat_enhanced('synthetic-a','合成提问',start_new=True,command_id=KEY)
    assert first.personalization_info['understanding']=={'existing':'kept'}
    assert _stable_command_payload(first)==_stable_command_payload(replay)
    assert not provider.requests


def test_failed_message_save_does_not_publish_a_successful_receipt(chat,monkeypatch):
    agent,provider=chat
    stub_turn(agent,monkeypatch,'saved')
    monkeypatch.setattr(agent,'_save_conversation',lambda *args,**kwargs:False)
    with pytest.raises(CommandUnavailable):
        agent.chat_enhanced('synthetic-a','合成提问',start_new=True,command_id=KEY)
    record=CommandLedger(agent._dialogue_store).get('synthetic-a',KEY)
    assert record['status']=='failed' and record['result_hash'] is None
    assert agent.short_term_memory.get_conversation_history(record['conversation_id'])==[]
    assert not provider.requests
