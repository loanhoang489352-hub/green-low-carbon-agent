"""Environment drift invalidates controlled evidence without loading a provider."""
from copy import deepcopy
from importlib import metadata
import json
from pathlib import Path
from types import SimpleNamespace
import os
import sqlite3
import subprocess
import sys

import pytest

from evaluation.agent_stage import EXECUTION, EvidenceInvalid, evaluate, source_binding

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT/'tests/eval/agent_stage_cases_v1.json').read_text(encoding='utf-8'))
REAL_DISTRIBUTIONS = metadata.distributions


class Distribution:
    def __init__(self, name='Example.Package', version='1.2.3'):
        self.metadata = {'Name': name}
        self.version = version


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(metadata, 'distributions', lambda: iter([Distribution()]))
    for name in ('src/agent/core.py', 'src/agent/response.py', 'src/agent/travel/handler.py',
                 'src/agent/energy/handler.py', 'web/index.html', 'config/carbon_factors.json',
                 'knowledge_base/sample.md', 'tests/test_agent_stage_tasks_loop11.py',
                 'tests/test_itinerary_map_entry_20261029.py', 'scripts/eval_agent_stage.py',
                 'pytest.ini', 'tests/conftest.py'):
        file = tmp_path/name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('# synthetic fixed source\n', encoding='utf-8')
    binding = source_binding(tmp_path, SPEC)
    observations = [{'case_id': value['case_id'], 'engine': value['engine'], 'normal_schema': True,
        'outcome': value['outcome'], 'checks': dict.fromkeys(value['checks'], True),
        'metrics': {'duration_ms': 1, 'model_admissions': 1, 'tool_admissions': 1, 'provider_requests': 2}}
        for value in SPEC['cases']]
    return tmp_path, {'schema_version': 1, 'binding': binding, 'execution': dict(EXECUTION), 'observations': observations}


@pytest.mark.parametrize('change', ['distribution', 'sqlite'])
def test_same_source_old_evidence_rejected_after_runtime_drift(bundle, monkeypatch, change):
    root, evidence = bundle
    if change == 'distribution':
        monkeypatch.setattr(metadata, 'distributions', lambda: iter([Distribution(version='1.2.4')]))
    else:
        monkeypatch.setattr(sqlite3, 'sqlite_version', '99.0.0')
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        evaluate(SPEC, evidence, source_binding(root, SPEC))


@pytest.mark.parametrize('field', ['version', 'implementation', 'cache_tag', 'platform', 'pointer_bits'])
def test_interpreter_identity_drift_rejects_old_evidence(bundle, monkeypatch, field):
    from evaluation import runtime_binding as runtime
    root, evidence = bundle
    if field == 'version':
        old = sys.version_info
        monkeypatch.setattr(sys, 'version_info', SimpleNamespace(major=old.major, minor=old.minor,
            micro=old.micro+1, releaselevel=old.releaselevel, serial=old.serial))
    elif field in ('implementation', 'cache_tag'):
        monkeypatch.setattr(sys, 'implementation', SimpleNamespace(
            name='otherpython' if field == 'implementation' else sys.implementation.name,
            cache_tag='other-tag' if field == 'cache_tag' else sys.implementation.cache_tag))
    elif field == 'platform':
        monkeypatch.setattr(sys, 'platform', 'otheros')
    else:
        monkeypatch.setattr(runtime.struct, 'calcsize', lambda _: 4 if sys.maxsize > 2**32 else 8)
    with pytest.raises(EvidenceInvalid):
        evaluate(SPEC, evidence, source_binding(root, SPEC))


def test_distribution_order_and_name_spelling_have_one_identity(bundle, monkeypatch):
    from evaluation.runtime_binding import runtime_snapshot
    root, _ = bundle
    monkeypatch.setattr(metadata, 'distributions', lambda: iter([
        Distribution('Other_Name', '4.0+local'), Distribution('Example.Package', '1.2.3')]))
    first = source_binding(root, SPEC)
    monkeypatch.setattr(metadata, 'distributions', lambda: iter([
        Distribution('example-package', '1.2.3'), Distribution('other.name', '4.0+local')]))
    assert source_binding(root, SPEC) == first
    assert list(runtime_snapshot()['distributions']) == ['example-package', 'other-name']


@pytest.mark.parametrize('second_version', ['1.2.3', '9.0'])
def test_ambiguous_normalized_distribution_is_not_arbitrarily_chosen(bundle, monkeypatch, second_version):
    root, _ = bundle
    monkeypatch.setattr(metadata, 'distributions', lambda: iter([
        Distribution('Example_Package'), Distribution('example-package', second_version)]))
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        source_binding(root, SPEC)


@pytest.mark.parametrize('name,version', [(None, '1'), ('x', None), ('../../private-secret', '1'),
    ('x', 'https://private-secret'), ('x', '1\nprivate-secret'), ('x'*201, '1')])
def test_malformed_metadata_fails_without_disclosing_private_values(bundle, monkeypatch, name, version):
    root, _ = bundle
    monkeypatch.setattr(metadata, 'distributions', lambda: iter([Distribution(name, version)]))
    with pytest.raises(EvidenceInvalid) as error:
        source_binding(root, SPEC)
    assert str(error.value) == 'invalid_stage_evidence'
    assert error.value.__cause__ is None


@pytest.mark.parametrize('fault', ['too_many', 'read_error', 'iteration_error'])
def test_metadata_failure_or_unbounded_inventory_fails_closed(bundle, monkeypatch, fault):
    root, _ = bundle
    def broken():
        yield Distribution()
        raise OSError('private-secret in install location')
    def failure():
        raise PermissionError('private-secret in install location')
    monkeypatch.setattr(metadata, 'distributions',
        (lambda: (Distribution('package'+str(n)) for n in range(4097))) if fault == 'too_many'
        else failure if fault == 'read_error' else broken)
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        source_binding(root, SPEC)


def test_only_public_metadata_fields_are_touched(bundle, monkeypatch):
    from evaluation.runtime_binding import runtime_snapshot
    root, _ = bundle
    class PublicMetadata:
        def __getitem__(self, key):
            assert key == 'Name'
            return 'public-package'
    class PublicDistribution:
        metadata = PublicMetadata()
        version = '1.0'
        def __getattr__(self, key):
            pytest.fail('attempted private distribution field '+key)
    monkeypatch.setattr(metadata, 'distributions', lambda: iter([PublicDistribution()]))
    first = source_binding(root, SPEC)
    monkeypatch.setenv('PRIVATE_SYNTHETIC_TOKEN', 'private-secret')
    monkeypatch.setenv('PATH', 'private-secret')
    assert source_binding(root, SPEC) == first
    snapshot = runtime_snapshot()
    assert set(snapshot) == {'schema_version', 'scope', 'interpreter', 'distributions'}
    assert 'private-secret' not in json.dumps(snapshot)


def test_runtime_change_while_hashing_sources_is_rejected(bundle, monkeypatch):
    from evaluation import agent_stage
    root, _ = bundle
    original = agent_stage._file
    def mutate(path):
        monkeypatch.setattr(metadata, 'distributions', lambda: iter([Distribution(version='2.0')]))
        return original(path)
    monkeypatch.setattr(agent_stage, '_file', mutate)
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        source_binding(root, SPEC)


def test_runtime_change_during_final_prompt_read_is_also_rejected(bundle, monkeypatch):
    from evaluation import agent_stage
    root, source_evidence = bundle
    original = agent_stage._file
    reads = 0
    def change_on_last_read(path):
        nonlocal reads
        if path == root/'src/agent/core.py':
            reads += 1
            if reads == 2:
                monkeypatch.setattr(metadata, 'distributions', lambda: iter([Distribution(version='2.0')]))
        return original(path)
    monkeypatch.setattr(agent_stage, '_file', change_on_last_read)
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        evaluate(SPEC, source_evidence, source_binding(root, SPEC))


@pytest.mark.parametrize('fault', ['legacy', 'missing', 'extra', 'nonhex', 'bool_version'])
def test_legacy_or_malformed_binding_is_not_silently_upgraded(bundle, fault):
    root, evidence = bundle
    value = deepcopy(evidence)
    if fault == 'legacy':
        value['binding']['schema_version'] = 1
        value['binding'].pop('runtime')
    elif fault == 'missing': value['binding'].pop('runtime')
    elif fault == 'extra': value['binding']['install_path'] = 'private-secret'
    elif fault == 'nonhex': value['binding']['runtime'] = 'private-secret'
    else: value['binding']['schema_version'] = True
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        evaluate(SPEC, value, source_binding(root, SPEC))


def test_cli_rejects_stale_runtime_with_fixed_result_and_no_agent_import(bundle, monkeypatch):
    root, evidence = bundle
    monkeypatch.setattr(metadata, 'distributions', REAL_DISTRIBUTIONS)
    evidence['binding'] = source_binding(root, SPEC)
    spec = root/'spec.json'; obs = root/'observations.json'; report = root/'report.json'
    spec.write_text(json.dumps(SPEC), encoding='utf-8')
    obs.write_text(json.dumps(evidence), encoding='utf-8')
    command = [sys.executable, str(ROOT/'scripts/eval_agent_stage.py'), '--root', str(root),
        '--specification', str(spec), '--observations', str(obs), '--report', str(report)]
    valid = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert valid.returncode == 0, valid.stderr
    evidence['binding']['runtime'] = '0'*64
    obs.write_text(json.dumps(evidence), encoding='utf-8')
    invalid = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert invalid.returncode == 2
    assert json.loads(report.read_text()) == {'code': 'INVALID_STAGE_EVIDENCE',
        'contract_passed': False, 'release_eligible': False}
    probe = subprocess.run([sys.executable, '-c',
        'from evaluation.runtime_binding import runtime_snapshot; import sys; runtime_snapshot(); '
        'assert not any(x == "agent" or x.startswith(("agent.", "llm.", "server.")) for x in sys.modules)'],
        env=dict(os.environ, PYTHONPATH=str(ROOT/'src')), capture_output=True, text=True, timeout=30)
    assert probe.returncode == 0, probe.stderr
