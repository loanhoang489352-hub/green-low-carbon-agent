"""Synthetic, account-scoped task continuation tests. No network or real profile."""
from copy import deepcopy

import pytest

from agent.intent import IntentRecognizer
from agent.routing import DialogueStateStore, Demand, Router, advance_state
from agent.routing.dialogue_act import set_slot_filling
from agent.routing.state_machine import is_energy_confirmation
from agent.routing.task_stack import cancel_task_frame, complete_task_frame, task_stack_projection
from agent.travel.recovery import recovery_demand, remember_route_failure


ENERGY = '帮我定制家庭节能方案'
TRAVEL = '从西单到国贸怎么走'


@pytest.fixture
def turn(monkeypatch, tmp_path):
    monkeypatch.setenv('UNDERSTANDING_MODE', 'rules')
    monkeypatch.setenv('JEV_ROUTING_MODE', 'off')
    router = Router(IntentRecognizer())

    def step(state, text):
        demand = router.understand(text, state)
        updated = advance_state(state, demand, text)
        # Reopen SQLite each turn. No in-memory fallback can carry the task.
        path = tmp_path / 'dialogue.db'
        DialogueStateStore(path).save('alice', 'session', updated)
        assert not DialogueStateStore(path).load('bob', 'session')
        assert not DialogueStateStore(path).load('alice', 'other')
        return DialogueStateStore(path).load('alice', 'session'), demand

    return step


@pytest.mark.parametrize('resume', ['继续', '继续刚才的方案', '回到之前的行程', '继续低碳出行'])
def test_plain_resume_selects_top_over_pending_fifo_and_last_knowledge(turn, resume):
    state, _ = turn({}, ENERGY)
    state['expected_slot'] = 'family_size'
    state, _ = turn(state, TRAVEL)
    original = state['task_envelopes']['travel']['task_id']
    for _ in range(8):
        state, side = turn(state, '什么是碳中和')
        assert side.intent == 'knowledge_query' and state['active_domain'] == 'travel'
    state, restored = turn(state, resume)
    assert (restored.domain, restored.relation, restored.message) == ('travel', 'resume', TRAVEL)
    assert state['task_envelopes']['travel']['task_id'] == original
    assert [item['domain'] for item in state['pending_tasks']] == ['energy']
    assert task_stack_projection(state)['total_live'] == 2
    state, _ = turn(state, '取消')
    assert state['task_envelopes']['travel']['status'] == 'cancelled'
    assert state['active_domain'] == 'energy'
    assert state['expected_slot'] == 'family_size'
    state, update = turn(state, '三个人')
    assert update.act == 'update' and state['task_envelopes']['energy']['goal'] == ENERGY


@pytest.mark.parametrize('end', [complete_task_frame, cancel_task_frame])
def test_cross_domain_questionnaires_have_one_owner_and_resume_exact_slot(turn, end):
    state, _ = turn({}, ENERGY)
    state['energy_intake'] = {'queue': ['family_size', 'appliances'], 'index': 1, 'collected': {'family_size': 3}}
    set_slot_filling(state, 'energy', 'appliances', attempts=1, queue=['appliances'])
    original = deepcopy(state)
    state, _ = turn(state, TRAVEL)
    assert 'dialogue_act' not in state
    state['travel_intake'] = {'queue': ['origin'], 'collected': {}}
    set_slot_filling(state, 'travel', 'origin', queue=['origin'])
    state, side = turn(state, '我在哪')
    assert side.intent == 'location_query' and state['active_domain'] == 'travel'
    state, restored = turn(state, '继续')
    assert restored.relation == 'resume' and restored.domain == 'travel'
    assert state['dialogue_act']['slot'] == 'origin'
    state, answer = turn(state, '当前位置')
    assert answer.intent == 'travel_planning' and answer.act == 'update'
    assert state['task_envelopes']['travel']['goal'] == TRAVEL
    end(state, 'travel')
    assert state['active_domain'] == 'energy'
    assert state['task_envelopes']['energy']['status'] == 'active'
    assert state['energy_intake'] == original['energy_intake']
    assert state['dialogue_act'] == original['dialogue_act']
    assert not state.get('intake_paused') and not state.get('travel_intake')
    assert not state['pending_tasks']


def test_named_cancellation_of_paused_task_leaves_current_task_untouched(turn):
    state, _ = turn({}, ENERGY)
    state, _ = turn(state, TRAVEL)
    task = deepcopy(state['task_envelopes']['travel'])
    state, cancel = turn(state, '取消家庭节能')
    assert cancel.domain == 'energy' and cancel.act == 'cancel'
    assert state['active_domain'] == 'travel' and state['task_envelopes']['travel'] == task
    assert task_stack_projection(state)['total_live'] == 1
    assert state['task_envelopes']['energy']['status'] == 'cancelled'


def test_suspended_route_retry_requires_explicit_request_and_matching_owner(turn):
    state, _ = turn({}, TRAVEL)
    owner = {'user_id': 'alice', 'conversation_id': 'session'}
    remember_route_failure(state, TRAVEL, {'routes': []}, **owner)
    state['travel_retry']['awaiting_confirmation'] = True
    state, _ = turn(state, '我在哪')
    assert recovery_demand(state, '是', **owner) is None
    assert recovery_demand(state, '重试', user_id='bob', conversation_id='session') is None
    assert recovery_demand(state, '重试', **owner).message == TRAVEL
    state, _ = turn(state, ENERGY)
    assert recovery_demand(state, '重试', **owner) is None
    state, _ = turn(state, '取消当前任务')
    assert recovery_demand(state, '重试', **owner).message == TRAVEL


@pytest.mark.parametrize('text', ['确认此方案并生成完整报告', '确认方案并生成完整家庭节能报告', '确认该方案', '就按这个来'])
def test_draft_confirmation_keeps_original_task_and_constraints(turn, text):
    state, _ = turn({}, ENERGY)
    state['energy_plan_stage'] = 'draft'
    state, correction = turn(state, '第二条已经做了，换一条')
    assert correction.act == 'update' and correction.domain == 'energy'
    state, confirmed = turn(state, text)
    assert confirmed.domain == 'energy' and confirmed.act == 'update' and is_energy_confirmation(text)
    assert state['task_envelopes']['energy']['goal'] == ENERGY
    assert state['task_envelopes']['energy']['updates'][0] == '第二条已经做了，换一条'


@pytest.mark.parametrize('text', ['我还没有确认此方案', '如果确认此方案会如何', '你说的“确认方案”是什么？',
                                  '我不想继续节能', '先别生成完整报告', '继续', '有完整报告吗？'])
def test_replay_quote_negation_or_question_does_not_confirm(text):
    assert not is_energy_confirmation(text)


def test_route_confirm_control_is_not_an_itinerary_edit(turn):
    state, _ = turn({}, TRAVEL)
    old = deepcopy(state['task_envelopes']['travel'])
    action = Demand(domain='travel', act='update', relation='continue', intent='travel_planning',
                    message='确认按此方案出发', rule='travel_route_confirm_action',
                    itinerary_change={'op': 'confirm_route', 'mode': '地铁'})
    updated = advance_state(state, action, action.message)
    assert updated['task_envelopes']['travel'] == old


def test_same_itinerary_uses_its_own_existing_origin_only():
    from agent.travel.state import merge_request_state
    task = {'request_state': {'kind': 'itinerary', 'schema_version': 1, 'origin': '合成站', 'origin_kind': 'place',
                              'city': '南京', 'days': 2},
            'itinerary': {'duration_days': 2, 'base_city': '南京', 'origin': None}}
    merge_request_state(task, '继续', continuing=True)
    assert task['itinerary']['origin'] == '合成站' and task['itinerary']['origin_kind'] == 'place'
    merge_request_state(task, '从合成东站出发', continuing=True)
    assert task['itinerary']['origin'] == task['request_state']['origin'] == '合成东站'
