"""Explicit continuation of missing public adjacent roads, using isolated stores."""
from copy import deepcopy
import json
import io
import sqlite3
import time
import socket
import threading
from types import SimpleNamespace
from threading import Event

import pytest

_SOCKET_CONNECT = socket.socket.connect
_CREATE_CONNECTION = socket.create_connection

from tests.test_agent_stage_tasks_loop11 import runtime, task

MESSAGE = '补查当前行程未核验的公共路段'


def partial(runtime):
    runtime.provider.route_failure = True
    first = runtime.agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True, command_id='a'*32)
    runtime.provider.route_failure = False
    return first


def action(first):
    return {'type': 'travel_roads_continue', 'reference': deepcopy(first.personalization_info['public_plan_ref'])}


def resume(runtime, first, **kwargs):
    return runtime.agent.chat_enhanced('synthetic-a', MESSAGE, conversation_id=first.conversation_id,
        plan_action=action(first), command_id='b'*32, **kwargs)


def test_core_continues_missing_road_without_regenerating_points(runtime):
    first = partial(runtime)
    old = task(runtime, first.conversation_id)
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    second = resume(runtime, first)
    assert second.tool_result['itinerary']['coverage']['legs_verified'] == 1
    current = task(runtime, first.conversation_id)
    assert len(runtime.model.calls) == counts[0]
    assert all(path != '/v3/place/text' for path, query in runtime.provider.requests[counts[1]:])
    assert current['task_id'] == old['task_id'] and current['version'] == old['version']
    assert current['goal'] == old['goal'] and current['updates'] == old['updates']
    assert current['itinerary']['proposal'] == old['itinerary']['proposal']
    assert current['itinerary']['journey']['days'][0]['places'] == old['itinerary']['journey']['days'][0]['places']
    assert current['itinerary']['journey']['days'][0]['observed_at'] == old['itinerary']['journey']['days'][0]['observed_at']
    assert second.personalization_info['public_plan_ref']['run_id'] != first.personalization_info['public_plan_ref']['run_id']
    assert second.personalization_info['road_continuation']['base_ref'] == action(first)['reference']
    assert second.personalization_info['road_continuation']['queried_legs'] == 1
    budget = second.personalization_info['run']['budget']
    assert budget['model_calls'] == 0 and budget['tool_calls'] == 1


def test_control_action_preserves_task_instead_of_becoming_an_edit():
    from agent.routing.demand import Demand
    from agent.routing.task_context import advance_task_context
    envelope = {'task_id': 't', 'version': 2, 'domain': 'travel', 'status': 'active', 'user_id':'u',
        'conversation_id':'c', 'goal': '杭州一日游', 'updates': [], 'itinerary': {'proposal': {'days': []}}}
    demand = Demand(domain='travel', act='update', relation='continue', intent='travel_planning',
        rule='itinerary_road_continuation', message=MESSAGE,
        itinerary_change={'op': 'continue_public_roads', 'reference': {'task_id': 't', 'task_version': 2},
                          'user_id':'u','conversation_id':'c'})
    assert advance_task_context({'task_envelopes': {'travel': envelope}}, demand, MESSAGE) == {'travel': envelope}


def test_replay_is_original_result_and_old_snapshot_remains_immutable(runtime):
    from agent.run_journal import RunJournal
    first = partial(runtime)
    journal = RunJournal(runtime.agent._dialogue_store)
    original = journal.public_plan('synthetic-a', first.conversation_id, action(first)['reference']['run_id'])
    second = resume(runtime, first)
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    replay = resume(runtime, first)
    assert replay.personalization_info['public_plan_ref'] == second.personalization_info['public_plan_ref']
    assert replay.tool_result == second.tool_result and counts == (len(runtime.model.calls), len(runtime.provider.requests))
    assert journal.public_plan('synthetic-a', first.conversation_id, action(first)['reference']['run_id']) == original
    current = journal.public_plan('synthetic-a', first.conversation_id, second.personalization_info['public_plan_ref']['run_id'])
    assert [item['kind'] for item in current['payload']['acquisitions_for_task_version']] == ['leg']
    assert all(not point['acquisition_ids'] for day in current['payload']['days'] for point in day['places'])
    history = runtime.agent.short_term_memory.get_conversation_history(first.conversation_id)
    assert len(history) == 4 and history[-1]['metadata']['public_plan_ref'] == second.personalization_info['public_plan_ref']


def test_unavailable_road_gets_a_new_partial_snapshot_and_old_reference_is_rejected(runtime):
    first = partial(runtime)
    runtime.provider.route_failure = True
    second = resume(runtime, first)
    assert second.personalization_info['run']['status'] == 'partial'
    assert second.personalization_info['road_continuation']['new_legs'] == 0
    assert second.personalization_info['public_plan_ref']['task_version'] == action(first)['reference']['task_version']
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    rejected = runtime.agent.chat_enhanced('synthetic-a', MESSAGE, conversation_id=first.conversation_id,
        plan_action=action(first), command_id='c'*32)
    assert rejected.tool_result is None and '补路未执行' in rejected.message
    assert counts == (len(runtime.model.calls), len(runtime.provider.requests))


@pytest.mark.parametrize('mutation', ['hash', 'task', 'revision', 'run', 'schema', 'extra'])
def test_bad_reference_never_queries_or_edits_the_plan(runtime, mutation):
    first = partial(runtime)
    value = action(first)
    if mutation == 'hash': value['reference']['payload_sha256'] = '0'*64
    elif mutation == 'task': value['reference']['task_id'] = 'unknown'
    elif mutation == 'revision': value['reference']['state_revision'] += 1
    elif mutation == 'run':
        value['reference']['run_id'] = 'unknown'
        value['reference']['snapshot_id'] = 'unknown:travel:final_public'
    elif mutation == 'schema': value['reference']['schema_version'] = True
    else: value['reference']['extra'] = 'private-synthetic'
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    old = task(runtime, first.conversation_id)
    if mutation in ('schema', 'extra'):
        with pytest.raises(ValueError):
            runtime.agent.chat_enhanced('synthetic-a', MESSAGE, conversation_id=first.conversation_id, plan_action=value)
    else:
        rejected = runtime.agent.chat_enhanced('synthetic-a', MESSAGE, conversation_id=first.conversation_id, plan_action=value)
        assert rejected.tool_result is None and '补路未执行' in rejected.message
    assert task(runtime, first.conversation_id) == old
    assert counts == (len(runtime.model.calls), len(runtime.provider.requests))


def test_cross_account_reference_cannot_resume_an_owned_different_conversation(runtime):
    first = partial(runtime)
    other = runtime.agent.chat_enhanced('synthetic-b', '杭州一日游', start_new=True)
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    rejected = runtime.agent.chat_enhanced('synthetic-b', MESSAGE, conversation_id=other.conversation_id, plan_action=action(first))
    assert rejected.tool_result is None and '补路未执行' in rejected.message
    assert counts == (len(runtime.model.calls), len(runtime.provider.requests))


def test_source_revision_guard_and_current_projection_are_checked_readonly(runtime, monkeypatch):
    from agent.travel.road_continuation import resolve_continuation, RoadContinuationRejected
    first = partial(runtime)
    store = runtime.agent._dialogue_store
    state = store.load_for_update('synthetic-a', first.conversation_id)
    calls = []
    original = sqlite3.connect
    def connect(*args, **kwargs):
        conn = original(*args, **kwargs)
        if kwargs.get('uri'):
            assert 'mode=ro' in str(args[0])
            conn.set_trace_callback(calls.append)
        return conn
    monkeypatch.setattr(sqlite3, 'connect', connect)
    source = resolve_continuation(store.path, 'synthetic-a', first.conversation_id, action(first)['reference'], state.revision)
    assert source['task'] == task(runtime, first.conversation_id)
    assert sum(sql.strip().upper() == 'BEGIN' for sql in calls) == 1
    assert not any(sql.lstrip().upper().startswith(('CREATE','INSERT','UPDATE','ALTER','DELETE')) for sql in calls)
    with pytest.raises(RoadContinuationRejected):
        resolve_continuation(store.path, 'synthetic-a', first.conversation_id, action(first)['reference'], state.revision-1)
    state['task_envelopes']['travel']['itinerary']['journey']['days'][0]['places'][0]['name'] = '其他公共博物馆'
    store.save('synthetic-a', first.conversation_id, state)
    with pytest.raises(RoadContinuationRejected):
        resolve_continuation(store.path, 'synthetic-a', first.conversation_id, action(first)['reference'])


def test_unchanged_window_rejects_expired_or_future_evidence_without_a_route_call(runtime, monkeypatch):
    import agent.travel.road_continuation as continuation
    from agent.travel.journey import REUSE_SECONDS
    first = partial(runtime)
    model = task(runtime, first.conversation_id)['itinerary']
    observed = model['journey']['days'][0]['observed_at']
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    for clock in (observed+REUSE_SECONDS+1, observed-1):
        with monkeypatch.context() as patch:
            patch.setattr(continuation.time, 'time', lambda:clock)
            with pytest.raises(continuation.RoadContinuationRejected):
                continuation.resolve_continuation(runtime.agent._dialogue_store.path, 'synthetic-a', first.conversation_id, action(first)['reference'])
    assert counts == (len(runtime.model.calls), len(runtime.provider.requests))


def test_parent_tool_budget_stops_before_new_requests_and_leaves_old_snapshot(runtime):
    from agent.run_context import RunContext, activate_run
    from agent.tool_runtime import RunBudget, RuntimeLimit
    first = partial(runtime)
    old = task(runtime, first.conversation_id)['itinerary']['journey']
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    with pytest.raises(RuntimeLimit):
        with activate_run(RunContext('synthetic-a', first.conversation_id, budget=RunBudget(max_tool_calls=0))):
            runtime.agent.chat_enhanced('synthetic-a', MESSAGE, conversation_id=first.conversation_id, plan_action=action(first))
    assert task(runtime, first.conversation_id)['itinerary']['journey'] == old
    assert counts == (len(runtime.model.calls), len(runtime.provider.requests))


def test_cancel_after_transport_does_not_accept_late_road_or_new_final(runtime, monkeypatch):
    from agent.trace import JobCancelled
    from agent.travel import journey
    first = partial(runtime)
    old = task(runtime, first.conversation_id)['itinerary']['journey']
    event = Event()
    original = runtime.provider.open
    def opened(*args, **kwargs):
        value = original(*args, **kwargs); event.set(); return value
    monkeypatch.setattr(journey, 'urlopen', opened)
    with pytest.raises(JobCancelled): resume(runtime, first, cancel_event=event)
    assert task(runtime, first.conversation_id)['itinerary']['journey'] == old
    with sqlite3.connect(runtime.agent._dialogue_store.path) as conn:
        assert conn.execute('SELECT count(*) FROM agent_public_plan_snapshots').fetchone()[0] == 1
        assert [row[0] for row in conn.execute('SELECT status FROM agent_runs ORDER BY created_at, rowid')][-1] == 'cancelled'


def http_call(runtime, path, data, monkeypatch, *, key=True):
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    import llm.user_keys
    import utils.geolocate
    monkeypatch.setattr(llm.user_keys, 'has_key', lambda *args:key)
    monkeypatch.setattr(utils.geolocate, 'best_location', lambda **kwargs:pytest.fail('continuation requested geolocation'))
    registry = RouterRegistry(); register_chat_routes(registry)
    output = []
    host = SimpleNamespace(current_user={'user_id':'synthetic-a'}, agent=runtime.agent, path=path,
        headers={}, client_address=('127.0.0.1',0), wfile=io.BytesIO(),send_response=lambda *args:None,
        send_header=lambda *args:None, end_headers=lambda:None, send_json=lambda value, **kwargs:output.append(value))
    registry.find('POST',path).handler(host, data)
    return output, host


@pytest.mark.parametrize('path', ['/api/chat/enhanced','/api/chat/stream-trace','/api/chat/jobs'])
def test_json_sse_and_jobs_continue_the_same_explicit_scope(runtime, monkeypatch, path):
    import server.chat_jobs as jobs_module
    jobs = jobs_module.ChatJobStore(max_running=1)
    monkeypatch.setattr(jobs_module, 'get_chat_job_store', lambda:jobs)
    first = partial(runtime)
    data = {'message':MESSAGE, 'conversation_id':first.conversation_id, 'plan_action':action(first), 'command_id':'b'*32}
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    try:
        output, host = http_call(runtime, path, data, monkeypatch)
        if path.endswith('enhanced'): result = output[-1]
        elif path.endswith('stream-trace'):
            text = host.wfile.getvalue().decode('utf-8')
            assert 'event: error' not in text
            result = json.loads(text.split('event: done\ndata: ',1)[1].split('\n\n',1)[0])
        else:
            deadline = time.monotonic()+8
            while True:
                polled = jobs.poll('synthetic-a', output[-1]['job_id'])
                if polled['status'] != 'running': break
                assert time.monotonic() < deadline; time.sleep(.01)
            assert polled['status'] == 'done'; result = polled['result']
        assert result['tool_result']['itinerary']['coverage']['legs_verified'] == 1
        assert result['personalization']['road_continuation']['base_ref'] == action(first)['reference']
        assert result['personalization']['run']['budget']['model_calls'] == 0
        assert len(runtime.model.calls) == counts[0]
        assert all(path != '/v3/place/text' for path, query in runtime.provider.requests[counts[1]:])
        history = runtime.agent.short_term_memory.get_conversation_history(first.conversation_id)
        assert history[-1]['metadata']['public_plan_ref'] == result['personalization']['public_plan_ref']
    finally: jobs.shutdown(wait=True)


@pytest.mark.parametrize('change', ['text','location','new','missing_cid','extra','client_point','bad_ref'])
def test_http_rejects_unapproved_context_before_location_and_execution(runtime, monkeypatch, change):
    from server.errors import APIError
    first = partial(runtime)
    data = {'message':MESSAGE,'conversation_id':first.conversation_id,'plan_action':action(first)}
    if change == 'text': data['message'] += '，并改去苏州'
    elif change == 'location': data['location'] = {'lat':30,'lng':120}
    elif change == 'new': data['start_new'] = True
    elif change == 'missing_cid': data.pop('conversation_id')
    elif change == 'extra': data['plan_action']['budget'] = 999
    elif change == 'client_point': data['plan_action']['points'] = []
    else: data['plan_action']['reference']['task_version'] = True
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    with pytest.raises(APIError) as error: http_call(runtime, '/api/chat/enhanced', data, monkeypatch)
    assert error.value.code == 'BAD_REQUEST'
    assert counts == (len(runtime.model.calls), len(runtime.provider.requests))


def test_account_key_gate_is_preserved_for_explicit_road_only_action(runtime, monkeypatch):
    from server.errors import APIError
    first = partial(runtime)
    data = {'message':MESSAGE,'conversation_id':first.conversation_id,'plan_action':action(first)}
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    with pytest.raises(APIError) as error: http_call(runtime, '/api/chat/enhanced', data, monkeypatch, key=False)
    assert error.value.code == 'FORBIDDEN'
    assert counts == (len(runtime.model.calls), len(runtime.provider.requests))


def test_retry_current_partial_reference_uses_new_run_but_not_new_point_times(runtime):
    first = partial(runtime)
    original_day = deepcopy(task(runtime, first.conversation_id)['itinerary']['journey']['days'][0])
    runtime.provider.route_failure = True
    second = resume(runtime, first)
    runtime.provider.route_failure = False
    third = runtime.agent.chat_enhanced('synthetic-a', MESSAGE, conversation_id=first.conversation_id,
        plan_action=action(second), command_id='c'*32)
    assert third.tool_result['itinerary']['coverage']['legs_verified'] == 1
    assert third.personalization_info['road_continuation']['base_ref'] == action(second)['reference']
    day = task(runtime, first.conversation_id)['itinerary']['journey']['days'][0]
    assert day['places'] == original_day['places'] and day['observed_at'] == original_day['observed_at']
    with sqlite3.connect(runtime.agent._dialogue_store.path) as conn:
        budgets = [json.loads(row[0]) for row in conn.execute('SELECT budget_json FROM agent_runs ORDER BY rowid')]
    assert budgets[0]['model_calls'] == 1 and all(value['model_calls'] == 0 for value in budgets[1:])
    assert len({first.personalization_info['run']['run_id'],second.personalization_info['run']['run_id'],
                third.personalization_info['run']['run_id']}) == 3


@pytest.mark.parametrize('mutation',['missing_point','candidate','unresolved','legacy','proposal_error','signature','all_complete'])
def test_ineligible_frozen_models_fail_before_any_route_query(runtime, monkeypatch, mutation):
    import agent.travel.road_continuation as continuation
    from agent.travel import journey
    first = partial(runtime)
    model = task(runtime, first.conversation_id)['itinerary']
    if mutation == 'missing_point': model['journey']['days'][0]['places'].pop()
    elif mutation == 'candidate': model['journey']['days'][0]['places'][0]['selection_status'] = 'assistant_proposed_candidate'
    elif mutation == 'unresolved': model['journey']['days'][0]['unresolved_places'] = [{'place_index':1,'status':'unmatched'}]
    elif mutation == 'legacy': model['journey']['proposal_format'] = 'legacy'
    elif mutation == 'proposal_error': model['proposal_error'] = 'invalid'
    elif mutation == 'signature': model['journey']['days'][0]['signature'] = 'private-synthetic'
    else:
        # A complete existing plan has no eligible missing-road request.
        complete = runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True)
        model = task(runtime, complete.conversation_id)['itinerary']
    monkeypatch.setattr(journey,'_route',lambda *args,**kwargs:pytest.fail('ineligible model requested route'))
    with pytest.raises(continuation.RoadContinuationRejected): continuation.continue_journey(model)


def test_three_points_copy_verified_first_road_and_query_only_second(runtime, monkeypatch):
    from agent.travel import journey
    original_model = runtime.model.chat
    def three(*args, **kwargs):
        response = original_model(*args, **kwargs)
        value = json.loads(response.content)
        value['days'][0]['stops'].append({'name':'灵隐寺'})
        response.content = json.dumps(value, ensure_ascii=False)
        return response
    monkeypatch.setattr(runtime.model,'chat',three)
    original_provider = runtime.provider.open
    def selectively_fail(request, **kwargs):
        runtime.provider.route_failure = 'origin=120.16' in request.full_url
        return original_provider(request, **kwargs)
    monkeypatch.setattr(journey,'urlopen',selectively_fail)
    first = runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='a'*32)
    before = task(runtime, first.conversation_id)
    day = before['itinerary']['journey']['days'][0]
    assert [road['status'] for road in day['legs']] == ['verified','unavailable']
    runtime.provider.route_failure = False
    monkeypatch.setattr(journey,'urlopen',original_provider)
    counts = len(runtime.model.calls), len(runtime.provider.requests)
    second = resume(runtime, first)
    after = task(runtime, first.conversation_id)['itinerary']['journey']['days'][0]
    assert after['legs'][0] == day['legs'][0] and after['places'] == day['places']
    assert after['observed_at'] == day['observed_at'] and after['legs'][1]['status'] == 'verified'
    requested = runtime.provider.requests[counts[1]:]
    assert requested and all(query.get('origin') == '120.16,30.26' and query.get('destination') == '120.1,30.24' for path,query in requested)
    assert len(runtime.model.calls) == counts[0]
    assert second.personalization_info['road_continuation']['reused_legs'] == 1
    with sqlite3.connect(runtime.agent._dialogue_store.path) as conn:
        kinds = conn.execute('SELECT kind,position FROM agent_run_observations WHERE run_id=?',
            (second.personalization_info['run']['run_id'],)).fetchall()
    assert kinds == [('leg',2)]


def test_concurrent_state_revision_refuses_final_without_erasing_source(runtime, monkeypatch):
    from agent.travel import journey
    from agent.routing.state_version import StateConflict
    first = partial(runtime)
    store = runtime.agent._dialogue_store
    old = task(runtime, first.conversation_id)['itinerary']['journey']
    original = runtime.provider.open
    fired = []
    def racing(*args, **kwargs):
        value = original(*args, **kwargs)
        if not fired:
            fired.append(True)
            state = store.load('synthetic-a', first.conversation_id)
            state['synthetic_concurrent_change'] = True
            store.save('synthetic-a', first.conversation_id, state)
        return value
    monkeypatch.setattr(journey,'urlopen',racing)
    with pytest.raises(StateConflict): resume(runtime, first)
    assert task(runtime, first.conversation_id)['itinerary']['journey'] == old
    with sqlite3.connect(store.path) as conn:
        assert conn.execute('SELECT count(*) FROM agent_public_plan_snapshots').fetchone()[0] == 1
        assert conn.execute('SELECT status FROM agent_runs ORDER BY rowid DESC LIMIT 1').fetchone()[0] == 'conflicted'


def test_real_local_http_dispatch_and_real_account_sessions_keep_owner_gate(runtime, monkeypatch):
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from auth.account_manager import AccountManager
    from server import app
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    import llm.user_keys
    import utils.geolocate
    import server.chat_jobs as jobs_module
    jobs = jobs_module.ChatJobStore(max_running=1)
    monkeypatch.setattr(jobs_module,'get_chat_job_store',lambda:jobs)
    first = partial(runtime)
    monkeypatch.setenv('REGISTRATION_OPEN','true'); monkeypatch.delenv('INVITE_CODE',raising=False)
    manager = AccountManager(); tokens = {}
    for name, uid in (('synthetic_roads_a','synthetic-a'),('synthetic_roads_b','synthetic-b')):
        registered = manager.register(name,'synthetic-pass-123'); assert registered['success']
        assert manager.link_user_profile(registered['account_id'],uid)
        tokens[uid] = manager.login(name,'synthetic-pass-123')['session_id']
    monkeypatch.setattr(llm.user_keys,'has_key',lambda *args:True)
    monkeypatch.setattr(utils.geolocate,'best_location',lambda **kwargs:pytest.fail('road action requested location'))
    registry = RouterRegistry(); register_chat_routes(registry)
    monkeypatch.setattr(app,'get_registry',lambda:registry)
    monkeypatch.setenv('AUTH_ENABLED','true'); monkeypatch.setenv('PUBLIC_GATEWAY','true')
    monkeypatch.setenv('PUBLIC_CHAT_TRANSPORT','polling'); monkeypatch.setenv('RATE_LIMIT_ENABLED','false')
    def local_connect(sock, address):
        assert address[0] == '127.0.0.1'
        return _SOCKET_CONNECT(sock,address)
    monkeypatch.setattr(socket.socket,'connect',local_connect)
    monkeypatch.setattr(socket,'create_connection',_CREATE_CONNECTION)
    class Handler(app.create_handler()):
        _auth_account_mgr = manager
        @property
        def agent(self):return runtime.agent
        def log_message(self,*args):pass
    server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread = threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    data = {'message':MESSAGE,'conversation_id':first.conversation_id,'plan_action':action(first),
            'command_id':'b'*32,'user_id':'synthetic-a'}
    def request(token=None, path='/api/chat/jobs', method='POST'):
        conn = HTTPConnection('127.0.0.1',server.server_port,timeout=8)
        try:
            headers = {'Content-Type':'application/json'}
            if token:headers['Authorization'] = 'Bearer '+token
            conn.request(method,path,body=json.dumps(data) if method=='POST' else None,headers=headers)
            response = conn.getresponse()
            return response.status,json.loads(response.read())
        finally:conn.close()
    try:
        counts = len(runtime.model.calls),len(runtime.provider.requests)
        assert request()[0] == 401 and request('synthetic-invalid')[0] == 401
        assert request(tokens['synthetic-b'])[0] == 403
        assert counts == (len(runtime.model.calls),len(runtime.provider.requests))
        status,submitted = request(tokens['synthetic-a'])
        assert status == 202
        poll_path = '/api/chat/jobs/'+submitted['job_id']
        assert request(tokens['synthetic-b'],poll_path,'GET')[0] == 404
        def wait_result(path):
            deadline = time.monotonic()+8
            while True:
                status,polled = request(tokens['synthetic-a'],path,'GET')
                assert status == 200
                if polled['status'] != 'running':break
                assert time.monotonic() < deadline; time.sleep(.01)
            assert polled['status'] == 'done'
            return polled['result']
        result = wait_result(poll_path)
        assert result['tool_result']['itinerary']['coverage']['legs_verified'] == 1
        assert result['personalization']['road_continuation']['base_ref'] == action(first)['reference']
        counts = len(runtime.model.calls),len(runtime.provider.requests)
        replay_status,resubmitted = request(tokens['synthetic-a'])
        assert replay_status == 202
        replay = wait_result('/api/chat/jobs/'+resubmitted['job_id'])
        assert replay['personalization']['command']['replayed'] is True
        assert replay['personalization']['public_plan_ref'] == result['personalization']['public_plan_ref']
        assert counts == (len(runtime.model.calls),len(runtime.provider.requests))
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=3)
        jobs.shutdown(wait=True)
