"""History must survive hot-window eviction, cold reads and failed/concurrent writes.

Synthetic SQLite only. Prompt tests verify supplied context, not real model accuracy.
"""
import json
import sqlite3
import threading
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from memory.short_term import ShortTermMemory


@pytest.fixture
def memory(tmp_path):
    return ShortTermMemory(str(tmp_path / 'synthetic-history.db'))


def pair(turn, first=None):
    return [{'role': 'user', 'content': first if first is not None else f'合成记录{turn:04}',
             'metadata': {'synthetic_turn': turn}},
            {'role': 'assistant', 'content': f'合成回答{turn:04}'}]


def append_turns(memory, count, cid='owned', owner='synthetic-a', first=None):
    for turn in range(1, count + 1):
        assert memory.add_messages(cid, pair(turn, first if turn == 1 else None), user_id=owner)


def disk(memory, cid='owned'):
    with sqlite3.connect(memory.db_path) as conn:
        row = conn.execute('SELECT payload FROM conversations WHERE conversation_id=?', (cid,)).fetchone()
        meta = conn.execute('SELECT * FROM conversation_meta WHERE conversation_id=?', (cid,)).fetchone()
    return (json.loads(row[0]) if row else None), meta


def shared_history(memory, cid='owned'):
    from agent.core import GreenAgent
    agent = GreenAgent.__new__(GreenAgent)
    agent.short_term_memory = memory
    return agent._recent_conversation_history(cid)


def test_first_turn_survives_one_hundred_turn_archive_and_cold_read(memory):
    append_turns(memory, 100, first='第一轮原文\nEnglish 🟢 不要骑车，预算限制50元。')
    archived, meta = disk(memory)
    assert len(archived) == 200 and archived[0]['content'].startswith('第一轮原文')
    fresh = ShortTermMemory(str(memory.db_path))
    assert fresh.get_archived_history('owned', user_id='synthetic-a') == archived
    assert len(fresh.get_conversation_history('owned')) == 50
    assert meta[2] == 200


def test_first_turn_constraint_reaches_shared_prompt_after_one_hundred_turns(memory):
    first = '我不要骑车，步行预算限制为10分钟。'
    append_turns(memory, 100, first=first)
    prepared = shared_history(ShortTermMemory(str(memory.db_path)))
    assert first in json.dumps(prepared, ensure_ascii=False)
    from agent.context_compactor import history_metrics
    assert history_metrics(prepared)['estimated_history_tokens'] <= 1600
    assert prepared[-2]['content'] == '合成记录0100'
    assert prepared[-1]['content'] == '合成回答0100'


@pytest.mark.parametrize('messages', [1, 2, 49, 50, 51, 52, 200, 2000])
def test_archive_length_and_hot_window_boundaries(memory, messages):
    values = [{'role': 'user' if i % 2 == 0 else 'assistant', 'content': f'条目{i}\n🟢',
               'timestamp': '2026-11-07T00:00:00', 'metadata': {}} for i in range(messages)]
    assert memory.add_messages('owned', values, user_id='synthetic-a')
    assert disk(memory)[0] == values
    assert memory.get_conversation_history('owned') == values[-50:]
    assert len(memory.working_memory['owned']) <= 10
    fresh = ShortTermMemory(str(memory.db_path))
    assert fresh.get_conversation_history('owned') == values[-50:]
    assert fresh.get_archived_history('owned', user_id='synthetic-a') == values


def test_incremental_one_thousand_rounds_preserve_every_success(memory):
    append_turns(memory, 1000)
    archive = memory.get_archived_history('owned', user_id='synthetic-a')
    assert len(archive) == 2000
    assert [m['metadata']['synthetic_turn'] for m in archive if m['role'] == 'user'] == list(range(1, 1001))
    assert len(memory._cache['owned']) == 50


def test_read_pagination_and_copy_do_not_change_archive_or_meta(memory):
    append_turns(memory, 30)
    before = disk(memory)
    page = memory.get_archived_history('owned', user_id='synthetic-a', offset=4, limit=7)
    assert page == before[0][4:11]
    page[0]['content'] = 'changed'
    assert memory.get_archived_history('owned', user_id='synthetic-a', offset=1000, limit=7) == []
    assert memory.get_archived_history('owned', user_id='synthetic-a', limit=0) == []
    assert disk(memory) == before


@pytest.mark.parametrize('options', [{'offset': -1}, {'offset': True}, {'offset': 1.5},
                                    {'offset': '1'}, {'limit': -1}, {'limit': True}, {'limit': '2'}])
def test_invalid_pagination_is_rejected(memory, options):
    append_turns(memory, 1)
    with pytest.raises(ValueError):
        memory.get_archived_history('owned', user_id='synthetic-a', **options)


@pytest.mark.parametrize('cid,owner', [('owned', 'synthetic-b'), ('absent', 'synthetic-a')])
def test_foreign_and_missing_are_indistinguishable(memory, cid, owner):
    append_turns(memory, 30)
    with pytest.raises(LookupError, match='Conversation history unavailable'):
        memory.get_archived_history(cid, user_id=owner)


@pytest.mark.parametrize('owner', [None, '', 7, True])
def test_archive_requires_explicit_valid_owner(memory, owner):
    with pytest.raises(ValueError):
        memory.get_archived_history('owned', user_id=owner)


def test_stale_instance_appends_to_current_archive_and_count(memory):
    append_turns(memory, 30)
    stale = ShortTermMemory(str(memory.db_path))
    assert memory.add_messages('owned', pair(31), user_id='synthetic-a')
    assert stale.add_messages('owned', pair(32), user_id='synthetic-a')
    archived, meta = disk(memory)
    assert len(archived) == 64 and meta[2] == 64
    assert archived[-4:] == memory.get_archived_history('owned', user_id='synthetic-a')[-4:]
    assert [m['content'] for m in archived[-4:]] == ['合成记录0031', '合成回答0031', '合成记录0032', '合成回答0032']


def test_two_instances_concurrent_appends_keep_every_committed_message(memory):
    append_turns(memory, 1)
    barrier = threading.Barrier(2)
    def worker(prefix):
        value = ShortTermMemory(str(memory.db_path))
        barrier.wait(timeout=10)
        for i in range(20):
            assert value.add_messages('owned', [{'role': 'user', 'content': f'{prefix}-{i}'}], user_id='synthetic-a')
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(worker, ['one', 'two']))
    archived, meta = disk(memory)
    assert len(archived) == meta[2] == 42
    assert {m['content'] for m in archived[2:]} == {f'{p}-{i}' for p in ['one', 'two'] for i in range(20)}


def test_binding_and_legacy_persist_helpers_never_truncate_archive(memory):
    append_turns(memory, 40)
    before = disk(memory)[0]
    assert memory.set_conversation_user('owned', 'synthetic-a')
    memory._persist_messages('owned')
    memory._persist_meta('owned')
    assert disk(memory)[0] == before
    assert memory.get_conversation_preview('owned') == '合成记录0001'


def test_stale_owner_cannot_append_rebind_or_read(memory):
    append_turns(memory, 30)
    stale = ShortTermMemory(str(memory.db_path))
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute("UPDATE conversation_meta SET user_id='synthetic-b' WHERE conversation_id='owned'")
    before = disk(memory)
    assert not stale.add_messages('owned', pair(31), user_id='synthetic-a')
    assert not stale.set_conversation_user('owned', 'synthetic-a')
    with pytest.raises(LookupError):
        stale.get_archived_history('owned', user_id='synthetic-a')
    assert disk(memory) == before


@pytest.mark.parametrize('payload', ['broken', '{}', '[7]', 'null'])
def test_corrupt_payload_refuses_read_and_append_without_overwrite(memory, payload):
    append_turns(memory, 1)
    cached, metadata = deepcopy(memory._cache), deepcopy(memory.metadata)
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute('UPDATE conversations SET payload=? WHERE conversation_id=?', (payload, 'owned'))
    with pytest.raises(RuntimeError, match='Conversation archive unavailable'):
        memory.get_archived_history('owned', user_id='synthetic-a')
    assert not memory.add_messages('owned', pair(2), user_id='synthetic-a')
    with sqlite3.connect(memory.db_path) as conn:
        assert conn.execute('SELECT payload FROM conversations').fetchone()[0] == payload
    assert memory._cache == cached and memory.metadata == metadata


def test_write_failure_rolls_back_payload_meta_and_cache(memory):
    append_turns(memory, 30)
    before = disk(memory), deepcopy(memory._cache), deepcopy(memory.metadata)
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute("CREATE TRIGGER fail_meta BEFORE INSERT ON conversation_meta BEGIN SELECT RAISE(ABORT,'synthetic-write-failure'); END")
    assert not memory.add_messages('owned', pair(31), user_id='synthetic-a')
    assert (disk(memory), memory._cache, memory.metadata) == before


@pytest.mark.parametrize('item', [7, {}, {'role': 'user', 'content': 3},
                                 {'role': 'user', 'content': 'x', 'metadata': {'not_json': {1, 2}}}])
def test_invalid_or_unserializable_append_is_atomic(memory, item):
    append_turns(memory, 1)
    before = disk(memory), deepcopy(memory._cache), deepcopy(memory.metadata)
    assert not memory.add_messages('owned', [item], user_id='synthetic-a')
    assert (disk(memory), memory._cache, memory.metadata) == before


def test_archive_capacity_rejects_next_turn_instead_of_evicting_old_text(memory, monkeypatch):
    append_turns(memory, 2)
    before = disk(memory), deepcopy(memory._cache), deepcopy(memory.metadata)
    monkeypatch.setattr(ShortTermMemory, 'MAX_ARCHIVE_BYTES', len(json.dumps(before[0][0], ensure_ascii=False).encode('utf-8')))
    assert not memory.add_messages('owned', pair(3), user_id='synthetic-a')
    assert (disk(memory), memory._cache, memory.metadata) == before


def test_empty_append_does_not_create_or_refresh_conversation(memory):
    assert memory.add_messages('absent', [], user_id='synthetic-a')
    assert disk(memory, 'absent') == (None, None)
    append_turns(memory, 1)
    before = disk(memory)
    assert memory.add_messages('owned', [], user_id='synthetic-a')
    assert disk(memory) == before


def test_legacy_count_gap_is_preserved_without_inventing_missing_messages(memory):
    append_turns(memory, 25)
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute('UPDATE conversation_meta SET message_count=200 WHERE conversation_id=?', ('owned',))
    fresh = ShortTermMemory(str(memory.db_path))
    assert fresh.add_messages('owned', pair(101), user_id='synthetic-a')
    archived, meta = disk(memory)
    assert len(archived) == 52 and meta[2] == 202


def test_delete_and_ttl_clear_full_archive_and_stale_append_does_not_resurrect(memory):
    append_turns(memory, 30)
    stale = ShortTermMemory(str(memory.db_path))
    assert memory.delete_conversation('owned')
    assert disk(memory) == (None, None)
    assert stale.add_messages('owned', pair(31), user_id='synthetic-a')
    assert len(disk(memory)[0]) == 2
    old = (datetime.now() - timedelta(days=181)).isoformat()
    stale.metadata['owned']['last_activity'] = old
    with sqlite3.connect(stale.db_path) as conn:
        conn.execute('UPDATE conversation_meta SET last_activity=? WHERE conversation_id=?', (old, 'owned'))
    assert stale.cleanup_expired() == 1
    assert disk(memory) == (None, None)


def test_new_conversation_does_not_inherit_old_task_or_constraints(memory):
    append_turns(memory, 30, first='不要骑车，预算限制50元。')
    append_turns(memory, 1, cid='new', first='新的家庭问题')
    assert '骑车' not in json.dumps(shared_history(memory, 'new'), ensure_ascii=False)


def test_public_readonly_display_restores_all_text_and_still_sanitizes_metadata(memory, monkeypatch):
    from server import conversation_archive
    append_turns(memory, 100)
    monkeypatch.setattr(conversation_archive, 'archive_path', lambda: memory.db_path)
    before = disk(memory)
    history = conversation_archive.read_history('synthetic-a', 'owned')
    assert len(history) == 200 and history[0]['content'] == '合成记录0001'
    assert history[0]['metadata'] == {}
    assert disk(memory) == before


def test_archive_read_failure_is_not_hidden_as_empty_context(memory, monkeypatch):
    append_turns(memory, 30)
    def unavailable(*args, **kwargs):
        raise RuntimeError('Conversation archive unavailable')
    monkeypatch.setattr(memory, 'get_archived_history', unavailable)
    with pytest.raises(RuntimeError, match='Conversation archive unavailable'):
        shared_history(memory)


def test_independent_process_restores_hundred_round_archive_without_models(memory):
    append_turns(memory, 100)
    code = '''
# HISTORY_SYNTHETIC_COLD_READ
import sys, json, importlib.abc
class Deny(importlib.abc.MetaPathFinder):
    def find_spec(self, name, *args):
        if name.split('.')[0] in ('llm', 'rag', 'chromadb', 'sentence_transformers') or name == 'agent.core':
            raise AssertionError('Model/application imports forbidden')
sys.meta_path.insert(0, Deny())
def audit(event, args):
    if event in ('socket.connect', 'subprocess.Popen'):
        raise AssertionError('No external work in cold history read')
sys.addaudithook(audit)
from memory.short_term import ShortTermMemory
memory=ShortTermMemory(sys.argv[1])
history=memory.get_archived_history('owned',user_id='synthetic-a')
print(json.dumps({'count':len(history),'first':history[0]['content'],'cache':len(memory.get_conversation_history('owned'))}))
'''
    source = os.environ.get('HISTORY_TEST_SRC', str(Path(__file__).resolve().parents[1] / 'src'))
    env = dict(os.environ, PYTHONPATH=source)
    result = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(memory.db_path)],
                            env=env, capture_output=True, text=True, encoding='utf-8', timeout=20, check=True)
    assert json.loads(result.stdout.strip().splitlines()[-1]) == {'count': 200, 'first': '合成记录0001', 'cache': 50}


def test_archived_command_result_attaches_after_hot_eviction_without_truncation(memory):
    marker = {'command_id': 'synthetic-command', 'claim_token': 'synthetic-claim', 'run_id': 'synthetic-run'}
    assert memory.add_messages('owned', [
        {'role': 'user', 'content': '最早请求'},
        {'role': 'assistant', 'content': '最早答复', 'metadata': {'command_marker': marker}}], user_id='synthetic-a')
    append_turns(memory, 30)
    value = {**marker, 'payload': {'conversation_id': 'owned', 'message': '最早答复'}}
    assert memory.attach_command_result('owned', 'synthetic-a', value)
    assert memory.attach_command_result('owned', 'synthetic-a', value)
    assert memory.read_command_result('owned', 'synthetic-a', marker) == value
    archived, meta = disk(memory)
    assert len(archived) == meta[2] == 62 and archived[1]['metadata']['command_result'] == value
    assert len(memory._cache['owned']) == 50
    changed = {**marker, 'payload': {'conversation_id': 'owned', 'message': '最早答复', 'different': True}}
    assert not memory.attach_command_result('owned', 'synthetic-a', changed)
    assert disk(memory)[0] == archived


def test_archived_command_result_overflow_preserves_saved_messages(memory, monkeypatch):
    marker = {'command_id': 'synthetic-command', 'claim_token': 'synthetic-claim', 'run_id': 'synthetic-run'}
    assert memory.add_messages('owned', [{'role': 'assistant', 'content': '答复',
        'metadata': {'command_marker': marker}}], user_id='synthetic-a')
    before = disk(memory), deepcopy(memory._cache), deepcopy(memory.metadata)
    size = len(json.dumps(before[0][0], ensure_ascii=False).encode('utf-8'))
    monkeypatch.setattr(ShortTermMemory, 'MAX_ARCHIVE_BYTES', size)
    value = {**marker, 'payload': {'conversation_id': 'owned', 'message': '答复', 'extra': 'x' * 100}}
    assert not memory.attach_command_result('owned', 'synthetic-a', value)
    assert (disk(memory), memory._cache, memory.metadata) == before


def test_archive_capacity_exact_boundary_and_attachment_overflow(memory, monkeypatch):
    append_turns(memory, 1)
    before = disk(memory)
    encoded = len(json.dumps(before[0], ensure_ascii=False).encode('utf-8'))
    monkeypatch.setattr(ShortTermMemory, 'MAX_ARCHIVE_BYTES', encoded)
    assert memory.get_archived_history('owned', user_id='synthetic-a') == before[0]
    assert memory.set_conversation_user('owned', 'synthetic-a')
    monkeypatch.setattr(ShortTermMemory, 'MAX_ARCHIVE_BYTES', encoded - 1)
    with pytest.raises(RuntimeError):
        memory.get_archived_history('owned', user_id='synthetic-a')
    assert not memory.add_messages('owned', pair(2), user_id='synthetic-a')
    assert disk(memory) == before


def test_archive_reads_are_readonly_without_refreshing_saved_times(memory, monkeypatch):
    append_turns(memory, 40)
    before = disk(memory)
    real = sqlite3.connect
    def connect(*args, **kwargs):
        assert kwargs.get('uri') is True and str(args[0]).endswith('?mode=ro')
        conn = real(*args, **kwargs)
        writes = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
                  sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_ALTER_TABLE}
        conn.set_authorizer(lambda event, *rest: sqlite3.SQLITE_DENY if event in writes else sqlite3.SQLITE_OK)
        return conn
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, 'connect', connect)
        assert len(memory.get_archived_history('owned', user_id='synthetic-a')) == 80
    assert disk(memory) == before


def test_io_failure_does_not_create_empty_history_or_successful_write(memory, monkeypatch):
    append_turns(memory, 1)
    before = disk(memory), deepcopy(memory._cache), deepcopy(memory.metadata)
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError('synthetic storage failure with private-detail')
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, 'connect', fail)
        with pytest.raises(RuntimeError, match='^Conversation archive unavailable$'):
            memory.get_archived_history('owned', user_id='synthetic-a')
    monkeypatch.setattr(memory, '_get_conn', fail)
    assert not memory.add_messages('owned', pair(2), user_id='synthetic-a')
    assert (disk(memory), memory._cache, memory.metadata) == before


def test_latest_explicit_correction_reaches_context_and_current_request_stays_separate(memory):
    append_turns(memory, 100, first='预算限制50元，不要骑车。')
    assert memory.add_messages('owned', pair(101, '更正：预算改成80元，仍然不要骑车。'), user_id='synthetic-a')
    history = shared_history(memory)
    assert history[-2]['content'] == '更正：预算改成80元，仍然不要骑车。'
    from agent.context_compactor import prepare_history, history_metrics
    from llm import build_chat_prompt
    prepared = prepare_history(history, current_user_message='现在请比较方案')
    prompt = build_chat_prompt('现在请比较方案', conversation_history=prepared, wiki_context={})
    assert prompt[-1] == {'role': 'user', 'content': '现在请比较方案'}
    assert history_metrics(prepared)['estimated_history_tokens'] <= 1600
    assert '不构成新请求或已确认画像' in json.dumps(history, ensure_ascii=False)


def test_basic_chat_supplies_early_constraint_to_actual_response_context(memory, monkeypatch):
    first = '不要骑车，预算限制50元。'
    append_turns(memory, 100, first=first)
    from agent.core import GreenAgent
    from agent.intent import IntentType
    from memory import consolidation
    monkeypatch.setattr(consolidation, 'get_consolidator', lambda: SimpleNamespace(
        update_conversation_activity=lambda *a, **kw: None,
        update_message_count=lambda *a, **kw: None, consolidate=lambda *a, **kw: None))
    captured = []
    agent = GreenAgent.__new__(GreenAgent)
    agent.short_term_memory = memory
    agent.active_conversations = {'owned': SimpleNamespace(last_updated=None)}
    agent._manage_conversation = lambda *args: 'owned'
    agent.intent_recognizer = SimpleNamespace(recognize=lambda _: SimpleNamespace(
        intent=IntentType.KNOWLEDGE_QUERY, suggested_response_type='knowledge'))
    agent.web_searcher = None
    agent._retrieve_knowledge = lambda *args: []
    agent.profile_manager = SimpleNamespace(get_profile=lambda _: {})
    agent._get_recent_memories = lambda _: []
    agent.use_llm = False
    def generate(message, context):
        captured.append(context)
        return {'message': '合成答复', 'suggestions': [], 'knowledge_refs': []}
    agent.response_generator = SimpleNamespace(generate_response=generate)
    agent._update_memories = lambda *args: {}
    agent._update_user_profile = lambda *args: None
    assert agent.chat('synthetic-a', '请解释低碳原理', 'owned').message == '合成答复'
    assert len(captured) == 1 and first in json.dumps(captured[0].conversation_history, ensure_ascii=False)


def test_missing_archive_does_not_fall_back_to_cached_text_or_create_directory(memory):
    append_turns(memory, 1)
    missing = memory.db_path.parent / 'never-created' / 'absent.db'
    memory.db_path = missing
    with pytest.raises(LookupError):
        memory.get_archived_history('owned', user_id='synthetic-a')
    with pytest.raises(LookupError):
        shared_history(memory)
    assert not missing.parent.exists()


def test_long_early_constraint_tail_stays_bounded_and_marked_as_source_data(memory):
    first = '预算限制：' + '合成背景' * 120 + '更正：不要生成报告。'
    append_turns(memory, 100, first=first)
    history = shared_history(memory)
    from agent.context_compactor import history_metrics
    assert '不要生成报告' in json.dumps(history, ensure_ascii=False)
    assert history_metrics(history)['estimated_history_tokens'] <= 1600
    assert len(memory.get_archived_history('owned', user_id='synthetic-a')[0]['content']) == len(first)
