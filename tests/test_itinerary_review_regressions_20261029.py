"""Adversarial regressions from the independent itinerary implementation review.

All requests use synthetic public places and isolated stores.  The concurrency
checks exercise the complete enhanced-chat entry, including its history commit.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event
from types import SimpleNamespace

import pytest

from agent.routing.demand import Demand, advance_state
from agent.routing.task_context import bind_task_owners
from agent.travel.itinerary import itinerary_turn
from tests.test_experience_chat_entry_20261028 import chat


GOAL = '从上海虹桥站去杭州玩两天'


def base_state():
    state = advance_state({}, Demand(domain='travel', act='plan',
        intent='travel_planning', message=GOAL), GOAL)
    bind_task_owners(state, 'alice', 'session-a')
    return state


def decide(state, text):
    return itinerary_turn(state, text, user_id='alice', conversation_id='session-a')


@pytest.mark.parametrize('text', [
    '第二天去苏州吧，第一天去绍兴',
    '最后一天去苏州，第一天去绍兴',
])
def test_multiple_day_changes_are_not_all_applied_to_the_first_ordinal(text):
    state = base_state()
    before = deepcopy(state['task_envelopes'])
    demand = decide(state, text)
    # A bounded clarification is valid until multi-day transactions are supported.
    assert demand is not None and demand.act == 'clarify'
    assert not demand.itinerary_change
    assert advance_state(state, demand, text)['task_envelopes'] == before


@pytest.mark.parametrize('text', [
    '第二天取消去苏州，改去无锡',
    '取消第二天去苏州',
])
def test_cancelled_destination_is_not_reintroduced_as_an_affirmative_stop(text):
    state = base_state()
    original = decide(state, '第二天去苏州')
    state = advance_state(state, original, original.message)
    before = deepcopy(state['task_envelopes'])
    demand = decide(state, text)
    assert demand is not None
    if demand.itinerary_change:
        assert text.endswith('改去无锡')
        assert demand.itinerary_change['stops'] == ['无锡']
    else:
        assert demand.act == 'clarify'
        assert advance_state(state, demand, text)['task_envelopes'] == before


def test_day_scoped_explicit_navigation_does_not_become_a_destination_edit(chat):
    agent, provider = chat
    first = agent.chat_enhanced('synthetic-a', GOAL, start_new=True)
    text = '第二天从长沙南站到橘子洲怎么走'
    result = agent.chat_enhanced('synthetic-a', text, first.conversation_id)
    assert result.tool_result.get('request_kind') != 'itinerary'
    assert result.tool_result['origin'] == '长沙南站'
    assert result.tool_result['destination'] == '橘子洲'
    assert result.tool_result.get('routes')
    assert provider.transit(), 'Explicit navigation must reach the route provider'
    state = agent._dialogue_store.load('synthetic-a', first.conversation_id)
    assert not state['last_decision'].get('itinerary_change')
    assert '怎么走' not in str(state['task_envelopes']['travel'].get('itinerary', {}).get('day_stops', {}))


@pytest.mark.parametrize(('text', 'stops'), [
    ('第二天去苏州后返回杭州', ['苏州', '杭州']),
    ('第二天回上海虹桥站返程', ['上海虹桥站']),
])
def test_return_destination_is_kept_as_a_separate_ordered_stop(text, stops):
    demand = decide(base_state(), text)
    assert demand is not None and demand.act == 'update'
    assert demand.itinerary_change['stops'] == stops


@pytest.fixture
def direct_generation(monkeypatch):
    # The scheduling tests block inside a synthetic generator. The default
    # intake path stops earlier and is exercised separately in test_context1221.
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')


@pytest.mark.usefixtures('direct_generation')
def test_day_heading_activity_survives_when_another_day_changes(chat):
    agent, _ = chat
    calls = []

    class Generator:
        def generate_with_llm(self, message, context):
            calls.append(message)
            if len(calls) == 1:
                return '## 第1天：西湖和断桥\n\n## 第2天：灵隐寺和龙井村\n\n晚上回程。'
            return '## 第2天：苏州博物馆\n按新目的地安排活动。'

    agent.use_llm = True
    agent.response_generator = Generator()
    # Heading-only drafts have no map candidates. Intercity trips intentionally
    # show a choice card instead of displaying this unverified description.
    first = agent.chat_enhanced('synthetic-a', '我想去杭州玩两天', start_new=True)
    result = agent.chat_enhanced('synthetic-a', '第二天改去苏州', first.conversation_id)
    assert len(calls) == 2
    assert '西湖和断桥' in result.message
    assert '灵隐寺和龙井村' not in result.message
    state = agent._dialogue_store.load('synthetic-a', first.conversation_id)
    saved = state['task_envelopes']['travel']['itinerary']['day_suggestions']['1']
    assert saved['source'] == 'assistant_proposal' and '西湖和断桥' in saved['text']


@pytest.mark.parametrize('boundary', ['cancel', 'new_route'])
def test_legacy_recovery_does_not_cross_a_cancel_or_new_route_boundary(boundary):
    state = base_state()
    if boundary == 'cancel':
        controls = [('取消', 'cancel', 'cancel'), ('第二天去苏州', 'plan', 'new')]
    else:
        controls = [('从公司到公园怎么走', 'plan', 'new')]
    # Reproduce the legacy plan+continue overwrite after the boundary.
    controls.append(('第二天改去无锡', 'plan', 'continue'))
    for text, act, relation in controls:
        state = advance_state(state, Demand(domain='travel', act=act,
            intent='travel_planning', relation=relation, message=text), text)
        bind_task_owners(state, 'alice', 'session-a')
    demand = decide(state, '第二天改去南京')
    assert demand is None or not demand.itinerary_change
    assert state['task_envelopes']['travel']['goal'] != GOAL


def test_legacy_recovery_keeps_unmodified_assistant_day_suggestions():
    state = base_state()
    state['recent'].append({'role': 'assistant', 'content':
        '## 第1天：西湖和断桥\n步行游览邻近地点。\n## 第2天：灵隐寺\n旧第二天建议。'})
    # The old release overwrote the envelope, so only scoped recent messages
    # still contain the original proposal.  Recovery must retain its provenance.
    old_text = '第二天打算去苏州'
    task = state['task_envelopes']['travel']
    task.update(goal=old_text, updates=[])
    for key in ('itinerary', 'task_kind', 'request_state'):
        task.pop(key, None)
    state['recent'].append({'role': 'user', 'content': old_text})
    state['last_requests']['travel'] = old_text
    state['last_decision'] = {'domain': 'travel', 'relation': 'continue'}
    demand = decide(state, '第二天改去无锡')
    assert demand is not None and demand.itinerary_change.get('restored_goal') == GOAL
    task = advance_state(state, demand, demand.message)['task_envelopes']['travel']
    proposal = task['itinerary']['day_suggestions'].get('1')
    assert proposal is not None and proposal['source'] == 'assistant_proposal'
    assert '西湖和断桥' in proposal['text'] and '步行游览邻近地点' in proposal['text']
    assert '2' not in task['itinerary']['day_suggestions']


@pytest.mark.parametrize(('next_text', 'outcome'), [
    ('第一天改去绍兴', 'edit'),
    ('取消', 'cancel'),
    ('从北京西站去苏州玩三天', 'new_trip'),
])
@pytest.mark.usefixtures('direct_generation')
def test_same_account_turns_serialize_before_reading_and_committing_history(chat, next_text, outcome):
    agent, _ = chat
    first = agent.chat_enhanced('synthetic-a', GOAL, start_new=True)
    initial = agent._dialogue_store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    entered, release, second_attempted, second_finished = Event(), Event(), Event(), Event()
    old_text = '第二天改去苏州'

    class Generator:
        def generate_with_llm(self, message, context):
            if message == old_text:
                entered.set()
                assert release.wait(10), 'Test must release the blocked first model call'
            return '## 第1天\n合成首日建议\n## 第2天\n合成次日建议'

    def second_request():
        second_attempted.set()
        try:
            return agent.chat_enhanced('synthetic-a', next_text, first.conversation_id)
        finally:
            second_finished.set()

    agent.use_llm = True
    agent.response_generator = Generator()
    with ThreadPoolExecutor(max_workers=2) as pool:
        old = pool.submit(agent.chat_enhanced, 'synthetic-a', old_text, first.conversation_id)
        try:
            assert entered.wait(5), 'First call did not reach its controlled generation point'
            newer = pool.submit(second_request)
            assert second_attempted.wait(5)
            completed_while_first_blocked = second_finished.wait(0.3)
        finally:
            release.set()
        old.result(timeout=10)
        newer.result(timeout=10)
    assert not completed_while_first_blocked, 'A later same-account turn completed before the first committed'
    state = agent._dialogue_store.load('synthetic-a', first.conversation_id)
    task = state['task_envelopes']['travel']
    assert task['version'] >= initial['version'] + 2
    if outcome == 'edit':
        assert task['task_id'] == initial['task_id']
        assert task['itinerary']['day_stops']['1']['stops'] == ['绍兴']
        assert task['itinerary']['day_stops']['2']['stops'] == ['苏州']
    elif outcome == 'cancel':
        assert task['status'] == 'cancelled' and not state['active_domain']
    else:
        assert task['task_id'] != initial['task_id'] and task['goal'] == next_text
        assert task['itinerary']['duration_days'] == 3
        assert not task['itinerary']['day_stops']
    history = agent.short_term_memory.get_conversation_history(first.conversation_id)
    assert [item['content'] for item in history[-4:] if item['role'] == 'user'] == [old_text, next_text]


@pytest.mark.usefixtures('direct_generation')
def test_another_account_can_finish_while_first_account_model_is_waiting(chat):
    agent, _ = chat
    first = agent.chat_enhanced('synthetic-a', GOAL, start_new=True)
    entered, release = Event(), Event()

    class Generator:
        def generate_with_llm(self, message, context):
            if context.user_id == 'synthetic-a':
                entered.set()
                assert release.wait(10)
            return '## 第1天\n合成首日建议\n## 第2天\n合成次日建议'

    agent.use_llm = True
    agent.response_generator = Generator()
    with ThreadPoolExecutor(max_workers=2) as pool:
        old = pool.submit(agent.chat_enhanced, 'synthetic-a', '第二天改去苏州', first.conversation_id)
        try:
            assert entered.wait(5)
            other = pool.submit(agent.chat_enhanced, 'synthetic-b', GOAL, start_new=True)
            result = other.result(timeout=5)
            assert result.conversation_id != first.conversation_id
        finally:
            release.set()
        old.result(timeout=10)


@pytest.mark.parametrize('failure', [ValueError, 'cancel'])
def test_turn_lock_releases_after_regular_exception_and_cancellation(tmp_path, failure):
    from agent.routing.turn_lock import serialized_user_turn
    from agent.trace import JobCancelled

    entered, release, waiter_attempted = Event(), Event(), Event()
    exception = JobCancelled if failure == 'cancel' else failure
    agent = SimpleNamespace(_dialogue_store=SimpleNamespace(path=tmp_path / 'state.db'))

    @serialized_user_turn
    def guarded_turn(current_agent, user_id, fail=False):
        if fail:
            entered.set()
            assert release.wait(10)
            raise exception('synthetic request failure')
        return 'next request completed'

    def waiter():
        waiter_attempted.set()
        return guarded_turn(agent, 'synthetic-a')

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(guarded_turn, agent, 'synthetic-a', True)
        try:
            assert entered.wait(5)
            second = pool.submit(waiter)
            assert waiter_attempted.wait(5)
        finally:
            release.set()
        with pytest.raises(exception):
            first.result(timeout=5)
        assert second.result(timeout=5) == 'next request completed'


@pytest.mark.parametrize('argument_style', ['keyword', 'positional'])
@pytest.mark.usefixtures('direct_generation')
def test_cancelled_waiter_exits_without_waiting_for_the_first_turn(chat, argument_style):
    from agent.trace import JobCancelled, Trace

    agent, _ = chat
    first = agent.chat_enhanced('synthetic-a', GOAL, start_new=True)
    entered, release, cancelled_waiter_finished = Event(), Event(), Event()
    cancelled = Event()
    waiter_trace = Trace()
    old_text = '第二天改去苏州'

    class Generator:
        def generate_with_llm(self, message, context):
            if message == old_text:
                entered.set()
                assert release.wait(10)
            return '## 第1天\n合成首日建议\n## 第2天\n合成次日建议'

    def cancelled_request():
        try:
            if argument_style == 'positional':
                return agent.chat_enhanced('synthetic-a', '第一天改去绍兴', first.conversation_id,
                    waiter_trace, None, None, False, None, cancelled)
            return agent.chat_enhanced('synthetic-a', '第一天改去绍兴', first.conversation_id,
                trace=waiter_trace, cancel_event=cancelled)
        finally:
            cancelled_waiter_finished.set()

    agent.use_llm = True
    agent.response_generator = Generator()
    with ThreadPoolExecutor(max_workers=2) as pool:
        old = pool.submit(agent.chat_enhanced, 'synthetic-a', old_text, first.conversation_id)
        try:
            assert entered.wait(5)
            cancelled.set()
            waiting = pool.submit(cancelled_request)
            finished_before_first_release = cancelled_waiter_finished.wait(1)
        finally:
            release.set()
        old.result(timeout=10)
        with pytest.raises(JobCancelled):
            waiting.result(timeout=5)
    assert finished_before_first_release, 'Cancelled waiter remained blocked behind model generation'
    assert not waiter_trace.steps, 'Cancellation while queued must precede history reads or state updates'
    task = agent._dialogue_store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    assert '1' not in task['itinerary']['day_stops']
    history = agent.short_term_memory.get_conversation_history(first.conversation_id)
    assert all(item['content'] != '第一天改去绍兴' for item in history)


@pytest.mark.usefixtures('direct_generation')
def test_new_session_after_waiting_does_not_inherit_the_old_itinerary(chat):
    agent, _ = chat
    first = agent.chat_enhanced('synthetic-a', GOAL, start_new=True)
    entered, release, new_attempted = Event(), Event(), Event()
    old_text = '第二天改去苏州'
    new_goal = '从北京西站去南京玩三天'

    class Generator:
        def generate_with_llm(self, message, context):
            if message == old_text:
                entered.set()
                assert release.wait(10)
            return '## 第1天\n合成首日建议\n## 第2天\n合成次日建议'

    def new_session():
        new_attempted.set()
        return agent.chat_enhanced('synthetic-a', new_goal, start_new=True)

    agent.use_llm = True
    agent.response_generator = Generator()
    with ThreadPoolExecutor(max_workers=2) as pool:
        old = pool.submit(agent.chat_enhanced, 'synthetic-a', old_text, first.conversation_id)
        try:
            assert entered.wait(5)
            fresh = pool.submit(new_session)
            assert new_attempted.wait(5)
        finally:
            release.set()
        old.result(timeout=10)
        result = fresh.result(timeout=10)
    assert result.conversation_id != first.conversation_id
    old_task = agent._dialogue_store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    new_task = agent._dialogue_store.load('synthetic-a', result.conversation_id)['task_envelopes']['travel']
    assert old_task['itinerary']['day_stops']['2']['stops'] == ['苏州']
    assert new_task['task_id'] != old_task['task_id'] and new_task['goal'] == new_goal
    assert new_task['itinerary']['origin'] == '北京西站'
    assert new_task['itinerary']['base_city'] == '南京'
    assert new_task['itinerary']['duration_days'] == 3 and not new_task['updates']
    assert not new_task['itinerary']['patches'] and not new_task['itinerary']['day_stops']
