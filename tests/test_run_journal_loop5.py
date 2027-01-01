"""Durable run metadata and atomic task receipts on isolated real SQLite."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier, Event
import sqlite3

import pytest

from agent.routing.demand import DialogueStateStore
from agent.routing.state_version import StateConflict
from agent.run_context import RunContext, activate_run, bind_run_journal, current_run
from agent.run_journal import RunJournal, RunJournalUnavailable
from agent.trace import Trace, JobCancelled
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_itinerary_map_entry_20261029 import itinerary_chat


def test_run_steps_and_state_receipts_survive_reopening(tmp_path):
    store = DialogueStateStore(tmp_path / 'state.db')
    context = RunContext('synthetic-a', 'chat-a')
    trace = Trace()
    index = trace.start('plan', 'not persisted private label', {'secret': 'synthetic-private'})
    with activate_run(context):
        bind_run_journal(store, trace)
        state = store.load_for_update('synthetic-a', 'chat-a')
        state['goal'] = 'private goal not copied into journal'
        store.save('synthetic-a', 'chat-a', state)
        state['goal'] = 'updated private goal'
        store.save('synthetic-a', 'chat-a', state)
        trace.finish(index, {'raw_provider_payload': 'synthetic-private'})
    record = RunJournal(DialogueStateStore(store.path)).get('synthetic-a', 'chat-a', context.run_id)
    assert record['status'] == 'done'
    assert record['steps'] == [{'step_id': context.run_id + ':0', 'step_index': 0,
                                'category': 'plan', 'status': 'done', 'duration_ms': trace.steps[0]['duration_ms']}]
    assert record['state_commits'] == [{'state_revision': 1, 'guarded': 1}, {'state_revision': 2, 'guarded': 1}]
    assert 'synthetic-private' not in json.dumps(record)
    assert 'private goal' not in json.dumps(record)
    assert context.summary()['persistence'] == 'sqlite_journal'


def test_step_and_budget_projection_exclude_arbitrary_fields(tmp_path):
    journal = RunJournal(DialogueStateStore(tmp_path / 'state.db'))
    journal.start('run-a', 'synthetic-a', 'chat-a')
    journal.step('run-a', 'synthetic-a', 'chat-a', {'id': 1, 'step': 'synthetic-private',
        'status': 'unknown-private', 'duration_ms': float('nan'), 'detail': 'synthetic-private'})
    journal.finish('run-a', 'synthetic-a', 'chat-a', status='failed',
        budget={'model_calls': 1, 'api_key': 'synthetic-private', 'tool_calls': True,
                'timeout_seconds': float('inf')}, error_code='private-provider-error')
    value = journal.get('synthetic-a', 'chat-a', 'run-a')
    assert value['steps'][0]['category'] == 'other' and value['steps'][0]['status'] == 'unknown'
    assert value['steps'][0]['duration_ms'] is None
    assert value['budget'] == {'model_calls': 1, 'deadline_mode': 'cooperative'}
    assert value['error_code'] == 'ERROR'
    assert 'synthetic-private' not in json.dumps(value)


@pytest.mark.parametrize('index', [-1, 1024, True, '0'])
def test_invalid_step_indices_are_not_persisted(tmp_path, index):
    journal = RunJournal(DialogueStateStore(tmp_path / 'state.db'))
    journal.start('run-a', 'synthetic-a', 'chat-a')
    with pytest.raises(ValueError):
        journal.step('run-a', 'synthetic-a', 'chat-a', {'id': index})
    assert not journal.get('synthetic-a', 'chat-a', 'run-a')['steps']


def test_duplicate_run_and_cross_account_operations_are_rejected(tmp_path):
    journal = RunJournal(DialogueStateStore(tmp_path / 'state.db'))
    journal.start('run-a', 'synthetic-a', 'chat-a')
    with pytest.raises(StateConflict):
        journal.start('run-a', 'synthetic-b', 'chat-b')
    assert journal.get('synthetic-b', 'chat-a', 'run-a') is None
    assert journal.get('synthetic-a', 'chat-b', 'run-a') is None
    with pytest.raises(StateConflict):
        journal.step('run-a', 'synthetic-b', 'chat-a', {'id': 0})
    assert not journal.list_unfinished('synthetic-b', 'chat-a')


def test_other_epoch_is_reported_unfinished_without_automatic_replay_or_interruption(tmp_path):
    store = DialogueStateStore(tmp_path / 'state.db')
    first = RunJournal(store, owner_epoch='old-synthetic-epoch')
    first.start('run-a', 'synthetic-a', 'chat-a')
    reopened = RunJournal(DialogueStateStore(store.path), owner_epoch='new-synthetic-epoch')
    value = reopened.list_unfinished('synthetic-a', 'chat-a')
    assert len(value) == 1 and value[0]['requires_owner_verification'] is True
    assert reopened.get('synthetic-a', 'chat-a', 'run-a')['status'] == 'running'
    with pytest.raises(StateConflict):
        reopened.finish('run-a', 'synthetic-a', 'chat-a', status='done', budget={})


def test_same_db_state_and_receipt_roll_back_together_on_fault(tmp_path, monkeypatch):
    store = DialogueStateStore(tmp_path / 'state.db')
    context = RunContext('synthetic-a', 'chat-a')
    with pytest.raises(sqlite3.OperationalError):
        with activate_run(context):
            bind_run_journal(store)
            original = context.journal.record_state_commit
            def fault(*args, **kwargs):
                original(*args, **kwargs)
                raise sqlite3.OperationalError('synthetic-private')
            monkeypatch.setattr(context.journal, 'record_state_commit', fault)
            snapshot = store.load_for_update('synthetic-a', 'chat-a')
            snapshot['goal'] = 'must not be committed'
            store.save('synthetic-a', 'chat-a', snapshot)
    assert store.load('synthetic-a', 'chat-a') == {}
    value = context.journal.get('synthetic-a', 'chat-a', context.run_id)
    assert value['status'] == 'failed' and not value['state_commits']
    assert value['error_code'] == 'ERROR'


def test_terminal_run_cannot_commit_a_late_state_change(tmp_path):
    store = DialogueStateStore(tmp_path / 'state.db')
    store.save('synthetic-a', 'chat-a', {'goal': 'original'})
    context = RunContext('synthetic-a', 'chat-a')
    with pytest.raises(StateConflict):
        with activate_run(context):
            bind_run_journal(store)
            value = store.load_for_update('synthetic-a', 'chat-a')
            context.journal.finish(context.run_id, 'synthetic-a', 'chat-a', status='done', budget={})
            value['goal'] = 'late result'
            store.save('synthetic-a', 'chat-a', value)
    assert store.load('synthetic-a', 'chat-a') == {'goal': 'original'}
    assert store.load_for_update('synthetic-a', 'chat-a').revision == 1


def test_terminal_update_race_has_one_winner_and_cannot_be_overwritten(tmp_path):
    journal = RunJournal(DialogueStateStore(tmp_path / 'state.db'))
    journal.start('run-a', 'synthetic-a', 'chat-a')
    barrier = Barrier(3)
    def finish(status):
        barrier.wait(timeout=3)
        try:
            journal.finish('run-a', 'synthetic-a', 'chat-a', status=status, budget={})
            return status
        except StateConflict:
            return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(finish, ['done', 'cancelled', 'failed']))
    winners = [value for value in results if value is not None]
    assert len(winners) == 1
    assert journal.get('synthetic-a', 'chat-a', 'run-a')['status'] == winners[0]
    with pytest.raises(StateConflict):
        journal.step('run-a', 'synthetic-a', 'chat-a', {'id': 0})


def test_final_journal_failure_does_not_publish_done_and_leaves_unfinished_record(tmp_path, monkeypatch):
    store = DialogueStateStore(tmp_path / 'state.db')
    context = RunContext('synthetic-a', 'chat-a')
    with pytest.raises(RunJournalUnavailable):
        with activate_run(context):
            bind_run_journal(store)
            def fail(*args, **kwargs):
                raise RunJournalUnavailable()
            monkeypatch.setattr(context.journal, 'finish', fail)
    assert context.status == 'failed' and context.journal_incomplete
    assert current_run() is None
    assert context.journal.get('synthetic-a', 'chat-a', context.run_id)['status'] == 'running'
    assert context.journal.list_unfinished('synthetic-a', 'chat-a')[0]['requires_owner_verification']


def test_real_enhanced_travel_persists_run_and_task_commit_receipts(itinerary_chat):
    agent, _, _, _ = itinerary_chat
    result = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    metadata = result.personalization_info['run']
    record = RunJournal(agent._dialogue_store).get('synthetic-a', result.conversation_id, metadata['run_id'])
    assert metadata['persistence'] == 'sqlite_journal'
    assert record['status'] == metadata['status'] == 'waiting_user'
    assert result.personalization_info['runtime']['decision'] == 'ask_user'
    assert record['state_commits'] and all(row['guarded'] for row in record['state_commits'])
    assert any(step['category'] == 'llm' and step['status'] == 'done' for step in record['steps'])


def test_real_enhanced_cancel_has_durable_cancelled_status(itinerary_chat):
    agent, _, _, _ = itinerary_chat
    signal, captured = Event(), []
    class Generator:
        def generate_with_llm(self, *args, **kwargs):
            captured.append(current_run())
            signal.set()
            return '## 第1天\n- 地点：西湖博物馆 → 断桥'
    agent.response_generator = Generator()
    with pytest.raises(JobCancelled):
        agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True, cancel_event=signal)
    context = captured[0]
    value = RunJournal(agent._dialogue_store).get('synthetic-a', context.conversation_id, context.run_id)
    assert value['status'] == 'cancelled' and value['error_code'] == 'CANCELLED'


def test_real_conflicted_turn_is_durable_and_not_done(itinerary_chat):
    agent, _, _, _ = itinerary_chat
    captured = []
    class Generator:
        def generate_with_llm(self, *args, **kwargs):
            context = current_run()
            captured.append(context)
            store = DialogueStateStore(agent._dialogue_store.path)
            value = store.load('synthetic-a', context.conversation_id)
            value['external'] = 'newer'
            store.save('synthetic-a', context.conversation_id, value)
            return '## 第1天\n- 地点：西湖博物馆 → 断桥'
    agent.response_generator = Generator()
    with pytest.raises(StateConflict):
        agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True)
    context = captured[0]
    record = RunJournal(agent._dialogue_store).get('synthetic-a', context.conversation_id, context.run_id)
    assert record['status'] == 'conflicted' and record['error_code'] == 'STATE_CONFLICT'


def test_real_conversation_save_failure_is_partial_not_done(itinerary_chat, monkeypatch):
    agent, _, _, _ = itinerary_chat
    monkeypatch.setattr(agent, '_save_conversation', lambda *a, **kw: False)
    result = agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True)
    assert result.personalization_info['run']['status'] == 'partial'
    value = RunJournal(agent._dialogue_store).get('synthetic-a', result.conversation_id,
                                                result.personalization_info['run']['run_id'])
    assert value['status'] == 'partial'


def test_step_storage_failure_blocks_work_before_provider(itinerary_chat, monkeypatch):
    agent, provider, _, _ = itinerary_chat
    captured = []
    def fail(*args, **kwargs):
        captured.append(current_run())
        raise sqlite3.OperationalError('synthetic-private')
    monkeypatch.setattr(RunJournal, 'step', fail)
    with pytest.raises(RunJournalUnavailable) as error:
        agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True)
    assert 'synthetic-private' not in str(error.value) and not provider.requests
    context = captured[0]
    value = RunJournal(agent._dialogue_store).get('synthetic-a', context.conversation_id, context.run_id)
    assert value['status'] == 'failed' and value['error_code'] == 'RUN_JOURNAL_UNAVAILABLE'


def test_required_family_plan_save_failure_is_partial(chat, monkeypatch):
    from agent.energy import household_store
    agent, _ = chat
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'false')
    monkeypatch.setattr(household_store, 'save_plan_variant', lambda *a, **kw: False)
    result = agent.chat_enhanced('synthetic-a', '我家3人住北京，有空调和冰箱，月电费250元，不用燃气，给我家庭节能方案', start_new=True)
    assert result.personalization_info['plan_commit']['status'] == 'failed'
    assert result.personalization_info['run']['status'] == 'partial'
