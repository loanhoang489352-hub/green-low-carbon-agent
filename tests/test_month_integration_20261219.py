"""Isolated full-turn checks at the model boundary."""
from types import SimpleNamespace
import pytest

from tests.test_chat_context_trace import agent
from tests.test_memory_delivery_20261219 import writable
from memory.short_term import ShortTermMemory
from agent.turn_memory import personal_history_only


def test_correct_then_withdraw_in_live_session(agent, writable, monkeypatch):
    import llm
    import agent.tool_dispatcher as dispatcher
    sent = []
    lookups = []
    def chat(messages, **kw):
        sent.append(str(messages))
        return SimpleNamespace(content='已核对。', error=None, tool_calls=[])
    monkeypatch.setattr(llm, 'get_llm_client', lambda *args, **kw: SimpleNamespace(chat=chat))
    monkeypatch.setattr(dispatcher, 'registry_tools_to_openai_format', lambda *args: [])
    agent.dynamic_updater = SimpleNamespace(analyze_message=lambda *args, **kw: {})
    agent.short_term_memory = ShortTermMemory(db_path=writable.db_path.with_name('short_term.db'))
    agent.rag_enabled = True
    agent.rag_engine = SimpleNamespace(retrieve=lambda *a, **k: lookups.append('rag'))
    agent._live_search_section = lambda *a, **k: lookups.append('web')
    user = 'synthetic_a'
    first = agent.chat_enhanced(user, '请记住我预算6721元', start_new=True)
    cid = first.conversation_id
    original = writable.get_overview(user)['episodes'][0]
    corrected = writable.correct_item(user, original['memory_id'], '我预算7800元')
    assert corrected
    sent.clear()
    agent.chat_enhanced(user, '我之前说过的预算是多少？', cid)
    assert sent and '7800' in sent[-1] and '6721' not in str(sent)
    assert writable.forget_item(user, corrected)
    sent.clear()
    agent.chat_enhanced(user, '还记得我之前说过的预算吗？', cid)
    assert sent and '7800' not in str(sent) and '6721' not in str(sent)
    assert not lookups


def test_no_unowned_fallback_on_archive_miss(agent):
    assert agent._recent_conversation_history('new', user_id='alice') == []
    agent.short_term_memory.metadata['known'] = {'user_id': 'alice'}
    assert agent._recent_conversation_history('known', user_id='bob') == []
    with pytest.raises(LookupError):
        agent._recent_conversation_history('known', user_id='alice')


def test_recall_scope():
    assert personal_history_only('上次我说过的预算是多少？')
    assert not personal_history_only('我之前说过的电价政策是什么？')
    assert not personal_history_only('我之前说过什么，顺便查一下最新补贴')


def test_old_user_statement_reaches_model_within_archive_window(agent, writable, monkeypatch):
    from tests.test_month_memory_20261219 import put, message
    import llm
    import agent.tool_dispatcher as dispatcher
    archive = writable.db_path.with_name('short_term.db')
    put(archive, 'synthetic_a', 'past', [message('我的预算是6721元', 24*179)])
    put(archive, 'synthetic_a', 'old', [message('我的预算是3002元', 24*181)])
    put(archive, 'synthetic_b', 'other', [message('我的预算是8459元')])
    sent = []
    def chat(messages, **kw):
        sent.append(str(messages))
        return SimpleNamespace(content='已核对。', error=None, tool_calls=[])
    monkeypatch.setattr(llm, 'get_llm_client', lambda *args, **kw: SimpleNamespace(chat=chat))
    monkeypatch.setattr(dispatcher, 'registry_tools_to_openai_format', lambda *args: [])
    agent.dynamic_updater = SimpleNamespace(analyze_message=lambda *args, **kw: {})
    agent.chat_enhanced('synthetic_a', '我半年前说过的预算是多少？', start_new=True)
    assert sent and '6721' in sent[-1]
    assert '3002' not in str(sent) and '8459' not in str(sent)


def test_status_projection_is_typed_and_narrow():
    from agent.travel.presentation import presentation_snapshot
    progress = dict(confirmed=1, total=4, remaining=3)
    trip = dict(request_kind='itinerary', itinerary=dict(choice_progress=dict(progress, secret='no')))
    def saved():
        return presentation_snapshot(dict(intent='travel_planning', tool_result=trip))['tool_result']['itinerary']
    assert saved()['choice_progress'] == progress
    trip['itinerary']['choice_progress']['confirmed'] = True
    assert 'choice_progress' not in saved()
    energy = dict(request_kind='energy', energy=dict(can_confirm=False, confirmation_status='empty', secret='no'))
    snap = presentation_snapshot(dict(intent='energy_planning', tool_result=energy))
    assert snap['tool_result']['energy'] == {'can_confirm': False, 'confirmation_status': 'empty'}


def test_report_followup_cannot_promote_unconfirmed_snapshot():
    from tests.test_travel_report_followup_20261208 import Trace, route, agent_with, source
    a = agent_with([source(dict(route(), travel_stage='choosing'))])
    reply = a._existing_travel_report_response('synthetic-a', '下载上次出行报告', 'owned', Trace())
    assert not reply.tool_result and '待确认' in reply.message
