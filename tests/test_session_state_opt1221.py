"""Session state explicit task fields: core_intent and completed_steps."""
from types import SimpleNamespace

from memory.session_state import state_from_turn


def _dialogue(owner='u1', conversation='c1', goal='本月把电费降下来', domain='general'):
    envelope = {'user_id': owner, 'conversation_id': conversation, 'task_id': 't1',
                'domain': domain, 'version': 2, 'status': 'active', 'goal': goal}
    return {'active_domain': domain, 'task_envelopes': {domain: envelope}}


def test_owned_task_exposes_bounded_core_intent_and_completed_steps():
    response = SimpleNamespace(
        tool_result={'status': 'ok'},
        trace=[{'status': 'done'}, {'status': 'done'}, {'status': 'error'}],
    )
    projected = state_from_turn(_dialogue(goal='  本月把电费降下来   并继续  '), response, 'u1', 'c1')
    assert projected['task']['core_intent'] == '本月把电费降下来 并继续'
    assert projected['task']['completed_steps'] == 2
    assert projected['task']['domain'] == 'general'


def test_core_intent_is_truncated_to_sixty_chars():
    projected = state_from_turn(_dialogue(goal='节电' * 80), SimpleNamespace(tool_result={}), 'u1', 'c1')
    assert len(projected['task']['core_intent']) == 60


def test_unowned_task_never_projects_goal():
    response = SimpleNamespace(tool_result={}, trace=[{'status': 'done'}])
    projected = state_from_turn(_dialogue(owner='other', goal='不应泄漏'), response, 'u1', 'c1')
    assert projected['task'] == {}
    assert '不应泄漏' not in str(projected)
