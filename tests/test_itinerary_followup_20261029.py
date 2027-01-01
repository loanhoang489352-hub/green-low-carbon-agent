"""Synthetic itinerary edits through real task persistence and enhanced chat."""
from copy import deepcopy
from types import SimpleNamespace
import json

import pytest

from agent.routing.demand import Demand, advance_state
from agent.routing.task_context import bind_task_owners
from agent.travel.itinerary import itinerary_turn, apply_itinerary_change
from tests.test_experience_chat_entry_20261028 import chat


GOAL = '这周末我想从上海虹桥站去杭州玩两天'


def base_state():
    state = advance_state({}, Demand(domain='travel', act='plan', intent='travel_planning', message=GOAL), GOAL)
    bind_task_owners(state, 'alice', 'session-a')
    return state


def decide(state, text, **scope):
    return itinerary_turn(state, text, user_id=scope.get('user_id', 'alice'), conversation_id=scope.get('conversation_id', 'session-a'))


def test_day_edit_keeps_original_goal_id_origin_duration_and_invalidates_dependents():
    state = base_state()
    old = deepcopy(state['task_envelopes']['travel'])
    state['travel_retry'] = {'task_id': old['task_id']}
    state['task_envelopes']['travel']['itinerary']['day_suggestions'] = {'1': {'text': '保留第一天建议', 'source': 'assistant_proposal'}, '2': {'text': '旧第二天'}}
    text = '我第二天打算去苏州'
    demand = decide(state, text)
    assert (demand.domain, demand.act, demand.relation) == ('travel', 'update', 'continue')
    updated = advance_state(state, demand, text)
    task = updated['task_envelopes']['travel']
    assert task['task_id'] == old['task_id'] and task['goal'] == GOAL
    assert task['version'] == old['version'] + 1 and task['updates'] == [text]
    model = task['itinerary']
    assert model['origin'] == '上海虹桥站' and model['duration_days'] == 2
    assert model['day_stops']['2']['stops'] == ['苏州']
    assert model['day_suggestions']['1']['text'] == '保留第一天建议' and '2' not in model['day_suggestions']
    assert updated['last_requests']['travel'] == GOAL and 'travel_retry' not in updated
    assert state['task_envelopes']['travel'] == {**old, 'itinerary': state['task_envelopes']['travel']['itinerary']}


@pytest.mark.parametrize('text', ['如果第二天去苏州呢', '第二天去苏州合适吗', '朋友第二天打算去苏州', '上次第二天去苏州怎么安排的'])
def test_advisory_never_changes_itinerary(text):
    state = base_state();before = deepcopy(state['task_envelopes'])
    demand = decide(state, text)
    assert demand.act == 'advise' and not demand.itinerary_change
    assert advance_state(state, demand, text)['task_envelopes'] == before


@pytest.mark.parametrize('text', ['第五天去苏州', '第二天不去杭州', '两天后去苏州'])
def test_ambiguous_or_out_of_range_only_asks_relevant_question(text):
    state = base_state();before = deepcopy(state['task_envelopes'])
    demand = decide(state, text)
    assert demand.act == 'clarify' and not demand.itinerary_change
    assert '出发地' not in demand.question and '目的地' not in demand.question
    assert advance_state(state, demand, text)['task_envelopes'] == before


@pytest.mark.parametrize('text', ['下周再去成都玩三天', '现在从公司到公园怎么走', '我另开一趟行程去武汉玩两天'])
def test_new_trip_and_navigation_not_merged(text):
    assert decide(base_state(), text) is None


def test_add_stop_preserves_return_and_duration_edits_are_separate_from_day_index():
    state = base_state()
    demand = decide(state, '第二天还去苏州，晚上回杭州')
    assert demand.itinerary_change['stops'] == ['杭州', '苏州', '杭州']
    state = advance_state(state, demand, demand.message)
    demand = decide(state, '再玩两天')
    state = advance_state(state, demand, demand.message)
    assert state['task_envelopes']['travel']['itinerary']['duration_days'] == 4
    assert state['task_envelopes']['travel']['itinerary']['day_stops']['2']['stops'] == ['杭州', '苏州', '杭州']
    version = state['task_envelopes']['travel']['version']
    demand = decide(state, '再玩两天')
    state = advance_state(state, demand, demand.message)
    assert state['task_envelopes']['travel']['version'] == version + 1
    assert state['task_envelopes']['travel']['itinerary']['duration_days'] == 6


def test_ordinal_and_relative_date_are_not_total_duration():
    from agent.travel.request import parse_travel_request
    assert parse_travel_request('三天后从上海去杭州玩两天').days == 2
    assert parse_travel_request('第二天去苏州玩三天').days == 3


@pytest.mark.parametrize('problem', ['owner', 'session', 'cancelled', 'paused', 'new_route'])
def test_scope_and_lifecycle_cannot_recover_another_itinerary(problem):
    state = base_state();scope = {}
    if problem == 'owner': scope['user_id'] = 'bob'
    elif problem == 'session': scope['conversation_id'] = 'session-b'
    elif problem in ('paused', 'cancelled'): state['task_envelopes']['travel']['status'] = problem
    else:
        text = '从车站到公园怎么走'
        state = advance_state(state, Demand(domain='travel', act='plan', intent='travel_planning', relation='continue', message=text), text)
    assert decide(state, '第二天去苏州', **scope) is None


def test_stale_or_cross_scope_patch_rejected_before_mutation():
    state = base_state();task = state['task_envelopes']['travel'];patch = decide(state, '第二天去苏州').itinerary_change
    for key, wrong in [('base_task_id','other-task'), ('base_version',999), ('user_id','bob'), ('conversation_id','other-session')]:
        changed = {**patch, key:wrong};before = deepcopy(task)
        with pytest.raises(ValueError): apply_itinerary_change(task, changed)
        assert task == before


def test_legacy_overwritten_goal_is_recovered_only_from_this_session_user_messages():
    state = base_state();text = '第二天打算去苏州'
    # Seed the persisted OLD broken shape; the fixed updater no longer creates it.
    task = state['task_envelopes']['travel']
    task.update(goal=text, updates=[])
    for key in ('itinerary', 'task_kind', 'request_state'):
        task.pop(key, None)
    state['recent'].append({'role': 'user', 'content': text})
    state['last_requests']['travel'] = text
    state['last_decision'] = {'domain': 'travel', 'relation': 'continue'}
    assert state['task_envelopes']['travel']['goal'] == text
    demand = decide(state, '第二天改去无锡')
    fixed = advance_state(state, demand, demand.message)['task_envelopes']['travel']
    assert fixed['goal'] == GOAL and fixed['restored_from_session_history'] is True
    assert fixed['itinerary']['origin'] == '上海虹桥站' and fixed['itinerary']['day_stops']['2']['stops'] == ['无锡']


def test_real_chat_repeated_day_update_survives_reopened_store_and_keeps_history(chat):
    agent, provider = chat
    first = agent.chat_enhanced('synthetic-a', GOAL, start_new=True)
    initial = agent._dialogue_store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    for city in ('苏州', '无锡'):
        result = agent.chat_enhanced('synthetic-a', f'我第二天打算去{city}', first.conversation_id)
        assert result.tool_result['request_kind'] == 'itinerary' and not result.tool_result.get('routes')
        assert '出发地**' not in result.message and '当前位置' not in result.message
        assert f'第2天｜{city}' in result.message and '第1天｜杭州' in result.message
    from agent.routing import DialogueStateStore
    task = DialogueStateStore(agent._dialogue_store.path).load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    assert task['task_id'] == initial['task_id'] and task['goal'] == GOAL
    assert task['itinerary']['duration_days'] == 2 and task['itinerary']['origin'] == '上海虹桥站'
    assert len(task['updates']) == 2
    assert not provider.requests, 'An itinerary amendment must not call GPS or route providers'
    history = agent.short_term_memory.get_conversation_history(first.conversation_id)
    assert history[-2]['content'] == '我第二天打算去无锡'


def test_llm_receives_merged_plan_and_cannot_replace_unchanged_day(chat, monkeypatch):
    # Exercise generation directly. An explicit cross-city origin opens the
    # arrival verification flow; the default questionnaire runs before either.
    monkeypatch.setenv("TRAVEL_INTAKE_AUTO", "false")
    goal = "我想去杭州玩两天"
    agent, provider = chat;calls = []
    class Generator:
        def generate_with_llm(self, message, context):
            calls.append(context)
            return '## 第1天\n' + ('不得改写的旧第一天' if len(calls)==1 else '错误的新第一天') + '\n## 第2天\n新目的地活动建议'
    agent.use_llm = True;agent.response_generator = Generator()
    first = agent.chat_enhanced('synthetic-a', goal, start_new=True)
    result = agent.chat_enhanced('synthetic-a','第二天改去苏州',first.conversation_id)
    assert len(calls) == 2
    assert '不得改写的旧第一天' in result.message and '错误的新第一天' not in result.message
    assert '第2天：苏州' in calls[-1].application_instructions
    assert goal in calls[-1].task_context['content'] and '第二天改去苏州' in calls[-1].task_context['content']
    assert not provider.requests


def test_day_navigation_and_failed_route_retry_do_not_replace_parent_itinerary(chat):
    agent, provider = chat
    first = agent.chat_enhanced('synthetic-a', GOAL, start_new=True)
    before = agent._dialogue_store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    provider.transit_unavailable = True
    failed = agent.chat_enhanced('synthetic-a', '第二天从长沙南站到橘子洲怎么走', first.conversation_id)
    assert failed.tool_result.get('request_kind') != 'itinerary' and failed.tool_result['routes'] == []
    provider.transit_unavailable = False
    retried = agent.chat_enhanced('synthetic-a', '重试路线查询', first.conversation_id)
    assert retried.tool_result.get('routes') and provider.transit()
    changed = agent.chat_enhanced('synthetic-a', '第二天改去苏州', first.conversation_id)
    task = agent._dialogue_store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    assert changed.tool_result['request_kind'] == 'itinerary'
    assert task['task_id'] == before['task_id'] and task['goal'] == GOAL
