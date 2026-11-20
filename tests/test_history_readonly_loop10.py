"""Durable scoped recovery with no agent, model, writer initialization or secrets."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from memory.short_term import ShortTermMemory
from server import conversation_archive as archive
from server.errors import APIError
from server.router import RouterRegistry
from server.routers.chat import register_chat_routes
from server.routers.profile import register_profile_routes


@pytest.fixture
def saved(tmp_path, monkeypatch):
    memory = ShortTermMemory(str(tmp_path / 'short_term.db'))
    assert memory.add_messages('owned', [
        {'role': 'user', 'content': '合成杭州行程\n保留第一句'},
        {'role': 'assistant', 'content': '已保存的合成说明', 'metadata': {
            'intent': 'travel_planning', 'command_marker': {'claim_token': 'private-claim'},
            'command_result': {'payload': {'html_report_path': 'D:/private-report', 'token': 'private-token'}},
            'context_pack': {'profile': 'private-profile'}}}], user_id='synthetic-a')
    assert memory.add_messages('other', [{'role': 'user', 'content': 'private-other-user'}], user_id='synthetic-b')
    monkeypatch.setattr(archive, 'archive_path', lambda: memory.db_path)
    return memory


def change(saved, payload):
    with sqlite3.connect(saved.db_path) as conn:
        conn.execute('UPDATE conversations SET payload=? WHERE conversation_id=?',
                     (payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False), 'owned'))


def test_owned_read_is_display_only_and_does_not_write_or_refresh_timestamps(saved, monkeypatch):
    original = sqlite3.connect
    statements = []
    forbidden = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
                 sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_DROP_TABLE}
    def connect(*a, **kw):
        assert kw.get('uri') and str(a[0]).endswith('?mode=ro')
        conn = original(*a, **kw)
        conn.set_authorizer(lambda action, *args: sqlite3.SQLITE_DENY if action in forbidden else sqlite3.SQLITE_OK)
        conn.set_trace_callback(statements.append)
        return conn
    with original(saved.db_path) as conn:
        before = conn.execute('SELECT * FROM conversation_meta ORDER BY conversation_id').fetchall()
    with monkeypatch.context() as patch:
        patch.setattr(archive.sqlite3, 'connect', connect)
        history = archive.read_history('synthetic-a', 'owned')
        assert archive.list_conversations('synthetic-a')[0]['preview'] == '合成杭州行程 保留第一句'
    assert len(history) == 2 and history[-1]['metadata'] == {'intent': 'travel_planning'}
    assert all(set(item) == {'role', 'content', 'timestamp', 'metadata'} for item in history)
    assert 'private-' not in json.dumps(history)
    with original(saved.db_path) as conn:
        assert conn.execute('SELECT * FROM conversation_meta ORDER BY conversation_id').fetchall() == before
    assert not any(s.split(' ', 1)[0].upper() in ('CREATE', 'INSERT', 'UPDATE', 'DELETE') for s in statements)


@pytest.mark.parametrize('user,cid,code', [
    (None, 'owned', 'UNAUTHORIZED'), ('', 'owned', 'UNAUTHORIZED'),
    ('synthetic-a', 'other', 'NOT_FOUND'), ('synthetic-b', 'owned', 'NOT_FOUND'),
    ('synthetic-a', 'missing', 'NOT_FOUND'), ('synthetic-a', None, 'BAD_REQUEST'),
    ('synthetic-a', 12, 'BAD_REQUEST'), ('synthetic-a', [], 'BAD_REQUEST'),
    ('synthetic-a', 'x/y', 'BAD_REQUEST'), ('synthetic-a', 'x\\y', 'BAD_REQUEST'),
    ('synthetic-a', 'x\n', 'BAD_REQUEST'), ('synthetic-a', 'x' * 129, 'BAD_REQUEST'),
])
def test_owner_and_input_fail_closed(saved, user, cid, code):
    with pytest.raises(APIError) as error:
        archive.read_history(user, cid)
    assert error.value.code == code and 'private-' not in str(error.value)


def test_missing_database_does_not_create_parent_and_lists_empty(tmp_path, monkeypatch):
    path = tmp_path / 'absent' / 'short.db'
    monkeypatch.setattr(archive, 'archive_path', lambda: path)
    assert archive.list_conversations('synthetic-a') == []
    with pytest.raises(APIError) as error:
        archive.read_history('synthetic-a', 'owned')
    assert error.value.status == 404 and not path.parent.exists()


@pytest.mark.parametrize('kind', ['corrupt', 'old_schema'])
def test_existing_unusable_database_is_fixed_503_not_empty(tmp_path, monkeypatch, kind):
    path = tmp_path / 'private-filename.db'
    if kind == 'corrupt': path.write_bytes(b'not a database')
    else:
        with sqlite3.connect(path) as conn: conn.execute('CREATE TABLE conversations (id TEXT)')
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(archive, 'archive_path', lambda: path)
    for action in (lambda: archive.list_conversations('synthetic-a'), lambda: archive.read_history('synthetic-a', 'owned')):
        with pytest.raises(APIError) as error: action()
        assert error.value.status == 503 and 'private-filename' not in str(error.value)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


@pytest.mark.parametrize('payload', ['broken-json', '{}', '[7]', 'null'])
def test_corrupt_payload_has_no_invented_history_but_metadata_still_lists(saved, payload):
    change(saved, payload)
    with pytest.raises(APIError) as error: archive.read_history('synthetic-a', 'owned')
    assert error.value.status == 503
    assert archive.list_conversations('synthetic-a')[0]['preview'] == ''


def test_size_limit_does_not_return_truncated_routes(saved, monkeypatch):
    monkeypatch.setattr(archive, 'MAX_ARCHIVE_BYTES', 8)
    with pytest.raises(APIError) as error: archive.read_history('synthetic-a', 'owned')
    assert error.value.status == 503
    assert archive.list_conversations('synthetic-a')[0]['preview'] == ''


def test_read_uses_current_database_not_stale_writer_cache_and_deleted_messages_stay_gone(saved):
    original = saved.get_conversation_history('owned')
    change(saved, [{'role': 'assistant', 'content': '另一个worker已提交的新版'}])
    assert archive.read_history('synthetic-a', 'owned')[0]['content'] == '另一个worker已提交的新版'
    assert saved.get_conversation_history('owned') == original
    with sqlite3.connect(saved.db_path) as conn:
        conn.execute('DELETE FROM conversations WHERE conversation_id=?', ('owned',))
    assert archive.list_conversations('synthetic-a') == []
    with pytest.raises(APIError) as error: archive.read_history('synthetic-a', 'owned')
    assert error.value.status == 404


def test_missing_or_changed_owner_never_falls_back_to_memory(saved):
    with sqlite3.connect(saved.db_path) as conn:
        conn.execute('UPDATE conversation_meta SET user_id=NULL WHERE conversation_id=?', ('owned',))
    assert archive.list_conversations('synthetic-a') == []
    with pytest.raises(APIError) as error: archive.read_history('synthetic-a', 'owned')
    assert error.value.status == 404
    with sqlite3.connect(saved.db_path) as conn:
        conn.execute('UPDATE conversation_meta SET user_id=? WHERE conversation_id=?', ('synthetic-b', 'owned'))
    assert archive.read_history('synthetic-b', 'owned')


def test_history_preserves_legacy_text_and_projects_travel_and_energy(saved):
    route = {'request_kind': 'itinerary', 'itinerary': {'schema_version': 1, 'days': [{
        'day': 1, 'city': '杭州', 'places': [{'id': 'p1', 'name': '合成景点', 'lng': 120.1, 'lat': 30.2}],
        'legs': [{'routes': [{'type': '公交', 'geometry_segments': [{'polyline': '120.1,30.2;120.2,30.3'}],
                              'navigation_url': 'https://map.test/path?key=private-map-key&from=p1',
                              'api_key': 'private-key'}]}]}]}, 'profile': 'private-profile'}
    energy = {'request_kind': 'energy', 'energy': {'schema_version': 1, 'title': '合成家庭方案',
              'variants': {'recommended': {'title': '本次推荐', 'actions': [{'id': 'a1', 'title': '冰箱检查', 'estimate_label': '参考范围'}]}}}}
    change(saved, [{'role': 'user', 'content': '旧文字'},
                   {'role': 'system', 'content': 'private-system'}, {'role': 'tool', 'content': 'private-raw-tool'},
                   {'role': 'assistant', 'content': '地图', 'metadata': {'presentation': {'schema_version': 1, 'tool_result': route}}},
                   {'role': 'assistant', 'content': '家庭', 'metadata': {'presentation': {'schema_version': 1, 'tool_result': energy}}}])
    history = archive.read_history('synthetic-a', 'owned')
    assert len(history) == 3 and history[0]['metadata'] == {}
    restored = history[1]['metadata']['presentation']['tool_result']
    segment = restored['itinerary']['days'][0]['legs'][0]['routes'][0]
    assert segment['geometry_segments'][0]['polyline'] == '120.1,30.2;120.2,30.3'
    assert segment['navigation_url'] == 'https://map.test/path?from=p1'
    assert history[2]['metadata']['presentation']['tool_result'] == energy
    assert 'private-' not in json.dumps(history)


@pytest.mark.parametrize('status', ['omitted_private_location', 'omitted_size_limit'])
def test_explicit_omission_marker_survives_without_arbitrary_metadata(saved, status):
    change(saved, [{'role': 'assistant', 'content': '没有历史地图', 'metadata': {'presentation': {
        'schema_version': 1, 'presentation_status': status, 'file_path': 'private-path'}}}])
    value = archive.read_history('synthetic-a', 'owned')[0]['metadata']['presentation']
    assert value['presentation_status'] == status and value['tool_result']['routes'] == []
    assert 'private-' not in json.dumps(value)


@pytest.mark.parametrize('schema', [True, 2, '1'])
def test_unknown_presentation_schema_does_not_become_a_new_card(saved, schema):
    change(saved, [{'role': 'assistant', 'content': '保留正文', 'metadata': {
        'presentation': {'schema_version': schema, 'tool_result': {'request_kind': 'energy'}}}}])
    assert archive.read_history('synthetic-a', 'owned')[0] == {
        'role': 'assistant', 'content': '保留正文', 'timestamp': None, 'metadata': {}}


def test_list_is_sorted_bounded_and_preview_never_uses_system_tool(saved):
    for n in range(4):
        assert saved.add_messages(f'a{n}', [{'role': 'system', 'content': 'private'},
            {'role': 'assistant', 'content': f'后备标题{n}'}], user_id='synthetic-a')
    with sqlite3.connect(saved.db_path) as conn:
        for n in range(4): conn.execute('UPDATE conversation_meta SET last_activity=? WHERE conversation_id=?', (f'2099-01-0{n+1}', f'a{n}'))
    assert [row['conversation_id'] for row in archive.list_conversations('synthetic-a', 2)] == ['a3', 'a2']
    assert len(archive.list_conversations('synthetic-a', -1)) == 1
    assert archive.list_conversations('synthetic-a', 'bad')[0]['preview'] == '后备标题3'
    assert all('private' not in json.dumps(row) for row in archive.list_conversations('synthetic-a', 999))


class ColdHandler:
    def __init__(self, path, user='synthetic-a'):
        self.path, self.current_user = path, {'user_id': user}
    @property
    def agent(self): pytest.fail('history initialized GreenAgent')
    def send_json(self, value): self.response = value


@pytest.mark.parametrize('method,path,body', [
    ('GET', '/api/conversation/owned?user_id=synthetic-b', None),
    ('POST', '/api/conversation/history', {'conversation_id': 'owned', 'user_id': 'synthetic-b'}),
    ('GET', '/api/conversations?user_id=synthetic-b&limit=1', None),
])
def test_real_routes_read_owned_archive_without_agent(saved, method, path, body):
    registry = RouterRegistry(); register_chat_routes(registry); register_profile_routes(registry)
    route = registry.find(method, path.split('?')[0]); assert route.auth_required
    handler = ColdHandler(path)
    route.handler(handler) if body is None else route.handler(handler, body)
    assert handler.response.get('history') or handler.response.get('count') == 1
    handler.current_user = {}
    with pytest.raises(APIError) as error:
        route.handler(handler) if body is None else route.handler(handler, body)
    assert error.value.status == 401


def test_get_history_rejects_extra_or_encoded_path_segments(saved):
    registry = RouterRegistry(); register_profile_routes(registry)
    for path in ('/api/conversation/x/owned', '/api/conversation/x%2Fowned'):
        with pytest.raises(APIError) as error: registry.find('GET', path).handler(ColdHandler(path))
        assert error.value.status == 400


def test_fresh_process_reads_all_routes_with_model_imports_forbidden(saved, tmp_path):
    change(saved, [{'role': 'assistant', 'content': '合成历史卡', 'metadata': {
        'intent': 'travel_planning', 'presentation': {'schema_version': 1, 'tool_result': {
            'request_kind': 'itinerary', 'itinerary': {'days': []}}}}}])
    code = '''
import sys, importlib.abc, json
from pathlib import Path
class Deny(importlib.abc.MetaPathFinder):
    def find_spec(self, name, *args):
        if name in ('main', 'agent.core', 'agent.langgraph_agent') or name.split('.')[0] in ('llm', 'rag', 'chromadb', 'sentence_transformers'):
            raise AssertionError('unexpected cold import: '+name)
sys.meta_path.insert(0,Deny())
from server import conversation_archive as a
a.archive_path=lambda:Path(sys.argv[1])
from server.router import RouterRegistry
from server.routers.chat import register_chat_routes
from server.routers.profile import register_profile_routes
r=RouterRegistry(); register_chat_routes(r); register_profile_routes(r)
class H:
    current_user={'user_id':'synthetic-a'}
    @property
    def agent(self): raise AssertionError('agent access')
    def send_json(self,v): self.result=v
for method,path,data in [('GET','/api/conversations',None),('GET','/api/conversation/owned',None),('POST','/api/conversation/history',{'conversation_id':'owned'})]:
    h=H(); h.path=path
    f=r.find(method,path).handler
    f(h) if data is None else f(h,data)
    assert h.result
assert a.read_history('synthetic-a','owned')[-1]['metadata']['presentation']['tool_result']['request_kind']=='itinerary'
assert 'agent.core' not in sys.modules and 'llm' not in sys.modules
print('cold-readonly-pass')
'''
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'), PYTHONDONTWRITEBYTECODE='1')
    run = subprocess.run([sys.executable, '-c', code, str(saved.db_path)], cwd=tmp_path,
                         env=env, capture_output=True, text=True, timeout=20)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == 'cold-readonly-pass'
