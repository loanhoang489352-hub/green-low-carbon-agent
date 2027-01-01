"""Regressions for real message assembly, isolated persistence and live execution events."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent.core import GreenAgent
from agent.conversation_store import ConversationStore, ConversationOwnershipError
from agent.intent import IntentRecognizer
from agent.routing import Demand, Router, advance_state, DialogueStateStore
from agent.trace import Trace
from db.connection import close_all
from memory.short_term import ShortTermMemory
from user_profile.user_profile import UserProfileManager


@pytest.fixture
def agent(tmp_path, monkeypatch):
    from agent.skills.profile_mining_skill import ProfileMiningSkill
    import agent.energy.household_store as households
    import agent.energy.delegation as delegation
    import agent.energy.weekly as weekly
    import paths
    monkeypatch.setenv('UNDERSTANDING_MODE', 'rules')
    monkeypatch.setenv('USE_REACT', 'true')
    monkeypatch.setenv('LLM_MOCK', 'false')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'synthetic-test-key')
    monkeypatch.setattr(ProfileMiningSkill, 'execute', lambda *args: SimpleNamespace(success=False))
    monkeypatch.setattr(households, 'load_profile', lambda *args: None)
    monkeypatch.setattr(delegation, 'get_delegation_level', lambda *args, **kw: 3)
    monkeypatch.setattr(weekly.WeeklyEnergy, 'exclusions', lambda *args: [])
    monkeypatch.setattr(paths, 'REPORTS_DIR', tmp_path / 'reports')
    obj = GreenAgent.__new__(GreenAgent)
    obj.intent_recognizer = IntentRecognizer()
    obj.profile_manager = UserProfileManager(tmp_path / 'profiles.db')
    obj.short_term_memory = ShortTermMemory(db_path=tmp_path / 'short.db')
    obj._dialogue_store = DialogueStateStore(tmp_path / 'dialogue.db')
    obj.conversation_store = ConversationStore()
    obj.conversation_store.reset()
    obj.active_conversations = obj.conversation_store._conversations
    obj.user_conversations = obj.conversation_store._user_index
    obj.use_langgraph = False
    obj.rag_enabled = False
    obj.rag_engine = None
    obj.long_term_memory = SimpleNamespace()
    obj.dynamic_updater = SimpleNamespace(analyze_message=lambda *args: {})
    obj._apply_dynamic_updates = lambda *args: {}
    yield obj
    close_all()
    obj.conversation_store.reset()


def test_exact_screenshot_request_and_clarification_choice_bypass_models():
    def fail(*args):
        raise AssertionError('Explicit request must not need classification')
    router = Router(IntentRecognizer(), SimpleNamespace(chat=fail))
    request = '根据当前的画像给出个性化家庭节能策略'
    decision = router.understand(request)
    assert (decision.act, decision.intent) == ('plan', 'energy_planning')
    old = Demand(domain='energy', act='clarify', message=request)
    state = advance_state({}, old, request)
    followup = router.understand('根据你的情况制定方案？', state)
    assert followup.act == 'plan' and followup.domain == 'energy'
    assert request in followup.message


def test_react_receives_prior_turn_and_saves_it_across_restart(agent, monkeypatch):
    import llm
    import agent.tool_dispatcher as dispatcher
    captured = []
    def chat(messages, **kwargs):
        captured.append(deepcopy(messages))
        return SimpleNamespace(content='记住了：建议不要增加额外支出。', error=None, tool_calls=[])
    monkeypatch.setattr(llm, 'get_llm_client', lambda: SimpleNamespace(chat=chat))
    monkeypatch.setattr(dispatcher, 'registry_tools_to_openai_format', lambda *args: [])
    statement = '请记住：这个测试家庭的改造预算是123元，方案不能买新设备。'
    inquiry = '我刚才说的预算是多少？这会怎样影响你的节能建议？'
    first = agent.chat_enhanced('alice', statement)
    second = agent.chat_enhanced('alice', inquiry, first.conversation_id)
    history = [m for m in captured[-1] if m['role'] != 'system']
    assert [(m['role'], m['content']) for m in history] == [
        ('user', statement), ('assistant', first.message), ('user', inquiry)]
    assert len(agent.get_conversation_history(second.conversation_id)) == 4
    # Repeating an identical turn is still an actual operation and must be stored.
    agent.chat_enhanced('alice', inquiry, first.conversation_id)
    assert len(agent.get_conversation_history(first.conversation_id)) == 6
    path = agent.short_term_memory.db_path
    close_all()
    agent.short_term_memory = ShortTermMemory(db_path=path)
    agent.conversation_store.reset()
    assert agent._manage_conversation('alice') == first.conversation_id
    assert len(agent._recent_conversation_history(first.conversation_id)) == 6
    with pytest.raises(ConversationOwnershipError):
        agent._manage_conversation('bob', first.conversation_id)


@pytest.mark.parametrize('text', ['我刚才说的预算是多少？这会怎样影响你的节能建议？',
    '你还记得我之前说的家庭节能限制吗？', '请记住：这个家庭预算123元，不买新设备。'])
@pytest.mark.parametrize('active', ['', 'energy'])
def test_history_questions_do_not_start_or_overwrite_planning(text, active, monkeypatch):
    monkeypatch.setenv('UNDERSTANDING_MODE', 'rules')
    state = {'active_domain': active, 'expected_slot': 'family_size',
             'recent': [{'role': 'user', 'content': '改造预算123元'}]}
    demand = Router(IntentRecognizer()).understand(text, state)
    assert (demand.domain, demand.act) == ('general', 'advise')
    updated = advance_state(state, demand, text)
    assert updated['active_domain'] == active and updated['expected_slot'] == 'family_size'


def test_legacy_clarification_history_is_restored_and_new_turn_saved(agent, monkeypatch):
    cid = 'legacy-clarification'
    request = '根据当前的画像给出个性化家庭节能策略'
    state = advance_state({}, Demand(domain='energy', act='clarify', message=request), request)
    state['recent'].append({'role': 'assistant', 'content': '你希望了解知识，还是制定方案？'})
    agent._dialogue_store.save('alice', cid, state)
    response = agent.chat_enhanced('alice', '根据你的情况制定方案？')
    assert response.conversation_id == cid
    assert '家里一共几口人' in response.message
    assert '了解相关知识' not in response.message
    assert len(agent.get_conversation_history(cid)) == 4
    assert agent.short_term_memory.metadata[cid]['user_id'] == 'alice'


def test_normal_answer_uses_history_and_cache_distinguishes_context(agent, monkeypatch):
    from agent.response import ResponseGenerator
    import llm
    import agent.cache as cache
    captured, cache_keys = [], []
    def cached(key, uid, profile):
        cache_keys.append((key, profile['_context_fingerprint']))
    monkeypatch.setattr(cache, 'get_query_cache', lambda: SimpleNamespace(
        get=cached, set=lambda *args: None))
    def chat(messages, **kwargs):
        captured.append(deepcopy(messages))
        return SimpleNamespace(content='碳排放需要结合对应活动数据和排放因子计算。', error=None)
    agent.dynamic_updater = SimpleNamespace(analyze_message=lambda *args: {})
    agent._apply_dynamic_updates = lambda *args: {}
    agent._get_recent_memories = lambda *args: []
    agent._recall_memories = lambda *args, **kwargs: []
    agent.use_llm = True
    agent.response_generator = ResponseGenerator(use_llm=True)
    monkeypatch.setattr(llm, 'get_llm_client', lambda: SimpleNamespace(chat=chat))
    monkeypatch.setattr(agent.response_generator, '_get_llm_client', lambda: SimpleNamespace(chat=chat))
    first = agent.chat_enhanced('alice', '什么是碳排放')
    second = agent.chat_enhanced('alice', '为什么需要排放因子', first.conversation_id)
    assert captured[-1][-3]['content'] == '什么是碳排放'
    assert captured[-1][-2]['content'] == first.message
    assert captured[-1][-1]['content'] == '为什么需要排放因子'
    assert cache_keys[0][0] == '什么是碳排放' and cache_keys[1][0] == '为什么需要排放因子'
    assert cache_keys[0][1] != cache_keys[1][1]
    assert len(agent.get_conversation_history(second.conversation_id)) == 4


@pytest.mark.parametrize('error', [None, '402 Insufficient Balance'])
def test_energy_uses_history_and_same_live_trace(agent, monkeypatch, error):
    # This test isolates explanation/streaming; intake is exercised separately.
    monkeypatch.setenv('ENERGY_INTAKE_AUTO', 'false')
    import llm
    from agent.context_builder import ContextBuilder
    captured, events = [], []
    def chat(messages, **kwargs):
        captured.append(deepcopy(messages))
        return SimpleNamespace(content='{"explanation":"基于已确认的家庭设备选择容易执行的节能行动，保持舒适并避免不必要的支出。","follow_up_questions":[]}', error=error)
    monkeypatch.setattr(llm, 'get_llm_client', lambda *args, **kwargs: SimpleNamespace(chat=chat))
    context = SimpleNamespace(profile_section='已确认家庭画像', knowledge_section='已确认行动依据',
        schema_section='字段约束', meta={}, render=lambda: 'context', char_count=lambda: 20)
    monkeypatch.setattr(ContextBuilder, 'build', lambda *args, **kwargs: context)
    agent.profile_manager.update_basic_info('alice', {'family_type': '2', 'region': '北京'})
    agent.profile_manager.update_profile('alice', {'behavior_profile': {'home_energy_usage':
        {'appliances': ['冰箱', '洗衣机'], 'monthly_electricity_bill': 150, 'uses_gas': False}}})
    trace = Trace(on_step=lambda entry: events.append(deepcopy(entry)))
    first = agent.chat_enhanced('alice', '根据当前的画像给出个性化家庭节能策略', trace=trace)
    assert first.personalization_info['llm_reasoner']['llm_used'] is (error is None)
    if error:
        assert '余额不足' in first.message and '规则方案' in first.message
        assert any(e['step'] == 'llm' and e['status'] == 'error' for e in first.trace)
    assert any(e['step'] == 'energy_planning' and e['status'] == 'running' for e in events)
    assert any(e['step'] == 'energy_planning' and e['status'] == 'done' for e in events)
    assert all(e['status'] != 'running' for e in first.trace)
    second = agent.chat_enhanced('alice', '保持舒适优先', first.conversation_id)
    history = [m for m in captured[-1] if m['role'] != 'system']
    assert history[0]['content'] == '根据当前的画像给出个性化家庭节能策略'
    assert history[1]['role'] == 'assistant'
    task_messages = [m['content'] for m in captured[-1] if m['role'] == 'system'
                     and 'current_conversation_task' in m['content']]
    assert task_messages and '根据当前的画像给出个性化家庭节能策略' in task_messages[0]
    assert '保持舒适优先' in task_messages[0]
    assert len(agent.get_conversation_history(second.conversation_id)) == 4


def test_tool_and_llm_events_are_emitted_during_execution(monkeypatch):
    import agent.tool_dispatcher as dispatcher
    events = []
    trace = Trace(on_step=lambda e: events.append(deepcopy(e)))
    calls = 0
    def chat(messages, **kwargs):
        nonlocal calls
        assert events[-1]['step'] == 'llm' and events[-1]['status'] == 'running'
        calls += 1
        return SimpleNamespace(content='完成' if calls == 2 else '', error=None,
            tool_calls=[] if calls == 2 else [{'id': 't1', 'name': 'synthetic_tool', 'arguments': '{}'}])
    def dispatch(*args, **kwargs):
        assert events[-1]['step'] == 'tool' and events[-1]['status'] == 'running'
        return {'success': True, 'output': {'source': 'synthetic'}}
    monkeypatch.setattr(dispatcher, 'registry_tools_to_openai_format', lambda *args: [{'type': 'function'}])
    monkeypatch.setattr(dispatcher, 'dispatch_tool_call', dispatch)
    result = dispatcher.run_react_loop([{'role': 'user', 'content': 'test'}],
        SimpleNamespace(chat=chat), trace=trace)
    assert result['content'] == '完成'
    assert len(trace.to_dict()) >= 3
    assert all(e['status'] == 'done' for e in trace.to_dict())
    assert {'llm', 'tool'} <= {e['step'] for e in events}
    assert all(any(e['id'] == done['id'] and done['status'] == 'done' for done in events)
               for e in events if e['status'] == 'running')


@pytest.mark.parametrize('with_tools', [False, True])
@pytest.mark.parametrize('error,reason', [
    ('APIStatusError: 402 Insufficient Balance request_id=internal', '余额不足'),
    ('APIConnectionError: Connection error', '检查网络'),
    ('APIStatusError: 401 invalid api key', '检查密钥'),
    ('APIStatusError: 429 rate limit', '频率限制'),
])
def test_model_failures_do_not_expose_mock_as_answer(with_tools, error, reason, monkeypatch):
    import agent.tool_dispatcher as dispatcher
    monkeypatch.setattr(dispatcher, 'registry_tools_to_openai_format',
                        lambda *args: [{'type': 'function'}] if with_tools else [])
    trace = Trace()
    llm = SimpleNamespace(chat=lambda *args, **kwargs: SimpleNamespace(
        content='推荐你短距离步行，自带环保袋。', tool_calls=[], error=error))
    result = dispatcher.run_react_loop([{'role': 'user', 'content': '预算是多少'}], llm, trace=trace)
    assert result['success'] is False and reason in result['content']
    assert '环保袋' not in result['content'] and 'request_id' not in result['content']
    assert trace.steps[-1]['status'] == 'error'


def test_chat_reports_provider_failure_and_saves_actual_status(agent, monkeypatch):
    import llm
    import agent.tool_dispatcher as dispatcher
    monkeypatch.setattr(dispatcher, 'registry_tools_to_openai_format', lambda *args: [])
    monkeypatch.setattr(llm, 'get_llm_client', lambda: SimpleNamespace(chat=lambda *args, **kw:
        SimpleNamespace(content='无关模板', tool_calls=[], error='402 Insufficient Balance')))
    response = agent.chat_enhanced('alice', '我之前说过的预算是多少？')
    assert '余额不足' in response.message and '无关模板' not in response.message
    assert response.personalization_info['model']['success'] is False
    assert response.trace[-1]['status'] == 'error'
    assert agent.get_conversation_history(response.conversation_id)[-1]['content'] == response.message


def test_sse_route_emits_running_events_before_llm_returns(agent, monkeypatch):
    import json
    from io import BytesIO
    import llm
    import llm.user_keys
    import agent.tool_dispatcher as dispatcher
    import utils.geolocate
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    monkeypatch.setenv('LLM_MOCK', 'true')
    monkeypatch.setattr(llm.user_keys, 'has_key', lambda *args: False)
    monkeypatch.setattr(dispatcher, 'registry_tools_to_openai_format', lambda *args: [])
    monkeypatch.setattr(utils.geolocate, 'best_location',
                        lambda **kwargs: SimpleNamespace(to_dict=lambda: {}, city=''))
    handler = SimpleNamespace(agent=agent, current_user={'user_id': 'alice'}, wfile=BytesIO(),
        send_response=lambda *args: None, send_header=lambda *args: None, end_headers=lambda: None)
    def chat(*args, **kwargs):
        # 回答尚未生成,调用方已收到 LLM running 事件。
        emitted = handler.wfile.getvalue().decode('utf-8')
        assert 'event: trace' in emitted and '"status": "running"' in emitted
        return SimpleNamespace(content='你之前提到的预算是123元。', error=None, tool_calls=[])
    monkeypatch.setattr(llm, 'get_llm_client', lambda: SimpleNamespace(chat=chat))
    registry = RouterRegistry()
    register_chat_routes(registry)
    route = registry.find('POST', '/api/chat/stream-trace')
    assert route.auth_required is True
    route.handler(handler, {'message': '我之前说过的预算是多少？', 'user_id': 'bob'})
    events = handler.wfile.getvalue().decode('utf-8').split('\n\n')
    final = next(json.loads(part.split('data: ', 1)[1]) for part in events if part.startswith('event: done'))
    assert final['message'] == '你之前提到的预算是123元。'
    assert all(entry['status'] != 'running' for entry in final['trace'])
    assert agent.short_term_memory.metadata[final['conversation_id']]['user_id'] == 'alice'
