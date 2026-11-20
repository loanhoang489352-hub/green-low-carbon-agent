"""Task outcomes over normally constructed isolated stores and controlled transports."""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from threading import Event
from types import SimpleNamespace
import time

import pytest

from evaluation.agent_stage import EXECUTION, evaluate, source_binding
from tests.test_itinerary_map_entry_20261029 import PublicPlaces, JsonBody

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT / 'tests/eval/agent_stage_cases_v1.json').read_text(encoding='utf-8'))
_observations = {}


class ControlledModel:
    model = 'controlled-stage-v1'
    def __init__(self):
        self.calls, self.city, self.cancel_event, self.mode = [], '杭州', None, 'travel'
    def chat(self, messages, **kwargs):
        self.calls.append(messages)
        if self.cancel_event is not None: self.cancel_event.set()
        if self.mode == 'energy':
            value = {'explanation': '优先检查已登记冰箱，保持当前舒适安排。',
                     'selected_action_ids': ['fridge_temp_setting'], 'confidence': .7}
        else:
            names = ['西湖博物馆', '断桥'] if self.city == '杭州' else ['苏州博物馆', '拙政园']
            value = {'schema_version': 1, 'days': [{'day': 1, 'city': self.city,
                'stops': [{'name': name} for name in names]}], 'assumptions': ['住宿与起点待确认']}
        return SimpleNamespace(content=json.dumps(value, ensure_ascii=False), error=None, model=self.model)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    import paths
    from rag import kg_store
    # Configure before normal constructors; guard every connection against leaving isolation.
    for name, value in list(vars(paths).items()):
        if name.endswith('_DB') and isinstance(value, Path): monkeypatch.setattr(paths, name, tmp_path / value.name)
    for name, value in {'DATA_DIR': tmp_path, 'LOG_DIR': tmp_path / 'logs', 'REPORTS_DIR': tmp_path / 'reports',
                        'VECTOR_DB_DIR': tmp_path / 'vectors'}.items(): monkeypatch.setattr(paths, name, value)
    for name, value in {'DATA_DIR': str(tmp_path), 'LLM_MOCK': 'false', 'UNDERSTANDING_MODE': 'rules',
            'JEV_ROUTING_MODE': 'off', 'JEV_ENERGY_RANKING_MODE': 'off', 'USE_LANGGRAPH': 'false',
            'USE_REACT': 'false', 'ENERGY_LLM_EXPLANATION': 'false', 'GAODE_API_KEY': 'synthetic-key',
            'DEEPSEEK_API_KEY': 'synthetic-model-key', 'ENV': 'test'}.items(): monkeypatch.setenv(name, value)
    original = sqlite3.connect
    def connect(database, *args, **kwargs):
        from urllib.parse import unquote, urlsplit
        from urllib.request import url2pathname
        value = str(database)
        if value.startswith('file:'):
            value = url2pathname(unquote(urlsplit(value).path))
        assert Path(value).resolve().is_relative_to(tmp_path.resolve()), 'database escaped synthetic directory'
        return original(database, *args, **kwargs)
    monkeypatch.setattr(sqlite3, 'connect', connect)
    def deny_network(*args, **kwargs): pytest.fail('uncontrolled network access')
    monkeypatch.setattr(socket, 'create_connection', deny_network)
    monkeypatch.setattr(socket.socket, 'connect', deny_network)
    from agent.core import GreenAgent
    from agent.conversation_store import ConversationStore
    from memory import short_term, working, long_term
    from user_profile import wiki_store, obsidian_export, dynamic_updater
    from agent.energy import household_store, delegation, weekly, planner
    from auth import account_manager
    import db_schema
    for module in (household_store, delegation, weekly): monkeypatch.setattr(module, 'HOUSEHOLDS_DB', paths.HOUSEHOLDS_DB)
    monkeypatch.setattr(planner, 'ENERGY_ACTIONS_DB', paths.ENERGY_ACTIONS_DB)
    for name in vars(paths):
        if name.endswith('_DB') and hasattr(db_schema, name): monkeypatch.setattr(db_schema, name, getattr(paths, name))
    monkeypatch.setattr(db_schema, 'SCHEMAS', [(str(tmp_path / Path(path).name), name, tables) for path, name, tables in db_schema.SCHEMAS])
    for module in (wiki_store, obsidian_export): monkeypatch.setattr(module, 'CONFIG_PATH', tmp_path / 'wiki-disabled.json')
    monkeypatch.setattr(working, 'WORKSPACE_SNAPSHOT_DIR', tmp_path / 'working')
    monkeypatch.setattr(working, '_working_memory_instance', None)
    monkeypatch.setattr(short_term, '_short_term_instance', None)
    monkeypatch.setattr(dynamic_updater, '_profile_updater', None)
    monkeypatch.setattr(kg_store, '_kg_store', None)
    monkeypatch.setattr(kg_store, '_DEFAULT_DB', tmp_path / 'knowledge_graph.db')
    monkeypatch.setattr(ConversationStore, '_instance', None)
    monkeypatch.setattr(long_term.LongTermMemory, '_compute_embedding_blob', lambda *a: None)
    monkeypatch.setattr(account_manager, 'DB_PATH', str(paths.ACCOUNTS_DB))
    monkeypatch.setattr(account_manager.AccountManager, '_initialized', False)
    db_schema.init_all_schemas()
    account_manager.AccountManager()
    agent = GreenAgent(enable_rag=False, use_llm=False)
    agent.profile_manager.create_profile('synthetic-a')
    agent.profile_manager.create_profile('synthetic-b')
    from agent.routing.demand import DialogueStateStore
    agent._dialogue_store = DialogueStateStore(tmp_path / 'dialogue_state.db')
    model, provider = ControlledModel(), PublicPlaces()
    from agent.travel import journey
    monkeypatch.setattr(journey, 'urlopen', provider.open)
    monkeypatch.setattr(journey, 'MIN_REQUEST_INTERVAL', 0)
    monkeypatch.setattr(agent.response_generator, '_get_llm_client', lambda: model)
    import llm
    monkeypatch.setattr(llm, 'get_llm_client', lambda *a, **kw: model)
    agent.use_llm = True
    from server import conversation_archive
    import agent.commands as commands
    monkeypatch.setattr(commands, 'command_read_paths', lambda: (agent._dialogue_store.path, paths.SHORT_TERM_DB))
    monkeypatch.setattr(conversation_archive, 'archive_path', lambda: paths.SHORT_TERM_DB)
    with sqlite3.connect(paths.HOUSEHOLDS_DB) as conn:
        columns = {row[1] for row in conn.execute('PRAGMA table_info(household_plans)')}
    schema = {'plan_id', 'user_id', 'variant_id', 'plan_json', 'status', 'created_at'} <= columns
    assert schema
    state = SimpleNamespace(agent=agent, provider=provider, model=model, schema=schema,
                            started=time.perf_counter(), directory=tmp_path)
    try: yield state
    finally:
        from db.connection import close_all
        close_all()


def run(runtime, text='杭州一日游', *, key='a' * 32, **kwargs):
    return runtime.agent.chat_enhanced('synthetic-a', text, command_id=key, **kwargs)


def task(runtime, cid):
    return runtime.agent._dialogue_store.load('synthetic-a', cid)['task_envelopes']['travel']


def saved(runtime, result):
    from memory.short_term import ShortTermMemory
    entries = ShortTermMemory(runtime.agent.short_term_memory.db_path).get_conversation_history(result.conversation_id)
    return bool(entries and entries[-1]['content'] == result.message and result.personalization_info['run']['status'] == 'done')


def record(runtime, case_id, checks, outcome='complete', engine='core'):
    with sqlite3.connect(runtime.agent._dialogue_store.path) as conn:
        budgets = [json.loads(row[0]) for row in conn.execute('SELECT budget_json FROM agent_runs')]
    observation = {'case_id': case_id, 'engine': engine, 'normal_schema': runtime.schema, 'outcome': outcome,
        'checks': checks, 'metrics': {'duration_ms': round((time.perf_counter() - runtime.started) * 1000, 2),
            'model_admissions': sum(value.get('model_calls', 0) for value in budgets),
            'tool_admissions': sum(value.get('tool_calls', 0) for value in budgets),
            'provider_requests': len(runtime.model.calls) + len(runtime.provider.requests)}}
    assert case_id not in _observations
    _observations[case_id] = observation
    evidence = {'schema_version': 1, 'binding': source_binding(ROOT, SPEC), 'execution': EXECUTION,
                'observations': list(_observations.values())}
    destination = os.getenv('AGENT_STAGE_OBSERVATIONS')
    if destination:
        file = Path(destination); file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
    expected = next(value for value in SPEC['cases'] if value['case_id'] == case_id)
    assert set(checks) == set(expected['checks']) and all(type(value) is bool for value in checks.values())
    assert all(checks.values()), checks
    assert outcome == expected['outcome']


def test_travel_city_change(runtime):
    first = run(runtime, start_new=True)
    before = task(runtime, first.conversation_id)
    runtime.model.city = '苏州'
    second = run(runtime, '我不去杭州了，改去苏州一日游', conversation_id=first.conversation_id, key='b' * 32)
    current = task(runtime, second.conversation_id)
    day = second.tool_result['itinerary']['days'][0]
    record(runtime, 'travel_city_change', {'same_task': current['task_id'] == before['task_id'],
        'city_changed': day['city'] == '苏州',
        'old_evidence_removed': not any(point['id'] in ('a', 'b') for point in day['places']),
        'new_public_evidence': {point['id'] for point in day['places']} == {'e', 'f'} and bool(day['legs'][0]['routes']),
        'saved_and_terminal': saved(runtime, second)})


def test_command_replay(runtime):
    from agent.commands import read_command_status
    first = run(runtime, start_new=True)
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    second = run(runtime, start_new=True)
    record(runtime, 'command_replay', {'same_result': first.tool_result == second.tool_result and first.message == second.message,
        'no_new_model_or_tool': counts == (len(runtime.model.calls), len(runtime.provider.requests)),
        'one_saved_turn': len(runtime.agent.short_term_memory.get_conversation_history(first.conversation_id)) == 2,
        'same_run': first.personalization_info['run']['run_id'] == second.personalization_info['run']['run_id'],
        'durable_command': read_command_status('synthetic-a', 'a' * 32)['status'] == 'done'})


def test_energy_comfort(runtime, monkeypatch):
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'true')
    runtime.model.mode = 'energy'
    result = run(runtime, '我家3人住北京，有空调、冰箱和洗衣机，月电费250元，不用燃气，保持舒适优先，给我家庭节能方案', start_new=True)
    info = result.personalization_info
    plan, card = info['energy_plan'], info['today_card']
    view = result.tool_result['energy']
    with sqlite3.connect(runtime.directory / 'households.db') as conn:
        stored = json.loads(conn.execute('SELECT plan_json FROM household_plans WHERE plan_id=?', (plan['id'],)).fetchone()[0])
    ids = [value['id'] for value in plan['actions'][:3]]
    report = Path(info['html_report_path']).read_text(encoding='utf-8') if info['html_report_path'] else ''
    titles = [value['title'] for value in plan['actions'][:3]]
    positions = [report.find(title) for title in titles]
    record(runtime, 'energy_comfort', {'comfort_applied': view['priority'] == 'comfort',
        'plan_saved': info['plan_commit']['status'] == 'saved' and stored == plan,
        'card_order_matches': [value['id'] for value in card['actions']] == ids == [value['id'] for value in view['variants']['recommended']['actions']],
        'report_order_matches': bool(report) and all(value >= 0 for value in positions) and positions == sorted(positions),
        'no_verified_savings_claim': all(value['carbon_saving'] == '未实测' for value in result.recommendations)})


def test_cancel_late(runtime):
    from agent.trace import JobCancelled
    event = Event(); runtime.model.cancel_event = event
    with pytest.raises(JobCancelled): run(runtime, start_new=True, cancel_event=event)
    with sqlite3.connect(runtime.agent._dialogue_store.path) as conn:
        statuses = [row[0] for row in conn.execute('SELECT status FROM agent_runs')]
    contexts = runtime.agent.conversation_store.list_user_conversations('synthetic-a')
    cid = contexts[0].conversation_id
    current = runtime.agent._dialogue_store.load('synthetic-a', cid).get('task_envelopes', {}).get('travel', {})
    record(runtime, 'cancel_late', {'late_result_rejected': len(runtime.model.calls) == 1,
        'no_saved_turn': not runtime.agent.short_term_memory.get_conversation_history(cid),
        'cancelled_journal': statuses == ['cancelled'],
        'no_proposal_commit': not current.get('itinerary', {}).get('proposal')}, outcome='cancelled')


def test_restart_recovery(runtime, monkeypatch):
    from agent.commands import read_command_status
    from server.conversation_archive import read_history
    from server.errors import APIError
    first = run(runtime, start_new=True)
    before = len(runtime.model.calls), len(runtime.provider.requests)
    # Throw away the agent handle: read adapters have no route back to it.
    monkeypatch.setattr(runtime.agent, 'chat_enhanced', lambda *a, **kw: pytest.fail('read reexecuted business'))
    result = read_command_status('synthetic-a', 'a' * 32)
    history = read_history('synthetic-a', first.conversation_id)
    from agent.travel.presentation import presentation_snapshot
    expected_view = presentation_snapshot(first)['tool_result']
    with pytest.raises(APIError) as error: read_history('synthetic-b', first.conversation_id)
    code = '''
import sys,importlib.abc,json
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self,name,*args):
        if name in ('agent.core','main'): raise AssertionError('reader initialized agent')
sys.meta_path.insert(0,Guard())
from agent.commands import read_command_status
from server.conversation_archive import read_history
value=read_command_status('synthetic-a','a'*32)
assert value['status']=='done'
assert read_history('synthetic-a',value['conversation_id'])[-1]['metadata']['presentation']
assert read_command_status('synthetic-b','a'*32) is None
print('independent-read-pass')
'''
    child = subprocess.run([sys.executable, '-c', code], cwd=runtime.directory,
        env=dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1'),
        text=True, capture_output=True, timeout=20)
    record(runtime, 'restart_recovery', {'owned_result_read': result['status'] == 'done',
        'same_presentation': history[-1]['metadata']['presentation']['tool_result'] == expected_view and result['result']['tool_result'] == first.tool_result,
        'no_business_reexecution': before == (len(runtime.model.calls), len(runtime.provider.requests)),
        'foreign_rejected': error.value.status == 404 and read_command_status('synthetic-b', 'a' * 32) is None,
        'no_agent_initialization': child.returncode == 0 and child.stdout.strip() == 'independent-read-pass'})


def test_unknown_routes(runtime):
    runtime.provider.route_failure = True
    result = run(runtime, start_new=True)
    model = result.tool_result['itinerary']
    record(runtime, 'unknown_routes', {'points_kept': model['coverage']['places_verified'] == 2,
        'no_invented_route': all(not leg['routes'] for day in model['days'] for leg in day['legs']),
        'coverage_partial': model['coverage']['partial'] is True,
        'no_total_claim': '暂不生成行程碳总量' in result.message,
        'partial_journal': result.personalization_info['run']['status'] == 'partial'}, outcome='partial')


def test_transport_equivalence(runtime, monkeypatch):
    import server.chat_jobs as jobs_module
    import llm.user_keys
    import utils.geolocate
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    from agent.commands import read_command_status
    jobs = jobs_module.ChatJobStore(max_running=1)
    monkeypatch.setattr(jobs_module, 'get_chat_job_store', lambda: jobs)
    monkeypatch.setattr(llm.user_keys, 'has_key', lambda *a: True)
    monkeypatch.setattr(utils.geolocate, 'best_location', lambda **kw: SimpleNamespace(to_dict=lambda: {}))
    registry = RouterRegistry(); register_chat_routes(registry)
    results, readable, terminals = [], [], []
    try:
        for index, path in enumerate(('/api/chat/enhanced', '/api/chat/stream-trace', '/api/chat/jobs')):
            output = []
            handler = SimpleNamespace(current_user={'user_id': 'synthetic-a'}, agent=runtime.agent,
                path=path, headers={}, client_address=('127.0.0.1', 0), wfile=io.BytesIO(),
                send_response=lambda *a: None, send_header=lambda *a: None, end_headers=lambda: None,
                send_json=lambda value, **kw: output.append(value))
            key = str(index + 1) * 32
            registry.find('POST', path).handler(handler, {'message': '杭州一日游', 'start_new': True, 'command_id': key})
            if index == 0: result = output[-1]; terminals.append(True)
            elif index == 1:
                stream = handler.wfile.getvalue().decode('utf-8')
                result = json.loads(stream.split('event: done\ndata: ', 1)[1].split('\n\n', 1)[0])
                terminals.append('event: error' not in stream)
            else:
                deadline = time.monotonic() + 8
                while True:
                    value = jobs.poll('synthetic-a', output[-1]['job_id'])
                    if value['status'] != 'running': break
                    assert time.monotonic() < deadline
                    time.sleep(.01)
                terminals.append(value['status'] == 'done'); result = value['result']
            results.append(result)
            readable.append(read_command_status('synthetic-a', key)['status'] == 'done')
    finally: jobs.shutdown(wait=True)
    plans = [deepcopy(result['tool_result']) for result in results]
    # Identity and observation time differ between independent legitimate runs.
    def strip(value):
        if isinstance(value, dict): return {key: strip(item) for key, item in value.items() if key not in ('task_id','task_version','queried_at','verified_at','observed_at','acquired_at','returned_at')}
        if isinstance(value, list): return [strip(item) for item in value]
        return value
    normalized = [strip(plan) for plan in plans]
    record(runtime, 'transport_equivalence', {'same_plan_contract': normalized[0] == normalized[1] == normalized[2],
        'all_saved': all(result['personalization']['conversation_commit']['saved'] for result in results),
        'all_commands_readable': all(readable),
        'one_business_execution_each': len(runtime.model.calls) == 3,
        'sse_done_and_job_done': all(terminals)}, engine='core_json_sse_jobs')


def test_stale_selection(runtime, monkeypatch):
    from agent.travel import journey
    original = runtime.provider.open
    def places(request, **kwargs):
        import urllib.parse
        url = urllib.parse.urlsplit(request.full_url); query = urllib.parse.parse_qs(url.query)
        if url.path.endswith('/place/text') and query['keywords'][0] == '西湖博物馆':
            return JsonBody({'status': '1', 'pois': [{'id': value, 'name': name, 'cityname': '杭州市',
                'adcode': '330100', 'location': '120.15,30.24', 'type': '科教文化服务;博物馆'}
                for value, name in [('main', '西湖博物馆(总馆)'), ('branch', '西湖博物馆(分馆)')]]})
        return original(request, **kwargs)
    monkeypatch.setattr(journey, 'urlopen', places)
    first = run(runtime, '杭州一日游，必须去西湖博物馆和断桥', start_new=True)
    before = task(runtime, first.conversation_id)
    action = {'type':'travel_place','task_id':before['task_id'],'task_version':before['version'],
              'day':1,'place_index':1,'poi_id':'main'}
    text = '确认第1天第1站：西湖博物馆(总馆)'
    confirmed = run(runtime, text, conversation_id=first.conversation_id, key='b' * 32, plan_action=action)
    current = task(runtime, first.conversation_id)
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    again = run(runtime, text, conversation_id=first.conversation_id, key='b' * 32, plan_action=action)
    no_work = counts == (len(runtime.model.calls), len(runtime.provider.requests))
    late = run(runtime, '确认旧按钮', conversation_id=first.conversation_id, key='c' * 32, plan_action=action)
    record(runtime, 'stale_selection', {'valid_choice_applied': confirmed.tool_result['itinerary']['days'][0]['places'][0]['id'] == 'main',
        'duplicate_command_no_work': no_work and again.personalization_info['command']['replayed'],
        'old_choice_not_applied': '未应用' in late.message,
        'task_version_preserved': task(runtime, first.conversation_id)['version'] == current['version'],
        'saved_and_terminal': saved(runtime, late)})


def test_full_task_contract_gate():
    evidence = {'schema_version':1, 'binding':source_binding(ROOT, SPEC), 'execution':EXECUTION,
                'observations':list(_observations.values())}
    report = evaluate(SPEC, evidence, evidence['binding'])
    assert report['contract_passed'], report
    assert report['release_eligible'] is False and report['pending_release_evidence']
