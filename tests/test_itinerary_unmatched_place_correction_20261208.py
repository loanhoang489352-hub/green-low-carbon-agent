"""Correct an unmatched stop without silently deleting other daily stops."""
from agent.travel.itinerary import itinerary_turn, apply_itinerary_change


def state(*, confirmed=False):
    task = {'status': 'active', 'task_id': 'synthetic-task', 'version': 8,
            'user_id': 'synthetic-a', 'conversation_id': 'owned', 'goal': '合成城市玩两天',
            'itinerary': {'schema_version': 1, 'duration_days': 2, 'base_city': '合成城市',
                'day_stops': {}, 'day_suggestions': {}, 'evidence': {},
                'confirmed_places': {'2': {'1': {'id': 'known'}}} if confirmed else {},
                'journey': {'days': [{'day': 2, 'requested_places': ['合成公园', '未匹配旧站', '合成广场'],
                    'unresolved_places': [{'place_index': 2, 'status': 'unmatched',
                                           'candidate_alternatives': []}]}]}}}
    return {'active_domain': 'travel', 'task_envelopes': {'travel': task}}


def test_unmatched_stop_correction_preserves_other_stops_and_scope():
    current = state()
    demand = itinerary_turn(current, '第2天第2站改为：合成博物馆',
                            user_id='synthetic-a', conversation_id='owned')
    assert demand.rule == 'itinerary_unmatched_place_correction'
    assert demand.itinerary_change['stops'] == ['合成公园', '合成博物馆', '合成广场']
    updated = apply_itinerary_change(current['task_envelopes']['travel'], demand.itinerary_change)
    assert updated['itinerary']['day_stops']['2']['stops'] == ['合成公园', '合成博物馆', '合成广场']
    assert updated['itinerary']['invalidated_days'] == [2]


def test_correction_does_not_override_confirmed_or_foreign_task():
    guarded = itinerary_turn(state(confirmed=True), '第2天第2站改为：合成博物馆',
                             user_id='synthetic-a', conversation_id='owned')
    assert guarded.act == 'clarify' and not guarded.itinerary_change
    assert itinerary_turn(state(), '第2天第2站改为：合成博物馆',
                          user_id='synthetic-b', conversation_id='owned') is None


def test_placeholder_is_not_committed_as_destination():
    guarded = itinerary_turn(state(), '第2天第2站改为：请填写地点',
                             user_id='synthetic-a', conversation_id='owned')
    assert guarded.act == 'clarify' and not guarded.itinerary_change
