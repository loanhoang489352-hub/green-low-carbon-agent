"""At-most-once real enhanced turns; synthetic providers and isolated archives."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Event
import time
from types import SimpleNamespace

import pytest

from agent.commands import (Claim, CommandConflict, CommandInputError, CommandLedger,
                            CommandUnavailable, fingerprint)
from agent.routing.demand import DialogueStateStore
from agent.run_journal import RunJournal, RunJournalUnavailable
from agent.trace import JobCancelled
from memory.short_term import ShortTermMemory
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_itinerary_map_entry_20261029 import itinerary_chat
from tests.test_structured_itinerary_loop6 import proposal, set_generator
from tests.test_complete_repair_20261031 import choices

KEY = 'a' * 32
MESSAGE = '杭州一日游'


def start(fixture, *, message=MESSAGE, key=KEY):
    agent, provider, _, _ = fixture
    calls = set_generator(agent, lambda text: proposal(names=('西湖博物馆', '断桥')))
    result = agent.chat_enhanced('synthetic-a', message, start_new=True, command_id=key)
    return agent, provider, calls, result


def counts(agent):
    with sqlite3.connect(agent._dialogue_store.path) as conn:
        return tuple(conn.execute('SELECT (SELECT count(*) FROM agent_runs),(SELECT count(*) FROM agent_commands)').fetchone())


def edit_archive(agent, cid, fn):
    with sqlite3.connect(agent.short_term_memory.db_path) as conn:
        data = json.loads(conn.execute('SELECT payload FROM conversations WHERE conversation_id=?', (cid,)).fetchone()[0])
        fn(data)
        conn.execute('UPDATE conversations SET payload=? WHERE conversation_id=?', (json.dumps(data), cid))


def test_command_reopens_replays_same_public_result_without_any_domain_mutation(itinerary_chat, monkeypatch):
    agent, provider, calls, first = start(itinerary_chat)
    before = deepcopy(agent._dialogue_store.load('synthetic-a', first.conversation_id))
    profile = agent.profile_manager.get_profile('synthetic-a', refresh=True)
    provider.requests.clear()
    agent._dialogue_store = DialogueStateStore(agent._dialogue_store.path)
    agent.short_term_memory = ShortTermMemory(agent.short_term_memory.db_path)
    monkeypatch.setattr(agent, '_manage_conversation', lambda *a, **kw: pytest.fail('replay started a conversation'))
    pieces = []
    replay = agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY, on_delta=pieces.append)
    assert len(calls) == 1 and not provider.requests
    assert replay.message == first.message and replay.tool_result == first.tool_result and replay.trace == first.trace
    assert replay.personalization_info['run'] == first.personalization_info['run']
    assert replay.personalization_info['command']['replayed'] is True
    assert first.personalization_info['command']['replayed'] is False
    assert pieces == [first.message] and counts(agent) == (1, 1)
    assert agent._dialogue_store.load('synthetic-a', first.conversation_id) == before
    assert len(agent.short_term_memory.get_conversation_history(first.conversation_id)) == 2
    assert agent.profile_manager.get_profile('synthetic-a', refresh=True) == profile
    record = CommandLedger(agent._dialogue_store).get('synthetic-a', KEY)
    assert MESSAGE not in json.dumps(record, ensure_ascii=False)
    assert 'payload' not in record and record['result_hash']


@pytest.mark.parametrize('change', [
    {'message': '苏州一日游'}, {'conversation_id': 'different-chat'}, {'start_new': False},
    {'plan_action': {'type': 'travel_place'}}, {'user_location': {'city': '北京'}}, {'user_city': '苏州'},
])
def test_reused_id_with_changed_business_input_cannot_execute(itinerary_chat, change):
    agent, provider, calls, first = start(itinerary_chat)
    provider.requests.clear()
    values = {'message': MESSAGE, 'start_new': True, 'command_id': KEY, **change}
    with pytest.raises(CommandConflict): agent.chat_enhanced('synthetic-a', **values)
    assert len(calls) == 1 and not provider.requests and counts(agent) == (1, 1)


def test_same_id_is_account_scoped_and_partial_result_can_replay(itinerary_chat):
    agent, provider, calls, first = start(itinerary_chat)
    # A required unplanned second day gives an honest partial response.
    key = 'b' * 32
    partial = agent.chat_enhanced('synthetic-b', '杭州两日游', start_new=True, command_id=key)
    again = agent.chat_enhanced('synthetic-b', '杭州两日游', start_new=True, command_id=key)
    assert partial.personalization_info['run']['status'] == again.personalization_info['run']['status'] == 'partial'
    assert again.personalization_info['command']['replayed'] is True
    other = agent.chat_enhanced('synthetic-b', MESSAGE, start_new=True, command_id=KEY)
    assert other.conversation_id != first.conversation_id and counts(agent) == (3, 3)
    assert len(calls) == 3


def test_duplicate_while_first_model_is_running_is_refused_before_second_run(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    entered, release = Event(), Event()
    calls = []
    def generate(message):
        calls.append(message); entered.set()
        assert release.wait(timeout=5)
        return proposal(names=('西湖博物馆', '断桥'))
    set_generator(agent, generate)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(agent.chat_enhanced, 'synthetic-a', MESSAGE, start_new=True, command_id=KEY)
        try:
            assert entered.wait(timeout=3)
            with pytest.raises(CommandConflict):
                agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
            assert counts(agent) == (1, 1) and len(calls) == 1
        finally: release.set()
        assert first.result(timeout=8).personalization_info['command']['status'] == 'waiting_user'


def test_independent_processes_have_one_claim_winner(tmp_path):
    path = tmp_path / 'dialogue.db'
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
    code = ("import sys,json; from agent.commands import CommandLedger,fingerprint; "
            "from agent.routing.demand import DialogueStateStore; "
            "r,won=CommandLedger(DialogueStateStore(sys.argv[1])).claim('synthetic-a','"+KEY+"',fingerprint({'message':'synthetic'})); print(json.dumps({'won':won}))")
    processes = [subprocess.Popen([sys.executable, '-c', code, str(path)], env=env, cwd=tmp_path,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    output = [p.communicate(timeout=20) for p in processes]
    assert all(p.returncode == 0 for p in processes), output
    assert sum(json.loads(stdout)['won'] for stdout, stderr in output) == 1
    with sqlite3.connect(path) as conn:
        assert conn.execute('SELECT count(*) FROM agent_commands').fetchone()[0] == 1


@pytest.mark.parametrize('bad', ['bad', '', 'A' * 32, 123, 'a' * 31])
def test_bad_ids_are_rejected_before_database_or_model(itinerary_chat, bad):
    agent, provider, _, _ = itinerary_chat
    with pytest.raises(CommandInputError):
        agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=bad)
    assert not provider.requests and not agent._dialogue_store.path.exists()


def test_cancelled_command_is_not_reexecuted_and_does_not_commit_messages(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    stop = Event()
    set_generator(agent, lambda text: stop.set() or proposal(names=('西湖博物馆', '断桥')))
    with pytest.raises(JobCancelled):
        agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY, cancel_event=stop)
    record = CommandLedger(agent._dialogue_store).get('synthetic-a', KEY)
    assert record['status'] == 'cancelled' and not provider.requests
    assert not agent.short_term_memory.get_conversation_history(record['conversation_id'])
    with pytest.raises(CommandConflict): agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)


def test_pre_cancel_does_not_poison_an_unused_command_id(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    stop = Event(); stop.set()
    with pytest.raises(JobCancelled):
        agent.chat_enhanced('synthetic-a', MESSAGE, command_id=KEY, cancel_event=stop)
    assert not agent._dialogue_store.path.exists() and not provider.requests


def test_state_conflict_marks_command_conflicted_and_never_retries(itinerary_chat):
    from agent.routing.state_version import StateConflict
    agent, provider, _, _ = itinerary_chat
    def generate(message):
        cid = agent._dialogue_store.latest_conversation_id('synthetic-a')
        other = DialogueStateStore(agent._dialogue_store.path)
        snapshot = other.load_for_update('synthetic-a', cid)
        snapshot['winner'] = True; other.save('synthetic-a', cid, snapshot)
        return proposal(names=('西湖博物馆', '断桥'))
    set_generator(agent, generate)
    with pytest.raises(StateConflict): agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
    assert CommandLedger(agent._dialogue_store).get('synthetic-a', KEY)['status'] == 'conflicted'
    before = len(provider.requests)
    with pytest.raises(CommandConflict): agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
    assert len(provider.requests) == before


@pytest.mark.parametrize('boundary', ['journal_start', 'stm_save', 'artifact_attach', 'journal_finish'])
def test_incomplete_boundaries_never_publish_command_done_or_reexecute(itinerary_chat, monkeypatch, boundary):
    agent, provider, _, _ = itinerary_chat
    set_generator(agent, lambda text: proposal(names=('西湖博物馆', '断桥')))
    if boundary == 'journal_start': monkeypatch.setattr(RunJournal, 'start', lambda *a: (_ for _ in ()).throw(RunJournalUnavailable()))
    elif boundary == 'stm_save': monkeypatch.setattr(agent, '_save_conversation', lambda *a, **kw: False)
    elif boundary == 'artifact_attach':
        original_save = agent._save_conversation
        def save_without_embedded_receipt(*args, assistant_metadata=None, **kwargs):
            metadata = dict(assistant_metadata or {})
            metadata.pop('command_result', None)  # Simulate a legacy writer during staged migration.
            return original_save(*args, assistant_metadata=metadata, **kwargs)
        monkeypatch.setattr(agent, '_save_conversation', save_without_embedded_receipt)
        monkeypatch.setattr(agent.short_term_memory, 'attach_command_result', lambda *a: False)
    else: monkeypatch.setattr(RunJournal, 'finish', lambda *a, **kw: (_ for _ in ()).throw(RunJournalUnavailable()))
    with pytest.raises((RunJournalUnavailable, CommandUnavailable)):
        agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
    record = CommandLedger(agent._dialogue_store).get('synthetic-a', KEY)
    assert record['status'] == 'failed' and record['result_hash'] is None
    before = len(provider.requests)
    with pytest.raises(CommandConflict): agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
    assert len(provider.requests) == before


def test_terminal_run_and_staged_artifact_can_repair_only_missing_receipt(itinerary_chat, monkeypatch):
    import agent.commands as commands
    agent, provider, _, _ = itinerary_chat
    calls = set_generator(agent, lambda text: proposal(names=('西湖博物馆', '断桥')))
    original = CommandLedger.complete
    monkeypatch.setattr(CommandLedger, 'complete', lambda *a: (_ for _ in ()).throw(CommandUnavailable()))
    with pytest.raises(CommandUnavailable): agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
    # Explicit old-format crash fixture: the new normal path seals both rows.
    with sqlite3.connect(agent._dialogue_store.path) as conn:
        conn.execute("UPDATE agent_commands SET status='claimed',result_hash=NULL WHERE user_id=? AND command_id=?", ('synthetic-a',KEY))
    record = CommandLedger(agent._dialogue_store).get('synthetic-a', KEY)
    assert record['status'] == 'claimed'
    assert RunJournal(agent._dialogue_store).get('synthetic-a', record['conversation_id'], record['run_id'])['status'] == 'waiting_user'
    monkeypatch.setattr(CommandLedger, 'complete', original)
    monkeypatch.setattr(commands, 'OWNER_EPOCH', 'different-synthetic-worker')
    agent.short_term_memory = ShortTermMemory(agent.short_term_memory.db_path)
    provider.requests.clear()
    replay = agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
    assert replay.personalization_info['command']['replayed'] and len(calls) == 1 and not provider.requests
    assert counts(agent) == (1, 1)
    assert CommandLedger(agent._dialogue_store).get('synthetic-a', KEY)['status'] == 'waiting_user'


@pytest.mark.parametrize('corruption', ['payload', 'hash', 'artifact_marker', 'message_marker', 'deleted', 'evicted'])
def test_missing_or_corrupt_archived_result_never_runs_again(itinerary_chat, corruption):
    agent, provider, calls, first = start(itinerary_chat)
    if corruption == 'deleted': assert agent.short_term_memory.delete_conversation(first.conversation_id)
    elif corruption == 'evicted':
        for _ in range(26):
            assert agent.short_term_memory.add_messages(first.conversation_id,
                [{'role': 'user', 'content': 'synthetic'}, {'role': 'assistant', 'content': 'synthetic'}], user_id='synthetic-a')
    else:
        def corrupt(messages):
            meta = messages[-1]['metadata']
            if corruption == 'payload': meta['command_result']['payload']['message'] = 'tampered'
            elif corruption == 'hash': meta['command_result']['payload_sha256'] = '0' * 64
            elif corruption == 'artifact_marker': meta['command_result']['run_id'] = 'other-run'
            else: meta['command_marker']['claim_token'] = 'other-claim'
        edit_archive(agent, first.conversation_id, corrupt)
    provider.requests.clear()
    if corruption == 'evicted':
        # Hot-window eviction no longer deletes the complete durable archive.
        replay = agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
        assert replay.personalization_info['command']['replayed'] is True
        assert replay.tool_result == first.tool_result and counts(agent) == (1, 1)
        assert len(agent.short_term_memory.get_conversation_history(first.conversation_id)) == 50
        assert len(agent.short_term_memory.get_archived_history(first.conversation_id, user_id='synthetic-a')) == 54
    else:
        with pytest.raises(CommandConflict): agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
    assert len(calls) == 1 and not provider.requests


def test_archived_result_is_immutable_owned_and_preserves_newer_messages(itinerary_chat):
    agent, _, _, first = start(itinerary_chat)
    record = CommandLedger(agent._dialogue_store).get('synthetic-a', KEY)
    marker = {key: record[key] for key in ('command_id', 'claim_token', 'run_id')}
    stale = ShortTermMemory(agent.short_term_memory.db_path)
    artifact = stale.read_command_result(first.conversation_id, 'synthetic-a', marker)
    assert stale.read_command_result(first.conversation_id, 'synthetic-b', marker) is None
    assert agent.short_term_memory.add_message(first.conversation_id, 'user', 'later synthetic message')
    assert stale.attach_command_result(first.conversation_id, 'synthetic-a', artifact)
    reopened = ShortTermMemory(stale.db_path).get_conversation_history(first.conversation_id)
    assert reopened[-1]['content'] == 'later synthetic message' and len(reopened) == 3
    changed = deepcopy(artifact); changed['payload']['message'] = 'modified'
    assert not stale.attach_command_result(first.conversation_id, 'synthetic-a', changed)


def test_oversized_artifact_cannot_finish_a_command(itinerary_chat, monkeypatch):
    import agent.commands as commands
    agent, _, _, _ = itinerary_chat
    set_generator(agent, lambda text: proposal(names=('西湖博物馆', '断桥')))
    monkeypatch.setattr(commands, 'MAX_RESULT_BYTES', 10)
    with pytest.raises(CommandUnavailable): agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
    assert CommandLedger(agent._dialogue_store).get('synthetic-a', KEY)['status'] == 'failed'


def test_family_replay_keeps_one_model_review_plan_profile_and_report(chat, monkeypatch, tmp_path):
    import paths, llm
    from agent.energy import household_store, weekly
    agent, _ = chat
    with sqlite3.connect(paths.HOUSEHOLDS_DB) as conn:
        conn.execute('ALTER TABLE household_plans ADD COLUMN variant_id TEXT')
        conn.execute('ALTER TABLE household_plans ADD COLUMN created_at TEXT')
    monkeypatch.setattr(paths, 'REPORTS_DIR', tmp_path / 'reports')
    monkeypatch.setattr(weekly.WeeklyEnergy, 'exclusions', lambda *a: [])
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'synthetic-model-key')
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'true')
    calls = []
    class Client:
        model = 'synthetic-review'
        def chat(self, messages, **kw):
            calls.append(messages)
            return SimpleNamespace(content=json.dumps({'explanation': '先检查冰箱温度。',
                'selected_action_ids': ['fridge_temp_setting'], 'confidence': .7}), error=None, model=self.model)
    monkeypatch.setattr(llm, 'get_llm_client', lambda *a, **kw: Client())
    message = '我家3人住北京，有空调和冰箱，月电费250元，不用燃气，给我家庭节能方案'
    first = agent.chat_enhanced('synthetic-a', message, start_new=True, command_id=KEY)
    profile = agent.profile_manager.get_profile('synthetic-a', refresh=True)
    reports = sorted(str(p) for p in (tmp_path / 'reports').rglob('*') if p.is_file())
    with sqlite3.connect(paths.HOUSEHOLDS_DB) as conn:
        before = conn.execute('SELECT plan_id,plan_json FROM household_plans ORDER BY plan_id').fetchall()
    second = agent.chat_enhanced('synthetic-a', message, start_new=True, command_id=KEY)
    assert len(calls) == 1 and second.tool_result == first.tool_result
    assert first.personalization_info['plan_commit']['status'] == 'saved'
    assert second.personalization_info['command']['replayed'] is True
    assert agent.profile_manager.get_profile('synthetic-a', refresh=True) == profile
    with sqlite3.connect(paths.HOUSEHOLDS_DB) as conn:
        assert conn.execute('SELECT plan_id,plan_json FROM household_plans ORDER BY plan_id').fetchall() == before
    assert before and sorted(str(p) for p in (tmp_path / 'reports').rglob('*') if p.is_file()) == reports
    assert len(agent.short_term_memory.get_conversation_history(first.conversation_id)) == 2


def test_same_confirm_command_replays_without_applying_button_again(choices):
    agent, first, task, action = choices
    message = '确认第1天第1站：西湖博物馆(总馆)'
    confirmed = agent.chat_enhanced('synthetic-a', message, first.conversation_id, plan_action=action, command_id=KEY)
    snapshot = deepcopy(agent._dialogue_store.load('synthetic-a', first.conversation_id))
    again = agent.chat_enhanced('synthetic-a', message, first.conversation_id, plan_action=action, command_id=KEY)
    assert again.tool_result == confirmed.tool_result
    assert again.personalization_info['command']['replayed']
    assert agent._dialogue_store.load('synthetic-a', first.conversation_id) == snapshot
    assert len(agent.short_term_memory.get_conversation_history(first.conversation_id)) == 4


def test_staged_response_metadata_is_not_fed_back_into_model_history(itinerary_chat):
    from llm.client import build_chat_prompt
    agent, _, _, first = start(itinerary_chat)
    record = CommandLedger(agent._dialogue_store).get('synthetic-a', KEY)
    prompt = build_chat_prompt('继续讨论', wiki_context={},
                              conversation_history=agent._recent_conversation_history(first.conversation_id))
    text = json.dumps(prompt, ensure_ascii=False)
    assert 'command_marker' not in text and 'command_result' not in text
    assert record['claim_token'] not in text and record['run_id'] not in text


@pytest.fixture
def transport(itinerary_chat, monkeypatch):
    import server.chat_jobs, llm.user_keys, utils.geolocate
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    agent, provider, _, _ = itinerary_chat
    set_generator(agent, lambda text: proposal(names=('西湖博物馆', '断桥')))
    jobs = server.chat_jobs.ChatJobStore(max_running=1)
    monkeypatch.setattr(server.chat_jobs, 'get_chat_job_store', lambda: jobs)
    monkeypatch.setattr(llm.user_keys, 'has_key', lambda _: True)
    geo = []
    def location(**kw):
        geo.append(len(geo))
        return SimpleNamespace(to_dict=lambda: {'city': '北京', 'source': 'profile', 'acquired_at': len(geo)})
    monkeypatch.setattr(utils.geolocate, 'best_location', location)
    output = []
    handler = SimpleNamespace(current_user={'user_id': 'synthetic-a'}, agent=agent,
        headers={}, client_address=('127.0.0.1', 1), wfile=io.BytesIO(),
        send_response=lambda *a: None, send_header=lambda *a: None, end_headers=lambda: None,
        send_json=lambda value, **kw: output.append((value, kw)))
    registry = RouterRegistry(); register_chat_routes(registry)
    yield registry, handler, output, jobs, geo, provider
    jobs.shutdown(wait=True)


@pytest.mark.parametrize('mode', ['json', 'sse', 'jobs'])
def test_transports_reuse_raw_input_fingerprint_and_return_same_completed_run(transport, mode):
    registry, handler, output, jobs, geo, provider = transport
    body = {'message': MESSAGE, 'start_new': True, 'command_id': KEY,
            'location': {'city': '杭州'}, 'command_fingerprint': 'client-cannot-control-this'}
    path = {'json': '/api/chat/enhanced', 'sse': '/api/chat/stream-trace', 'jobs': '/api/chat/jobs'}[mode]
    results = []
    for index in range(2):
        handler.wfile = io.BytesIO()
        registry.find('POST', path).handler(handler, body)
        if mode == 'json': results.append(output[-1][0])
        elif mode == 'sse':
            value = handler.wfile.getvalue().decode('utf-8')
            assert 'event: error' not in value
            results.append(json.loads(value.split('event: done\ndata: ', 1)[1].split('\n\n', 1)[0]))
        else:
            key = output[-1][0]['job_id']; deadline = time.monotonic() + 8
            while True:
                value = jobs.poll('synthetic-a', key)
                if value['status'] != 'running': break
                assert time.monotonic() < deadline
                time.sleep(.01)
            assert value['status'] == 'done', value
            results.append(value['result'])
    first, second = results
    assert first['personalization']['command']['replayed'] is False
    assert second['personalization']['command']['replayed'] is True
    assert first['conversation_id'] == second['conversation_id']
    assert first['personalization']['run']['run_id'] == second['personalization']['run']['run_id']
    assert counts(handler.agent) == (1, 1)
    assert len([p for p, q in provider.requests if p.endswith('/place/text')]) == 2
    assert len(geo) == 2, 'HTTP enrichment is outside this command gate and is not claimed once'


@pytest.mark.parametrize('path', ['/api/chat/stream', '/api/agent/react'])
def test_unsupported_entry_does_not_silently_accept_command_id(transport, path):
    from server.errors import APIError
    registry, handler, _, _, geo, _ = transport
    with pytest.raises(APIError) as error:
        registry.find('POST', path).handler(handler, {'message': MESSAGE, 'command_id': KEY})
    assert error.value.status == 400 and not geo


@pytest.mark.parametrize('error_type,code,status', [(CommandConflict, 'CONFLICT', 409),
                                                 (CommandUnavailable, 'DEPENDENCY_DOWN', 503)])
@pytest.mark.parametrize('mode', ['json', 'sse', 'jobs'])
def test_command_failures_keep_transport_error_contract(transport, monkeypatch, mode, error_type, code, status):
    from server.errors import APIError
    registry, handler, output, jobs, geo, _ = transport
    def fail(*a, **kw): raise error_type()
    monkeypatch.setattr(handler.agent, 'chat_enhanced', fail)
    body = {'message': MESSAGE, 'command_id': KEY}
    if mode == 'json':
        with pytest.raises(APIError) as error: registry.find('POST', '/api/chat/enhanced').handler(handler, body)
        assert error.value.code == code and error.value.status == status
    elif mode == 'sse':
        registry.find('POST', '/api/chat/stream-trace').handler(handler, body)
        result = handler.wfile.getvalue().decode('utf-8')
        assert 'event: done' not in result and 'event: error' in result and '"code": "'+code+'"' in result
    else:
        audits = []
        key = jobs.start('synthetic-a', fail, audit=lambda key, value: audits.append(value))
        deadline = time.monotonic() + 5
        while True:
            value = jobs.poll('synthetic-a', key)
            if value['status'] == 'failed' and audits: break
            assert time.monotonic() < deadline; time.sleep(.01)
        assert value['error']['code'] == code and audits == [status]
