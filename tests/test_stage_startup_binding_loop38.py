"""Synthetic acceptance metadata; config bytes are hashed, never executed."""
from copy import deepcopy
import json
from pathlib import Path
import socket
import sqlite3

import pytest

from evaluation.agent_stage import EXECUTION, EvidenceInvalid, evaluate, source_binding

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT/'tests/eval/agent_stage_cases_v1.json').read_text(encoding='utf-8'))


@pytest.fixture(autouse=True)
def no_runtime_io(monkeypatch):
    def deny(*args, **kwargs): pytest.fail('metadata validation attempted database or network access')
    monkeypatch.setattr(socket.socket, 'connect', deny)
    monkeypatch.setattr(socket, 'create_connection', deny)
    monkeypatch.setattr(sqlite3, 'connect', deny)


@pytest.fixture
def bundle(tmp_path):
    files = ('src/agent/core.py', 'src/agent/response.py', 'src/agent/travel/handler.py',
        'src/agent/energy/handler.py', 'web/index.html', 'config/carbon_factors.json',
        'knowledge_base/sample.md', 'tests/test_agent_stage_tasks_loop11.py',
        'tests/test_itinerary_map_entry_20261029.py', 'scripts/eval_agent_stage.py',
        'pytest.ini', 'tests/conftest.py')
    for name in files:
        file = tmp_path/name; file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('# synthetic fixed source\n', encoding='utf-8')
    (tmp_path/'pytest.ini').write_text('[pytest]\ntestpaths = tests\n', encoding='utf-8')
    (tmp_path/'tests/conftest.py').write_text("raise AssertionError('configuration was executed')\n", encoding='utf-8')
    binding = source_binding(tmp_path, SPEC)
    observations = [{'case_id': value['case_id'], 'engine': value['engine'], 'normal_schema': True,
        'outcome': value['outcome'], 'checks': dict.fromkeys(value['checks'], True),
        'metrics': {'duration_ms': 1, 'model_admissions': 1, 'tool_admissions': 1, 'provider_requests': 2}}
        for value in SPEC['cases']]
    return tmp_path, {'schema_version':1, 'binding':binding, 'execution':dict(EXECUTION), 'observations':observations}


@pytest.mark.parametrize('name', ['pytest.ini', 'tests/conftest.py'])
def test_changed_startup_configuration_invalidates_old_observations(bundle, name):
    root, evidence = bundle
    (root/name).write_text('# changed startup setup\n', encoding='utf-8')
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        evaluate(SPEC, evidence, source_binding(root, SPEC))


@pytest.mark.parametrize('name', ['pytest.ini', 'tests/conftest.py'])
def test_startup_edits_change_harness_only_not_data_or_model_protocol(bundle, name):
    root, evidence = bundle
    (root/name).write_bytes(b'changed startup bytes\xff\n')
    changed = source_binding(root, SPEC)
    assert changed['harness'] != evidence['binding']['harness']
    assert {k:v for k,v in changed.items() if k!='harness'} == {k:v for k,v in evidence['binding'].items() if k!='harness'}
    assert evidence['execution'] == EXECUTION


@pytest.mark.parametrize('name', ['pytest.ini', 'tests/conftest.py'])
def test_missing_startup_config_is_invalid_without_echoing_path(bundle, name):
    root, _ = bundle
    (root/name).unlink()
    with pytest.raises(EvidenceInvalid) as error: source_binding(root, SPEC)
    assert str(error.value) == 'invalid_stage_evidence'


def test_byte_identical_rewrite_keeps_binding_and_scoped_pass(bundle):
    root, evidence = bundle
    for name in ('pytest.ini', 'tests/conftest.py'):
        file=root/name; file.write_bytes(file.read_bytes())
    current=source_binding(root, SPEC)
    assert current==evidence['binding']
    report=evaluate(SPEC, evidence, current)
    assert report['contract_passed'] and report['release_eligible'] is False


def test_configuration_is_not_executed_or_imported(bundle):
    root, evidence = bundle
    # The fixture conftest raises on execution, but ordinary hashing succeeds.
    assert 'configuration was executed' in (root/'tests/conftest.py').read_text(encoding='utf-8')
    assert source_binding(root, SPEC) == evidence['binding']


def test_unrelated_private_and_hidden_files_are_not_opened_or_bound(bundle, monkeypatch):
    root, evidence = bundle
    private = (root/'.env', root/'data/private.json', root/'logs/private.md', root/'tests/unrelated.md', root/'src/.cache/private.json')
    for file in private:
        file.parent.mkdir(parents=True, exist_ok=True); file.write_text('private-synthetic-material', encoding='utf-8')
    original = Path.read_bytes
    def read(file):
        assert file not in private, 'unrelated private material opened'
        return original(file)
    monkeypatch.setattr(Path, 'read_bytes', read)
    assert source_binding(root, SPEC) == evidence['binding']


@pytest.mark.parametrize('name', ['pytest.ini', 'tests/conftest.py', 'tests/test_agent_stage_tasks_loop11.py',
    'src/agent/core.py', 'config', 'web/extra.js'])
def test_resolved_alias_is_rejected_before_reading_private_content(bundle, monkeypatch, name):
    root, _ = bundle
    alias = root/name
    if not alias.exists(): alias.write_text('public source placeholder', encoding='utf-8')
    private = root/'data/private.json'; private.parent.mkdir(); private.write_text('private-synthetic-secret')
    original_resolve, original_read = Path.resolve, Path.read_bytes
    reads = []
    def resolve(file, *args, **kwargs):
        return private if file == alias else original_resolve(file, *args, **kwargs)
    def read(file):
        assert file not in (alias, private), 'aliased content opened'
        reads.append(file); return original_read(file)
    monkeypatch.setattr(Path, 'resolve', resolve)
    monkeypatch.setattr(Path, 'read_bytes', read)
    with pytest.raises(EvidenceInvalid) as error: source_binding(root, SPEC)
    assert str(error.value) == 'invalid_stage_evidence'
    if name in ('pytest.ini','tests/conftest.py','tests/test_agent_stage_tasks_loop11.py','src/agent/core.py'):
        assert not reads, 'explicit input validation must precede all source hashing'


@pytest.mark.parametrize('failure', [OSError, RuntimeError])
def test_resolution_failure_has_fixed_diagnostic(bundle, monkeypatch, failure):
    root, _ = bundle
    original = Path.resolve
    def resolve(file, *args, **kwargs):
        if file == root/'tests/conftest.py': raise failure('private-synthetic-path')
        return original(file, *args, **kwargs)
    monkeypatch.setattr(Path, 'resolve', resolve)
    with pytest.raises(EvidenceInvalid) as error: source_binding(root, SPEC)
    assert str(error.value) == 'invalid_stage_evidence'


@pytest.mark.parametrize('name', ['pytest.ini', 'tests/conftest.py'])
def test_real_cli_rejects_stale_startup_with_no_agent_import_or_transport(bundle, name):
    import os
    import subprocess
    import sys
    root, evidence = bundle
    spec=root/'spec.json'; observed=root/'observed.json'; report=root/'report.json'
    spec.write_text(json.dumps(SPEC), encoding='utf-8'); observed.write_text(json.dumps(evidence), encoding='utf-8')
    code = '''import sys,runpy,importlib.abc,socket,sqlite3
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,name,*args):
  if name.split('.')[0] in ('agent','llm','main','rag'): raise AssertionError('runtime imported')
def deny(*args,**kwargs):raise AssertionError('runtime transport/database used')
socket.socket.connect=deny;socket.create_connection=deny;sqlite3.connect=deny
sys.meta_path.insert(0,Guard())
sys.argv=['eval_agent_stage.py',*sys.argv[1:]]
runpy.run_path(SCRIPT,run_name='__main__')
'''.replace('SCRIPT', repr(str(ROOT/'scripts/eval_agent_stage.py')))
    command=[sys.executable,'-X','utf8','-c',code,'--root',str(root),'--specification',str(spec),
        '--observations',str(observed),'--report',str(report)]
    env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    first=subprocess.run(command, capture_output=True, text=True, timeout=15, env=env)
    assert first.returncode==0, first.stderr
    assert json.loads(first.stdout)['contract_passed'] is True
    (root/name).write_text('# startup changed\n', encoding='utf-8')
    second=subprocess.run(command, capture_output=True, text=True, timeout=15, env=env)
    assert second.returncode==2, second.stderr
    assert json.loads(second.stdout)=={'code':'INVALID_STAGE_EVIDENCE','contract_passed':False,'release_eligible':False}
    assert json.loads(report.read_text(encoding='utf-8'))==json.loads(second.stdout)
