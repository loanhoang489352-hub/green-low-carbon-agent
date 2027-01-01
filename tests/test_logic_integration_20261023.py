"""Synthetic contract regressions; no network, provider calls or production data."""
from copy import deepcopy
from types import SimpleNamespace
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from agent.core import GreenAgent, EnhancedAgentResponse
from agent.trace import Trace
from agent.routing import DialogueStateStore
from agent.routing.task_context import bind_task_owners
from memory.short_term import ShortTermMemory
from db.connection import close_all


@pytest.fixture
def memory(tmp_path):
    result = ShortTermMemory(tmp_path / 'short.db')
    yield result
    close_all()


def _fail_meta(memory):
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute("CREATE TRIGGER fail_meta BEFORE INSERT ON conversation_meta "
                     "BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END")


def test_round_and_ownership_commit_together_and_survive_restart(memory):
    assert memory.add_messages('c', [{'role': 'user', 'content': '问题'},
                                    {'role': 'assistant', 'content': '回答'}], user_id='alice')
    close_all()
    restored = ShortTermMemory(memory.db_path)
    assert [m['content'] for m in restored.get_conversation_history('c')] == ['问题', '回答']
    assert restored.metadata['c']['user_id'] == 'alice'
    assert restored.metadata['c']['message_count'] == 2


@pytest.mark.parametrize('existing', [True, False])
def test_metadata_failure_rolls_back_message_row_and_cache(memory, existing):
    if existing:
        assert memory.add_message('c', 'user', '旧内容')
    before = deepcopy(memory.get_conversation_history('c'))
    meta = deepcopy(memory.metadata)
    _fail_meta(memory)
    assert memory.add_messages('c', [{'role': 'user', 'content': '新问题'},
                                    {'role': 'assistant', 'content': '新回答'}], user_id='alice') is False
    assert memory.get_conversation_history('c') == before
    assert memory.metadata == meta
    close_all()
    restored = ShortTermMemory(memory.db_path)
    assert restored.get_conversation_history('c') == before
    assert restored.metadata == meta


def test_owner_cannot_be_rebound_and_failed_delete_keeps_cache(memory, monkeypatch):
    assert memory.add_messages('c', [{'role': 'user', 'content': '原问题'}], user_id='alice')
    assert memory.set_conversation_user('c', 'bob') is False
    assert memory.add_messages('c', [{'role': 'user', 'content': '他人'}], user_id='bob') is False
    monkeypatch.setattr(memory, '_delete_from_db', lambda cid: False)
    assert memory.delete_conversation('c') is False
    assert memory.get_conversation_history('c')[0]['content'] == '原问题'
    assert memory.metadata['c']['user_id'] == 'alice'


def test_concurrent_rounds_do_not_overwrite_each_other(memory):
    def append(i):
        return memory.add_messages('c', [{'role': 'user', 'content': f'Q{i}'},
                                         {'role': 'assistant', 'content': f'A{i}'}], user_id='alice')
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert all(pool.map(append, range(15)))
    history = memory.get_conversation_history('c')
    assert len(history) == 30 and memory.metadata['c']['message_count'] == 30
    assert all(history[i]['content'][1:] == history[i + 1]['content'][1:] for i in range(0, 30, 2))


@pytest.mark.parametrize('fail', [True, False])
@pytest.mark.parametrize('streaming', [True, False])
def test_chat_receipt_reports_actual_transaction(memory, fail, streaming, tmp_path):
    agent = GreenAgent.__new__(GreenAgent)
    agent.short_term_memory = memory
    agent._manage_conversation = lambda uid, cid: 'c'
    agent._dialogue_store = DialogueStateStore(tmp_path / 'dialogue.db')
    def respond(*args, **kwargs):
        if streaming:
            kwargs['on_delta']('回答')
        return EnhancedAgentResponse('回答', 'c', 'knowledge')
    agent._chat_enhanced_impl = respond
    if fail:
        _fail_meta(memory)
    chunks = []
    response = agent.chat_enhanced('alice', '问题', 'c', on_delta=chunks.append)
    receipt = response.personalization_info['conversation_commit']
    assert receipt == {'status': 'failed' if fail else 'saved', 'saved': not fail}
    assert ('未保存成功' in response.message) is fail
    assert ''.join(chunks) == response.message
    step = next(s for s in response.trace if s['label'] == '保存本轮对话')
    assert step['status'] == ('error' if fail else 'done')
    assert len(memory.get_conversation_history('c')) == (0 if fail else 2)


@pytest.mark.parametrize('scope,status,expected', [('same', 'active', True), ('new', 'active', False),
    ('other-account', 'active', False), ('same', 'cancelled', False), ('same', 'paused', False)])
def test_real_react_payload_uses_scoped_task_and_memories(monkeypatch, scope, status, expected):
    import llm
    import agent.tools as tools
    import agent.tool_dispatcher as dispatcher
    import memory.working as working
    import user_profile.wiki_context as wiki
    from agent.energy import delegation
    agent = GreenAgent.__new__(GreenAgent)
    agent.profile_manager = SimpleNamespace(get_profile=lambda uid: {'user_id': uid})
    state = bind_task_owners({'task_envelopes': {'energy': {'goal': '原目标：不买设备、保持舒适',
        'status': status, 'version': 1, 'updates': []}}}, 'alice', 'old')
    agent._dialogue_store = SimpleNamespace(load=lambda uid, cid: state)
    agent.rag_enabled = False
    agent.intent_recognizer = SimpleNamespace(recognize=lambda *a: SimpleNamespace())
    agent._live_search_section = lambda *a: ''
    agent._react_system_prompt = lambda: '规则'
    agent._recent_conversation_history = lambda cid: [{'role': 'user', 'content': '近期消息'}]
    recalled = []
    agent._recall_memories = lambda q, uid, **kw: recalled.append(uid) or [{'content': '跨会话偏好：少用一次性用品'}]
    monkeypatch.setattr(working, 'get_working_memory', lambda: SimpleNamespace(
        snapshot_for_prompt=lambda uid, **kw: '工作资料：本周行动进度'))
    monkeypatch.setattr(wiki, 'prepare_wiki_context', lambda *a: {})
    monkeypatch.setattr(llm, 'get_llm_client', lambda: object())
    monkeypatch.setattr(tools, 'get_registry', lambda: SimpleNamespace(list_all=lambda: []))
    monkeypatch.setattr(delegation, 'get_delegation_level', lambda uid, **kw: 3)
    captured = {}
    def run(messages, *args, **kwargs):
        captured.update(messages=deepcopy(messages), kwargs=kwargs)
        return {'success': True, 'content': '回答', 'tool_calls': [], 'steps': 1}
    monkeypatch.setattr(dispatcher, 'run_react_loop', run)
    uid, cid = ('bob', 'old') if scope == 'other-account' else ('alice', 'new' if scope == 'new' else 'old')
    agent.chat_react(uid, '请回顾限制', cid, trace=Trace(), user_city='城市线索')
    content = '\n'.join(m['content'] for m in captured['messages'])
    assert ('原目标：不买设备' in content) is expected
    assert '工作资料：本周行动进度' in content and '跨会话偏好：少用一次性用品' in content
    assert recalled == [uid]
    assert captured['messages'][-1] == {'role': 'user', 'content': '请回顾限制'}
    assert captured['kwargs']['ctx']['user_id'] == uid
    assert captured['kwargs']['ctx']['delegation_level'] == 3


def test_shared_prompt_contains_task_memory_and_estimate_without_truncating_question():
    from llm import build_chat_prompt
    profile = {'user_id': 'alice', 'behavior_profile': {'home_energy_usage': {
        'monthly_electricity_bill': 218, '_evidence': {'monthly_electricity_bill': {
            'value': 218, 'status': 'estimated', 'estimated': True, 'period': 'monthly', 'source': 'chat_explicit'}}}}}
    state = bind_task_owners({'task_envelopes': {'energy': {'goal': '不买新设备',
        'status': 'active', 'version': 1, 'updates': ['更正：最多两条']}}}, 'alice', 'c')
    from agent.routing.task_context import task_prompt_message
    prompt = build_chat_prompt('按最新要求回答', user_profile=profile, wiki_context={},
        conversation_id='c', task_context=task_prompt_message(state, 'energy', user_id='alice', conversation_id='c'),
        recent_memories=[{'content': '长期偏好：简短'}], working_memory='本周已完成两次', rag_context='背景资料')
    content = '\n'.join(m['content'] for m in prompt)
    for value in ('estimated', 'monthly', 'chat_explicit', '不买新设备', '最多两条', '长期偏好：简短', '本周已完成两次'):
        assert value in content
    assert prompt[-1] == {'role': 'user', 'content': '按最新要求回答'}


def test_nested_save_is_deferred_and_profile_warning_is_streamed_once(memory, tmp_path):
    from agent.profile_commit import record_commit
    from agent.conversation_commit import conversation_writes_deferred
    agent = GreenAgent.__new__(GreenAgent)
    agent.short_term_memory = memory
    agent._manage_conversation = lambda uid, cid: 'c'
    agent._dialogue_store = DialogueStateStore(tmp_path / 'dialogue.db')
    def respond(uid, message, cid, **kwargs):
        assert conversation_writes_deferred(uid, cid)
        assert not conversation_writes_deferred('other', cid)
        assert agent._save_conversation(cid, uid, message, '回答') is False
        assert memory.get_conversation_history(cid) == []
        record_commit(kwargs['trace'], saved=False, candidate_count=1)
        kwargs['on_delta']('回答')
        return EnhancedAgentResponse('回答', cid, 'knowledge')
    agent._chat_enhanced_impl = respond
    chunks = []
    reply = agent.chat_enhanced('alice', '问题', 'c', on_delta=chunks.append)
    assert ''.join(chunks) == reply.message
    assert reply.message.count('部分个人信息未保存成功') == 1
    assert len(memory.get_conversation_history('c')) == 2
    assert memory.get_conversation_history('c')[-1]['content'] == reply.message
    assert not conversation_writes_deferred('alice', 'c')


@pytest.mark.parametrize('defer', [False, True])
def test_graph_uses_model_with_empty_workspace_and_atomic_round(memory, monkeypatch, defer):
    import ast
    from datetime import datetime
    from pathlib import Path
    from contextlib import nullcontext
    import agent.cache as cache
    import memory.short_term as stm
    import memory.working as working
    import memory.consolidation as consolidation
    import user_profile.wiki_context as wiki
    from agent.cache import query_cache
    from agent.conversation_commit import defer_conversation_writes
    from llm import build_chat_prompt
    source = Path(__file__).parents[1] / 'src/agent/graph/nodes.py'
    cls = next(n for n in ast.parse(source.read_text(encoding='utf-8')).body
               if isinstance(n, ast.ClassDef) and n.name == 'AgentNodes')
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in ('generate_response', 'recognize_intent')]
    namespace = {'AgentState': dict, 'datetime': datetime}
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(source), 'exec'), namespace)
    monkeypatch.setattr(wiki, 'prepare_wiki_context', lambda *a: {})
    monkeypatch.setattr(working, 'get_working_memory', lambda: SimpleNamespace(snapshot_for_prompt=lambda *a, **kw: ''))
    monkeypatch.setattr(stm, 'get_short_term_memory', lambda: memory)
    monkeypatch.setattr(consolidation, 'get_consolidator', lambda: SimpleNamespace(
        update_conversation_activity=lambda *a: None, update_message_count=lambda *a, **kw: None, consolidate=lambda *a: None))
    monkeypatch.setattr(query_cache, 'model_cache_identity', lambda *a: {})
    monkeypatch.setattr(cache, 'get_query_cache', lambda: SimpleNamespace(get=lambda *a: None, set=lambda *a: None))
    captured = []
    def answer(**kwargs):
        ctx = kwargs['context']
        captured.extend(build_chat_prompt(kwargs['user_input'], user_profile=ctx.user_profile,
            user_id=ctx.user_id, conversation_id=ctx.conversation_id, task_context=ctx.task_context,
            working_memory=kwargs['working_memory'], wiki_context={}))
        return '按任务生成的回答'
    node = SimpleNamespace(initialize=lambda: None, _response_generator=SimpleNamespace(_use_llm=True, generate_with_llm=answer),
        _intent_recognizer=SimpleNamespace(recognize=lambda text: SimpleNamespace(intent=SimpleNamespace(value='advice_request'),
            confidence=1, entities={}, context={}, suggested_response_type='advice')))
    task = bind_task_owners({'task_envelopes': {'energy': {'goal': '保持舒适不买设备',
        'status': 'active', 'version': 1, 'updates': []}}, 'active_domain': 'energy'}, 'alice', 'c')
    state = {'user_id': 'alice', 'conversation_id': 'c', 'message': '继续', 'profile': {}, 'metadata': {'task_state': task}}
    recognized = namespace['recognize_intent'](node, state)
    assert memory.get_conversation_history('c') == []
    assert recognized['metadata']['task_state'] == task
    with defer_conversation_writes('alice', 'c') if defer else nullcontext():
        result = namespace['generate_response'](node, {**state, **recognized})
    assert any('保持舒适不买设备' in m['content'] for m in captured)
    assert result['response_message'] == '按任务生成的回答'
    assert len(memory.get_conversation_history('c')) == (0 if defer else 2)
    assert result['personalization_info']['conversation_commit']['status'] == ('deferred' if defer else 'saved')
