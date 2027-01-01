"""Synthetic contract cases for the single-agent itinerary baseline."""
from agent.domain_execution import DomainValidation
from agent.travel.itinerary_plan_check import check_itinerary, plan_snapshot


def journey():
    return {'task_id': 'task-synthetic', 'task_version': 3,
            'days': [{'day': 1, 'city': '南京', 'places': [
                {'id': 'a', 'status': 'verified', 'place_index': 1,
                 'selection_status': 'user_confirmed'},
                {'id': 'b', 'status': 'verified', 'place_index': 2,
                 'selection_status': 'user_confirmed'}],
                'legs': [{'origin': 'a', 'destination': 'b', 'status': 'verified'}]},
                {'day': 2, 'city': '南京', 'places': [], 'legs': []}],
            'coverage': {'places_requested': 2, 'places_verified': 2,
                         'legs_requested': 1, 'legs_verified': 1, 'partial': False}}


def test_complete_evidence_has_inspectable_plan():
    data = journey()
    check = check_itinerary({'task_id': 'task-synthetic', 'version': 3},
                            {'duration_days': 2}, data)
    assert check.problems == ()
    plan = plan_snapshot(check, DomainValidation('complete', 'public_places', ()), data)
    assert plan['status'] == 'complete'
    assert [step['step'] for step in plan['steps']] == [
        'resolve_task', 'propose_public_stops', 'verify_places_and_legs',
        'check_constraints', 'deliver']
    assert all(step['status'] == 'complete' for step in plan['steps'])


def test_stale_version_and_fabricated_road_cannot_be_complete():
    data = journey()
    data['task_version'] = 2
    data['days'][0]['legs'][0]['destination'] = 'unknown'
    check = check_itinerary({'task_id': 'task-synthetic', 'version': 3},
                            {'duration_days': 2}, data)
    assert 'stale_task_evidence' in check.problems
    assert 'unattributed_verified_leg' in check.problems
    assert 'coverage_evidence_mismatch' in check.problems


def test_missing_day_and_skipped_middle_stop_are_rejected():
    data = journey()
    data['days'].pop()
    data['days'][0]['places'][1]['place_index'] = 3
    check = check_itinerary({'task_id': 'task-synthetic', 'version': 3},
                            {'duration_days': 2}, data)
    assert 'invalid_day_sequence' in check.problems
    assert 'nonadjacent_verified_leg' in check.problems


def test_verified_map_does_not_turn_unconfirmed_stop_into_final_delivery():
    data = journey()
    data['days'][0]['places'][0]['selection_status'] = 'assistant_proposed_candidate'
    check = check_itinerary({'task_id': 'task-synthetic', 'version': 3},
                            {'duration_days': 2}, data)
    plan = plan_snapshot(check, DomainValidation('complete', 'public_places', ()), data)
    assert plan['status'] == 'complete'  # Evidence was acquired.
    assert plan['user_confirmation'] == {'status': 'pending', 'day': 1, 'place_index': 1}
    assert plan['steps'][-1]['status'] == 'waiting_user'
