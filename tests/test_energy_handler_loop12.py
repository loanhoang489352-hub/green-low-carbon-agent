"""Common household phases over normal isolated stores; provider I/O is controlled."""
from copy import deepcopy
from dataclasses import replace
import json
import io
import logging
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from threading import Event
from types import SimpleNamespace

import pytest

from agent.domain_execution import DomainInvocation, run_domain
from agent.energy.handler import EnergyHandler, EnergyOptions, EnergyPlanInvalid, EnergyPermissionChanged, EnergyServices
from agent.run_context import RunContext, activate_run, current_run
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled, Trace
from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_energy_fast_response import energy_agent

PHASES = ['prepare', 'propose', 'execute', 'validate', 'finalize']
OVERLAY = {'city': '北京', 'family_size': 3, 'appliances': ['空调', '冰箱', '洗衣机'],
           'monthly_electricity_bill': 250, 'uses_gas': False, 'priority': 'comfort'}
MESSAGE = '我家3人住北京，有空调、冰箱和洗衣机，月电费250元，不用燃气，保持舒适优先，给我家庭节能方案'


def handler(agent, **options):
    services = EnergyServices(profile_manager=agent.profile_manager,
        state_store=getattr(agent, '_dialogue_store', None), merge_hints=agent._merge_household_hints,
        trusted_context=agent._trusted_tool_context, load_history=agent._recent_conversation_history,
        context_pack=agent._context_pack_for_turn, response_factory=lambda **kw: SimpleNamespace(**kw),
        logger=logging.getLogger('synthetic.energy-handler'))
    return EnergyHandler(services, EnergyOptions(apply_message_hints=False, profile_overlay=deepcopy(OVERLAY), **options))


def invocation(event=None):
    return DomainInvocation('synthetic-a', 'fixture-chat', '家庭节能方案', trace=Trace(), cancel_event=event)


def plan_count(runtime):
    with sqlite3.connect(runtime.directory / 'households.db') as conn:
        return conn.execute('SELECT count(*) FROM household_plans').fetchone()[0]


def reports(runtime):
    return list((runtime.directory / 'reports').rglob('*.html'))


def test_real_enhanced_entry_records_five_phases_and_same_run(runtime, monkeypatch):
    seen = []
    for name in PHASES:
        method = getattr(EnergyHandler, name)
        def wrap(self, *args, _method=method, _name=name):
            seen.append((_name, current_run().run_id))
            return _method(self, *args)
        monkeypatch.setattr(EnergyHandler, name, wrap)
    result = runtime.agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id='a'*32)
    contract = result.personalization_info['domain_execution']
    assert contract['domain'] == 'energy' and contract['phases'] == PHASES
    assert contract['validation'] == {'status': 'complete', 'scope': 'guarded_household_actions', 'problems': []}
    assert contract['revision'] == {'status': 'not_requested'}
    assert seen == [(name, result.personalization_info['run']['run_id']) for name in PHASES]
    assert plan_count(runtime) == 1 and len(reports(runtime)) == 0


def test_core_compatibility_entry_stays_thin():
    import ast
    root = Path(__file__).resolve().parents[1]
    tree = ast.parse((root/'src/agent/core.py').read_text(encoding='utf-8'))
    cls = next(value for value in tree.body if isinstance(value, ast.ClassDef) and value.name == 'GreenAgent')
    method = next(value for value in cls.body if isinstance(value, ast.FunctionDef) and value.name == '_handle_energy_planning')
    assert method.end_lineno - method.lineno < 40
    assert any(isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == 'run_domain' for value in ast.walk(method))


def test_blocked_plan_is_partial_and_never_creates_fake_plan_or_report(runtime):
    h = handler(runtime.agent)
    h.options = EnergyOptions(apply_message_hints=False)
    context = RunContext('synthetic-a', 'fixture-chat')
    with activate_run(context):
        result = run_domain(h, invocation())
    assert context.status == 'partial'
    assert result.personalization_info['domain_execution']['validation']['status'] == 'partial'
    assert 'energy_plan' not in result.personalization_info
    assert plan_count(runtime) == 0 and not reports(runtime)


@pytest.mark.parametrize('after', ['prepare', 'propose', 'execute', 'validate'])
def test_phase_boundary_cancel_rejects_finalize_without_persisting_new_plan(runtime, monkeypatch, after):
    event, h = Event(), handler(runtime.agent)
    method = getattr(h, after)
    def cancel(*args):
        result = method(*args); event.set(); return result
    monkeypatch.setattr(h, after, cancel)
    context = RunContext('synthetic-a', 'fixture-chat', cancel_event=event)
    with pytest.raises(JobCancelled), activate_run(context): run_domain(h, invocation(event))
    assert context.status == 'cancelled' and plan_count(runtime) == 0 and not reports(runtime)


@pytest.mark.parametrize('corruption', ['title', 'id', 'source', 'duplicate', 'missing'])
def test_post_review_mutation_cannot_reach_plan_or_report_commit(runtime, monkeypatch, corruption):
    h = handler(runtime.agent); execute = h.execute
    def invalid(work):
        work = execute(work)
        if corruption == 'title': work.plan.actions[0].title = 'invented action'
        elif corruption == 'id': work.plan.actions[0].id = 'unknown-id'
        elif corruption == 'source': work.plan.actions[0].source_ref = ''
        elif corruption == 'duplicate': work.plan.actions.append(deepcopy(work.plan.actions[0]))
        elif corruption == 'missing': work.plan.actions.pop()
        return work
    monkeypatch.setattr(h, 'execute', invalid)
    with pytest.raises(EnergyPlanInvalid): run_domain(h, invocation())
    assert plan_count(runtime) == 0 and not reports(runtime)


def test_model_admission_budget_stop_survives_reasoner_fallback(runtime, monkeypatch):
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'true')
    runtime.model.mode = 'energy'
    h = handler(runtime.agent, llm_truly_available=True)
    context = RunContext('synthetic-a', 'fixture-chat', budget=RunBudget(max_model_calls=0))
    with pytest.raises(RuntimeLimit) as error, activate_run(context): run_domain(h, invocation())
    assert error.value.code == 'MODEL_CALL_BUDGET'
    assert context.status == 'failed' and not runtime.model.calls
    assert plan_count(runtime) == 0 and not reports(runtime)


def test_deadline_after_provider_return_does_not_become_a_rule_plan_commit(runtime, monkeypatch):
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'true')
    runtime.model.mode = 'energy'; clock = [0.0]
    context = RunContext('synthetic-a', 'fixture-chat', budget=RunBudget(clock=lambda: clock[0]))
    chat = runtime.model.chat
    def late(*args, **kwargs):
        result = chat(*args, **kwargs); clock[0] = 121; return result
    monkeypatch.setattr(runtime.model, 'chat', late)
    with pytest.raises(RuntimeLimit) as error, activate_run(context):
        run_domain(handler(runtime.agent, llm_truly_available=True), invocation())
    assert error.value.code == 'RUN_DEADLINE' and len(runtime.model.calls) == 1
    assert plan_count(runtime) == 0 and not reports(runtime)


def test_direct_explicit_cancel_after_provider_return_is_checked(runtime, monkeypatch):
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'true')
    runtime.model.mode = 'energy'; event = Event()
    chat = runtime.model.chat
    def stopped(*args, **kwargs):
        result = chat(*args, **kwargs); event.set(); return result
    monkeypatch.setattr(runtime.model, 'chat', stopped)
    with pytest.raises(JobCancelled):
        run_domain(handler(runtime.agent, llm_truly_available=True), invocation(event))
    assert len(runtime.model.calls) == 1 and plan_count(runtime) == 0 and not reports(runtime)


def test_cancel_after_render_keeps_prior_plan_but_does_not_start_report_write(runtime, monkeypatch):
    from agent.html_reporter import HTMLReporter
    event = Event(); render = HTMLReporter.render_energy_plan
    def stopped(*args, **kwargs):
        result = render(*args, **kwargs); event.set(); return result
    monkeypatch.setattr(HTMLReporter, 'render_energy_plan', stopped)
    h = handler(runtime.agent); h.options = replace(h.options, final_report=True)
    with pytest.raises(JobCancelled): run_domain(h, invocation(event))
    assert plan_count(runtime) == 1, 'cancellation does not roll back a previously committed plan'
    assert not reports(runtime)


def test_cancel_after_first_file_does_not_write_the_second_copy(runtime, monkeypatch):
    event = Event(); write = Path.write_text
    def stopped(path, *args, **kwargs):
        result = write(path, *args, **kwargs)
        if 'by-user' in path.parts and path.suffix == '.html': event.set()
        return result
    monkeypatch.setattr(Path, 'write_text', stopped)
    h = handler(runtime.agent); h.options = replace(h.options, final_report=True)
    with pytest.raises(JobCancelled): run_domain(h, invocation(event))
    assert plan_count(runtime) == 1 and len(reports(runtime)) == 1
    assert 'by-user' in reports(runtime)[0].parts


def test_preview_never_creates_report_files_or_persistent_links(energy_agent, monkeypatch, tmp_path):
    from agent.energy import delegation, household_store
    monkeypatch.setattr(delegation, 'get_delegation_level', lambda *a, **kw: 3)
    monkeypatch.setattr(household_store, 'save_profile', lambda *a: pytest.fail('preview wrote facts'))
    monkeypatch.setattr(household_store, 'save_plan_variant', lambda *a, **kw: pytest.fail('preview wrote plan'))
    result = energy_agent._handle_energy_planning('fixture-user', '舒适优先', 'fixture-session', None)
    assert result.personalization_info['plan_commit']['status'] == 'not_requested'
    assert result.personalization_info['html_report_path'] is None and result.personalization_info['html_report_url'] is None
    assert not list((tmp_path/'reports').rglob('*'))
    assert '查看完整方案' not in result.message and result.tool_result['energy']['variants']


def test_permission_revocation_before_finalize_blocks_new_writes(runtime, monkeypatch):
    level, h = [1], handler(runtime.agent)
    h.services = replace(h.services, trusted_context=lambda uid: {'delegation_level': level[0]})
    execute = h.execute
    def revoke(work):
        result = execute(work); level[0] = 3; return result
    monkeypatch.setattr(h, 'execute', revoke)
    with pytest.raises(EnergyPermissionChanged): run_domain(h, invocation())
    assert plan_count(runtime) == 0 and not reports(runtime)


def test_initial_preview_is_not_upgraded_mid_turn(runtime, monkeypatch):
    level, h = [3], handler(runtime.agent)
    h.services = replace(h.services, trusted_context=lambda uid: {'delegation_level': level[0]})
    execute = h.execute
    def upgrade(work):
        result = execute(work); level[0] = 1; return result
    monkeypatch.setattr(h, 'execute', upgrade)
    result = run_domain(h, invocation())
    assert result.personalization_info['plan_commit']['status'] == 'not_requested'
    assert plan_count(runtime) == 0 and not reports(runtime)


def test_empty_original_candidate_pool_keeps_exclusions_and_skips_model(runtime, monkeypatch):
    from agent.energy.policies import APPLIANCE_SAVINGS
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'true')
    h = handler(runtime.agent, llm_truly_available=True)
    h.options = replace(h.options, profile_overlay={**deepcopy(OVERLAY), 'excluded_actions': list(APPLIANCE_SAVINGS)})
    result = run_domain(h, invocation())
    assert result.personalization_info['energy_plan']['actions'] == []
    assert not runtime.model.calls
    assert result.personalization_info['domain_execution']['validation']['status'] == 'partial'
    assert result.personalization_info['domain_execution']['validation']['problems'] == ['no_new_applicable_actions']
    assert '没有通过设备' in result.message


def test_family_json_sse_jobs_use_same_guarded_actions_and_saved_commands(runtime, monkeypatch):
    import server.chat_jobs as jobs_module
    import llm.user_keys
    import utils.geolocate
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    from agent.commands import read_command_status
    runtime.model.mode = 'energy'; monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'true')
    jobs = jobs_module.ChatJobStore(max_running=1)
    monkeypatch.setattr(jobs_module, 'get_chat_job_store', lambda: jobs)
    monkeypatch.setattr(llm.user_keys, 'has_key', lambda *a: True)
    monkeypatch.setattr(utils.geolocate, 'best_location', lambda **kw: SimpleNamespace(to_dict=lambda: {}))
    registry = RouterRegistry(); register_chat_routes(registry)
    selected = []
    try:
        for index, path in enumerate(('/api/chat/enhanced', '/api/chat/stream-trace', '/api/chat/jobs')):
            output = []
            host = SimpleNamespace(current_user={'user_id':'synthetic-a'}, agent=runtime.agent, path=path,
                headers={}, client_address=('127.0.0.1',0), wfile=io.BytesIO(),
                send_response=lambda *a: None, send_header=lambda *a: None, end_headers=lambda: None,
                send_json=lambda value, **kw: output.append(value))
            key = str(index+1)*32
            registry.find('POST',path).handler(host, {'message':MESSAGE,'start_new':True,'command_id':key})
            if index == 0: result = output[-1]
            elif index == 1:
                stream = host.wfile.getvalue().decode('utf-8')
                assert 'event: error' not in stream
                result = json.loads(stream.split('event: done\ndata: ',1)[1].split('\n\n',1)[0])
            else:
                deadline = time.monotonic()+8
                while True:
                    response = jobs.poll('synthetic-a',output[-1]['job_id'])
                    if response['status'] != 'running': break
                    assert time.monotonic()<deadline
                    time.sleep(.01)
                assert response['status']=='done'
                result = response['result']
            info=result['personalization']; view=result['tool_result']['energy']
            ids=[action['id'] for action in info['energy_plan']['actions'][:3]]
            assert ids == [action['id'] for action in info['today_card']['actions']]
            assert ids == [action['id'] for action in view['variants']['recommended']['actions']]
            assert info['plan_commit']['status']=='saved' and info['conversation_commit']['saved']
            assert info['domain_execution']['phases']==PHASES
            assert read_command_status('synthetic-a',key)['status']=='done'
            selected.append(ids)
    finally: jobs.shutdown(wait=True)
    assert selected[0]==selected[1]==selected[2]
    assert len(runtime.model.calls)==3 and plan_count(runtime)==3


def test_optional_review_failure_has_fixed_public_diagnostics(runtime, monkeypatch):
    from agent.context_builder import ContextBuilder
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'true')
    def fail(*args, **kwargs): raise RuntimeError('private-synthetic-secret-and-path')
    monkeypatch.setattr(ContextBuilder, 'build', fail)
    result = run_domain(handler(runtime.agent, llm_truly_available=True), invocation())
    assert result.personalization_info['llm_reasoner'] == {
        'llm_used': False, 'error_code': 'ENERGY_REVIEW_UNAVAILABLE'}
    assert 'private-synthetic' not in json.dumps(result.personalization_info, ensure_ascii=False)
    assert plan_count(runtime) == 1


def test_reused_handler_has_independent_work_and_profile_objects(runtime):
    h = handler(runtime.agent); h.options = EnergyOptions()
    first = h.prepare(DomainInvocation('synthetic-a', 'first', '我家3人住北京，有冰箱，月电费250元'))
    second = h.prepare(DomainInvocation('synthetic-b', 'second', '我家5人住上海，有空调，月电费400元'))
    assert first.profile.family_size == 3 and second.profile.family_size == 5
    assert first is not second and first.profile is not second.profile and first.hints is not second.hints
    second.profile.appliances.append('only-second')
    assert 'only-second' not in first.profile.appliances


def test_handler_import_in_fresh_process_never_loads_core_or_creates_data(tmp_path):
    root = Path(__file__).resolve().parents[1]
    code = '''import sys,importlib.abc
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,name,*args):
  if name in ('agent.core','main'): raise AssertionError('domain imported coordinator')
sys.meta_path.insert(0,Guard())
from agent.energy.handler import EnergyHandler,EnergyServices
assert 'agent.core' not in sys.modules and 'main' not in sys.modules
print('independent-energy-handler')
'''
    child = subprocess.run([sys.executable, '-c', code], cwd=tmp_path, text=True, capture_output=True, timeout=20,
        env=dict(os.environ, PYTHONPATH=str(root/'src'), DATA_DIR=str(tmp_path/'missing'), PYTHONDONTWRITEBYTECODE='1'))
    assert child.returncode == 0, child.stderr
    assert child.stdout.strip() == 'independent-energy-handler' and not list(tmp_path.iterdir())
