"""Fail closed on stale, incomplete or malformed acceptance evidence."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from evaluation.agent_stage import EXECUTION, EvidenceInvalid, evaluate, source_binding

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT / 'tests/eval/agent_stage_cases_v1.json').read_text(encoding='utf-8'))


@pytest.fixture
def bundle(tmp_path):
    for name in ('src/agent/core.py', 'src/agent/response.py', 'src/agent/travel/handler.py', 'src/agent/energy/handler.py',
            'web/index.html', 'config/carbon_factors.json', 'knowledge_base/sample.md',
            'tests/test_agent_stage_tasks_loop11.py', 'tests/test_itinerary_map_entry_20261029.py', 'scripts/eval_agent_stage.py',
            'pytest.ini', 'tests/conftest.py'):
        file = tmp_path / name; file.parent.mkdir(parents=True, exist_ok=True); file.write_text('fixture-source', encoding='utf-8')
    binding = source_binding(tmp_path, SPEC)
    observations = [{'case_id': value['case_id'], 'engine': value['engine'], 'normal_schema': True,
        'outcome': value['outcome'], 'checks': dict.fromkeys(value['checks'], True),
        'metrics': {'duration_ms': 1.5, 'model_admissions': 1, 'tool_admissions': 1, 'provider_requests': 2}}
        for value in SPEC['cases']]
    return tmp_path, {'schema_version': 1, 'binding': binding, 'execution': dict(EXECUTION), 'observations': observations}


def test_pass_is_explicitly_scoped_and_never_implies_deploy_or_user_benefit(bundle):
    root, evidence = bundle
    report = evaluate(SPEC, evidence, source_binding(root, SPEC))
    assert report['contract_passed'] and report['metrics']['satisfied_cases'] == 8
    assert report['release_eligible'] is False
    assert 'live_provider_json_conformance_requires_new_payload_budget' in report['pending_release_evidence']
    assert report['label_status'] == 'developer_synthetic_contract_not_independent_review'


@pytest.mark.parametrize('failure', ['missing_case', 'failed_check', 'wrong_outcome', 'nonstandard_schema'])
def test_incomplete_or_failed_task_blocks_contract(bundle, failure):
    root, evidence = bundle
    if failure == 'missing_case': evidence['observations'].pop()
    elif failure == 'failed_check': evidence['observations'][0]['checks']['same_task'] = False
    elif failure == 'wrong_outcome': evidence['observations'][0]['outcome'] = 'partial'
    else: evidence['observations'][0]['normal_schema'] = False
    report = evaluate(SPEC, evidence, source_binding(root, SPEC))
    assert report['contract_passed'] is False and report['metrics']['satisfied_cases'] == 7


@pytest.mark.parametrize('fault', ['duplicate', 'unknown', 'extra', 'missing_check', 'numeric_check',
    'nan_time', 'negative_time', 'boolean_count', 'negative_count', 'wrong_engine', 'wrong_execution',
    'boolean_version', 'binding_boolean_version', 'binding_extra', 'list_outcome', 'oversize_integer_time'])
def test_malformed_or_sensitive_payload_is_rejected_not_echoed(bundle, fault):
    root, evidence = bundle
    observation = evidence['observations'][0]
    if fault == 'duplicate': evidence['observations'][1] = deepcopy(observation)
    elif fault == 'unknown': observation['case_id'] = 'unknown_case'
    elif fault == 'extra': observation['api_key'] = 'private-synthetic-secret'
    elif fault == 'missing_check': observation['checks'].pop('same_task')
    elif fault == 'numeric_check': observation['checks']['same_task'] = 1
    elif fault == 'nan_time': observation['metrics']['duration_ms'] = float('nan')
    elif fault == 'negative_time': observation['metrics']['duration_ms'] = -1
    elif fault == 'boolean_count': observation['metrics']['model_admissions'] = True
    elif fault == 'negative_count': observation['metrics']['tool_admissions'] = -1
    elif fault == 'wrong_engine': observation['engine'] = 'invented-engine'
    elif fault == 'wrong_execution': evidence['execution']['jev'] = 'on'
    elif fault == 'boolean_version': evidence['schema_version'] = True
    elif fault == 'binding_boolean_version': evidence['binding']['schema_version'] = True
    elif fault == 'binding_extra': evidence['binding']['token'] = 'private-synthetic-secret'
    elif fault == 'list_outcome': observation['outcome'] = []
    elif fault == 'oversize_integer_time': observation['metrics']['duration_ms'] = 10 ** 400
    with pytest.raises(EvidenceInvalid) as error: evaluate(SPEC, evidence, source_binding(root, SPEC))
    assert str(error.value) == 'invalid_stage_evidence'


@pytest.mark.parametrize('name', ['src/agent/core.py', 'src/agent/energy/handler.py', 'web/new-resource.js', 'config/carbon_factors.json',
                                'config/settings.yaml', 'knowledge_base/sample.md'])
def test_source_content_or_added_files_invalidate_old_observations(bundle, name):
    root, evidence = bundle
    file = root / name; file.write_text('changed-source', encoding='utf-8')
    with pytest.raises(EvidenceInvalid): evaluate(SPEC, evidence, source_binding(root, SPEC))


def test_data_env_and_logs_are_not_read_or_leaked_by_binding(bundle):
    root, evidence = bundle
    (root / '.env').write_text('PRIVATE_KEY=private-synthetic-secret')
    for folder in ('data', 'logs'):
        path = root / folder; path.mkdir(); (path / 'private.json').write_text('private-synthetic-user')
    assert source_binding(root, SPEC) == evidence['binding']
    assert 'private-synthetic' not in json.dumps(evaluate(SPEC, evidence, evidence['binding']))


def test_cli_reports_pass_failure_and_stale_binding_without_agent_import(bundle):
    root, evidence = bundle
    spec = root / 'spec.json'; spec.write_text(json.dumps(SPEC), encoding='utf-8')
    observed = root / 'observed.json'; report = root / 'report.json'
    command = [sys.executable, str(ROOT / 'scripts/eval_agent_stage.py'), '--root', str(root),
               '--specification', str(spec), '--observations', str(observed), '--report', str(report)]
    for wanted in (0, 1, 2):
        observed.write_text(json.dumps(evidence), encoding='utf-8')
        if wanted == 1:
            evidence['observations'][0]['checks']['same_task'] = False
            observed.write_text(json.dumps(evidence), encoding='utf-8')
        if wanted == 2: (root / 'web/index.html').write_text('changed')
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        assert result.returncode == wanted, result.stderr
        output = json.loads(result.stdout)
        assert output['release_eligible'] is False
        assert output['contract_passed'] is (wanted == 0)
        assert json.loads(report.read_text(encoding='utf-8'))['contract_passed'] is (wanted == 0)
    code = '''import sys,runpy,importlib.abc
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,name,*args):
  if name.split('.')[0] in ('agent','llm','main','rag'): raise AssertionError('CLI imported runtime')
sys.meta_path.insert(0,Guard())
sys.argv=['eval_agent_stage.py',*sys.argv[2:]]
runpy.run_path(PATH,run_name='__main__')
'''.replace('PATH', repr(str(ROOT / 'scripts/eval_agent_stage.py')))
    probe = subprocess.run([sys.executable, '-c', code, 'unused', *command[2:]], capture_output=True, text=True, timeout=15,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
    assert probe.returncode == 2 and 'INVALID_STAGE_EVIDENCE' in probe.stdout, probe.stderr
