"""Invariants across the task writer, travel projection and optimistic state store."""
import time

import pytest
from agent.routing import Demand, advance_state, DialogueStateStore
from agent.routing.state_version import StateConflict
from agent.routing.task_context import TaskScopeError
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_travel_continuity_20270101 import pending


def fixture():
    names = ['合成公园', '合成博物馆', '合成广场']
    places = [dict(place_index=i, id=f'p{i}', name=name, city='西安', status='verified',
                   selection_status='user_confirmed', provenance='user_confirmation')
              for i, name in enumerate(names[:2], 1)]
    day = dict(day=1, city='西安', observed_at=time.time(), requested_places=names, places=places, unresolved_places=[
        dict(name=names[2], place_index=3, status='unmatched', candidate_alternatives=[])])
    journey = dict(days=[day], choice_stage='stop', task_id='trip', task_version=4,
                   coverage={'places_verified': 2, 'partial': True})
    itinerary = dict(base_city='西安', duration_days=1, day_stops={}, journey=journey,
                     confirmed_places={'1': {str(p['place_index']): p for p in places}})
    task = dict(domain='travel', status='active', goal='西安一日游', user_id='u', conversation_id='c',
                version=4, task_id='trip', itinerary=itinerary)
    return dict(active_domain='travel', task_envelopes={'travel': task})


def test_only_a_verifiable_choice_has_a_confirmation_action():
    from agent.travel.operation import stop_operation
    j = fixture()['task_envelopes']['travel']['itinerary']['journey']
    assert stop_operation(j)['action'] == 'verify_stop'
    assert stop_operation(j)['confirmed_names'] == ['合成公园', '合成博物馆']
    options = j['days'][0]['unresolved_places'][0]['candidate_alternatives']
    options.append({'name': '未核验', 'status': 'unmatched'})
    assert stop_operation(j)['candidate_count'] == 0
    options.append(dict(id='p3', name='合成广场', status='verified', lng=0, lat=0,
                        city='西安', adcode='610113', coordinate_system='gcj02'))
    assert stop_operation(j)['action'] == 'confirm_stop'
    j['days'][0]['observed_at'] -= 1801
    assert stop_operation(j)['action'] == 'verify_stop'


def test_resume_rebinds_only_matching_evidence_without_extending_its_lifetime():
    for version in (4, 2):
        s = fixture()
        task = s['task_envelopes']['travel']
        task['status'] = 'paused'
        day = task['itinerary']['journey']['days'][0]
        task['itinerary']['journey']['task_version'] = version
        resumed = advance_state(s, Demand(domain='travel', act='plan', relation='resume',
                                          intent='travel_planning'), '继续行程')
        t = resumed['task_envelopes']['travel']
        assert t['version'] == 5
        assert t['itinerary']['journey']['task_version'] == (5 if version == 4 else 2)
        assert t['itinerary']['journey']['days'][0] == day


def test_only_validated_single_edit_can_use_quoted_place_name():
    patch = dict(op='replace_pending_stop', day_index=1, place_index=3, name='大唐不夜城',
                 base_task_id='trip', base_version=4, user_id='u', conversation_id='c')
    demand = Demand(domain='travel', act='update', relation='continue', intent='travel_planning',
                    rule='itinerary_pending_replacement', itinerary_change=patch)
    state = advance_state(fixture(), demand, '现在把第1天第3站改为“大唐不夜城”')
    assert state['task_envelopes']['travel']['version'] == 5
    ignored = advance_state(fixture(), demand, '如果把第1天第3站改为“大唐不夜城”')
    assert ignored['task_envelopes']['travel']['version'] == 4


def test_late_writes_and_cross_account_replay_do_not_change_the_winner(tmp_path):
    db = DialogueStateStore(tmp_path/'state.db')
    db.save('u', 'c', fixture())
    stale = db.load_for_update('u', 'c')
    paused = advance_state(db.load_for_update('u','c'), Demand(
        domain='general', act='clarify', intent='feedback', relation='interrupt',
        rule='itinerary_feedback_pause'), '暂停行程，先反馈')
    db.save('u', 'c', paused)
    with pytest.raises(StateConflict):
        db.save('u', 'c', stale)
    with pytest.raises(TaskScopeError):
        db.save('other', 'c', paused)
    assert db.load('other', 'c') == {}
    assert db.load('u','c')['task_envelopes']['travel']['status'] == 'paused'
    other = Demand(domain='energy', act='plan', relation='switch', intent='energy_planning', message='家庭节能')
    switched = advance_state(paused, other, other.message)
    assert switched['active_domain'] == 'energy'
    assert switched['task_envelopes']['travel'] == paused['task_envelopes']['travel']


def test_chat_roundtrip_preserves_two_stops_and_waits_for_verification(chat, pending):
    agent, _ = chat
    original, map_calls = pending
    uid, cid = 'synthetic-a', 'trip'
    agent.conversation_store.get_or_create(uid, cid)
    store = agent._dialogue_store
    store.save(uid, cid, original)
    edited = agent.chat_enhanced(uid, '现在把第1天第3站改为“大唐不夜城”', cid)
    assert edited.tool_result['report_allowed'] is False
    assert edited.personalization_info['domain_execution']['observations'][-1]['next']['action'] == 'verify_stop'
    assert map_calls == ['大唐不夜城']
    before = store.load(uid, cid)['task_envelopes']['travel']
    agent.chat_enhanced(uid, '记录这个问题，无法正确组装上下文。', cid)
    paused = store.load(uid, cid)['task_envelopes']['travel']
    assert paused['status'] == 'paused' and paused['version'] == before['version']
    assert paused['itinerary'] == before['itinerary']
    answer = agent.chat_enhanced(uid, '继续行程', cid)
    after = store.load(uid, cid)['task_envelopes']['travel']
    assert after['task_id'] == before['task_id']
    assert after['itinerary']['journey']['days'] == before['itinerary']['journey']['days']
    assert '大唐不夜城' in answer.message
    assert map_calls == ['大唐不夜城']
    assert store.load('synthetic-b', cid) == {}
