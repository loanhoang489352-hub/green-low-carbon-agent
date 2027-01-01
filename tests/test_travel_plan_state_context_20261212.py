from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from agent.routing.task_context import task_prompt_message


def test_task_prompt_carries_bounded_observation_and_waits_for_confirmation():
    task = {'user_id': 'synthetic-u', 'conversation_id': 'synthetic-c', 'task_id': 't1',
            'version': 2, 'domain': 'travel', 'status': 'active', 'goal': '去天津一日游',
            'updates': [], 'itinerary': {'duration_days': 1, 'journey': {
                'days': [{'day': 1, 'requested_places': ['第一站'], 'places': [
                    {'place_index': 1, 'selection_status': 'candidate'}]}],
                'coverage': {'partial': False, 'places_verified': 1, 'legs_verified': 0},
                'missing_fields': [], 'hotels': []}}}
    state = {'task_envelopes': {'travel': task}, 'active_domain': 'travel'}
    message = task_prompt_message(state, 'travel', user_id='synthetic-u',
                                  conversation_id='synthetic-c', max_chars=2200)
    assert len(message['content']) <= 2200
    payload = json.loads(message['content'][message['content'].index('{'):])
    assert payload['plan_state']['current_step'] == 'confirm_place'
    assert payload['plan_state']['pending_stop'] == {'day': 1, 'place_index': 1}
    assert payload['plan_state']['final_report_ready'] is False
    assert task_prompt_message(state, 'travel', user_id='other', conversation_id='synthetic-c') is None
