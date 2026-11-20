"""Version-bound task acceptance. This is not a semantic-quality or live-service score."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat


class EvidenceInvalid(ValueError):
    pass


def _invalid():
    raise EvidenceInvalid('invalid_stage_evidence')


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def _file(path):
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        _invalid()


def source_binding(root, specification):
    """Only source/config/public KB bytes. Never inspect .env, data or logs."""
    from evaluation.runtime_binding import runtime_digest, RuntimeBindingInvalid
    try:
        runtime = runtime_digest()
    except RuntimeBindingInvalid:
        _invalid()
    root = Path(root).resolve()
    prompt_files = ('src/agent/core.py', 'src/agent/response.py', 'src/agent/travel/handler.py',
                    'src/agent/energy/handler.py')
    harness_files = ('tests/test_agent_stage_tasks_loop11.py', 'tests/test_itinerary_map_entry_20261029.py',
                     'scripts/eval_agent_stage.py', 'pytest.ini', 'tests/conftest.py')
    def source_path(path, kind=None):
        try:
            if (path.resolve() != path
                    or kind == 'file' and not path.is_file()
                    or kind == 'directory' and not path.is_dir()):
                _invalid()
        except (OSError, RuntimeError):
            _invalid()
    # Validate explicit inputs before hashing any source bytes.
    for name in (*prompt_files, *harness_files):
        source_path(root / name, 'file')
    groups = {}
    package_directories = ('skills', 'plugins')
    def source_files(folder):
        # pathlib glob suppresses scan errors; unknown contents must fail closed.
        try:
            with os.scandir(folder) as iterator:
                children = sorted(Path(entry.path) for entry in iterator)
        except OSError:
            _invalid()
        for path in children:
            if path.name.startswith('.') or path.name == '__pycache__':
                continue
            source_path(path)
            try:
                mode = path.lstat().st_mode
            except OSError:
                _invalid()
            if stat.S_ISDIR(mode):
                yield from source_files(path)
            elif stat.S_ISREG(mode) and path.suffix.lower() in (
                    '.py', '.js', '.cjs', '.mjs', '.html', '.css',
                    '.json', '.yaml', '.yml', '.md', '.txt'):
                yield path
    for name in ('src', 'web', 'config', 'knowledge_base', *package_directories):
        folder = root / name
        if name in package_directories:
            try:
                folder.lstat()
            except FileNotFoundError:
                continue
            except OSError:
                _invalid()
        source_path(folder, 'directory')
        entries = {}
        for path in source_files(folder):
            entries[path.relative_to(root).as_posix()] = _file(path)
        if not entries and name not in package_directories: _invalid()
        groups[name] = _digest(entries)
    application = {key: groups[key] for key in ('src', 'web', *package_directories) if key in groups}
    prompts = {name: _file(root / name) for name in prompt_files}
    if 'skills' in groups:
        prompts['skills'] = groups['skills']
    binding = {'schema_version': 2, 'runtime': runtime, 'application': _digest(application),
            'prompts': _digest(prompts),
            'knowledge_base': groups['knowledge_base'], 'configuration': groups['config'],
            'factors': _file(root / 'config/carbon_factors.json'), 'specification': _digest(specification),
            'harness': _digest({name: _file(root / name) for name in harness_files})}
    try:
        if runtime_digest() != runtime:
            _invalid()
    except RuntimeBindingInvalid:
        _invalid()
    return binding


EXECUTION = {'provider': 'controlled_transport', 'model': 'controlled-stage-v1', 'routing': 'rules', 'jev': 'off',
             'retrieval': 'disabled_optional', 'engine': 'core',
             'counter_scope': 'domain_admissions_and_synthetic_provider_requests'}
_OUTCOMES = {'complete', 'partial', 'cancelled', 'conflicted'}
_ENGINES = {'core', 'core_json_sse_jobs'}
_PENDING = [
    'live_provider_json_conformance_requires_new_payload_budget',
    'independent_task_quality_review',
    'profile_wiki_jev_comparisons_require_reviewed_protocol',
    'loop9_auth_browser_timeout_root_cause_unresolved',
    'optional_graph_react_engines_not_validated_by_this_run',
    'retrieval_enabled_normal_startup_not_exercised',
]


def validate_specification(value):
    if (not isinstance(value, dict) or set(value) != {'schema_version', 'scope', 'label_status', 'cases'}
            or type(value['schema_version']) is not int or value['schema_version'] != 1
            or value['scope'] != 'foundation_contracts'
            or value['label_status'] != 'developer_synthetic_contract_not_independent_review'
            or not isinstance(value['cases'], list) or not 1 <= len(value['cases']) <= 32): _invalid()
    known = {}
    for case in value['cases']:
        if (not isinstance(case, dict) or set(case) != {'case_id', 'engine', 'outcome', 'checks'}
                or not isinstance(case['case_id'], str) or re.fullmatch(r'[a-z_]{1,64}', case['case_id']) is None
                or case['case_id'] in known or not isinstance(case['engine'], str) or case['engine'] not in _ENGINES
                or not isinstance(case['outcome'], str) or case['outcome'] not in _OUTCOMES
                or not isinstance(case['checks'], list) or not 1 <= len(case['checks']) <= 20
                or any(not isinstance(key, str) or re.fullmatch(r'[a-z_]{1,64}', key) is None for key in case['checks'])
                or len(set(case['checks'])) != len(case['checks'])): _invalid()
        known[case['case_id']] = case
    return known


def evaluate(specification, evidence, binding):
    cases = validate_specification(specification)
    def valid_binding(value):
        return (isinstance(value, dict)
            and set(value) == {'schema_version', 'runtime', 'application', 'prompts', 'knowledge_base', 'configuration', 'factors', 'specification', 'harness'}
            and type(value['schema_version']) is int and value['schema_version'] == 2
            and all(isinstance(item, str) and re.fullmatch('[0-9a-f]{64}', item) for key, item in value.items() if key != 'schema_version'))
    if (not isinstance(evidence, dict) or set(evidence) != {'schema_version', 'binding', 'execution', 'observations'}
            or type(evidence['schema_version']) is not int or evidence['schema_version'] != 1
            or not valid_binding(binding) or not valid_binding(evidence['binding'])
            or evidence['binding'] != binding or evidence['execution'] != EXECUTION
            or not isinstance(evidence['observations'], list) or len(evidence['observations']) > len(cases)):
        _invalid()
    results, metrics = {}, {'duration_ms': 0, 'model_admissions': 0, 'tool_admissions': 0, 'provider_requests': 0}
    for observation in evidence['observations']:
        if (not isinstance(observation, dict) or set(observation) != {'case_id', 'engine', 'normal_schema', 'outcome', 'checks', 'metrics'}): _invalid()
        key = observation['case_id']
        if not isinstance(key, str) or key not in cases or key in results: _invalid()
        expected = cases[key]
        checks, counts = observation['checks'], observation['metrics']
        if (observation['engine'] != expected['engine'] or type(observation['normal_schema']) is not bool
                or not isinstance(observation['outcome'], str) or observation['outcome'] not in _OUTCOMES or not isinstance(checks, dict)
                or set(checks) != set(expected['checks']) or any(type(value) is not bool for value in checks.values())
                or not isinstance(counts, dict) or set(counts) != set(metrics)): _invalid()
        for name, value in counts.items():
            if name == 'duration_ms':
                if type(value) not in (int, float) or value < 0: _invalid()
                try:
                    if not math.isfinite(value): _invalid()
                except OverflowError:
                    _invalid()
            elif type(value) is not int or not 0 <= value <= 10000: _invalid()
            metrics[name] += value
            if name == 'duration_ms' and not math.isfinite(metrics[name]): _invalid()
        failed = [name for name, satisfied in checks.items() if not satisfied]
        if not observation['normal_schema']: failed.append('normal_schema')
        if observation['outcome'] != expected['outcome']: failed.append('outcome')
        results[key] = {'case_id': key, 'passed': not failed, 'failed_checks': failed,
                        'outcome': observation['outcome'], 'metrics': dict(counts)}
    missing = sorted(set(cases) - set(results))
    satisfied = sum(value['passed'] for value in results.values())
    return {'schema_version': 1, 'scope': specification['scope'], 'label_status': specification['label_status'],
            'binding': dict(binding), 'execution': dict(EXECUTION),
            'contract_passed': not missing and satisfied == len(cases),
            'release_eligible': False, 'release_gate': 'not_evaluated_by_foundation_contract_gate',
            'pending_release_evidence': list(_PENDING), 'missing_cases': missing,
            'cases': [results[key] for key in sorted(results)],
            'metrics': {'required_cases': len(cases), 'observed_cases': len(results), 'satisfied_cases': satisfied,
                        'contract_fraction': satisfied / len(cases), **metrics},
            'interpretation': 'Developer synthetic task contracts only; not independent quality, real-service success, causal savings or all-provider cost.'}
