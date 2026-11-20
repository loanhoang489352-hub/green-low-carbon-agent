"""Skill and plugin changes invalidate the same normal acceptance entry point."""
from copy import deepcopy
from pathlib import Path
from importlib import metadata
import json
import os
import subprocess
import sys

import pytest

from evaluation.agent_stage import EvidenceInvalid, evaluate, source_binding
from tests.test_stage_runtime_binding_loop42 import REAL_DISTRIBUTIONS, SPEC, bundle


FILES = ['skills/demo/SKILL.md', 'skills/demo/skill.json', 'skills/demo/skill.py',
         'skills/demo/references/method.md', 'skills/demo/assets/report.js',
         'skills/demo/scripts/build.cjs', 'skills/demo/scripts/module.mjs',
         'skills/demo/references/notes.txt', 'plugins/tool.py']


@pytest.mark.parametrize('name', FILES)
@pytest.mark.parametrize('operation', ['add', 'change', 'remove'])
def test_package_change_rejects_previous_evidence(bundle, name, operation):
    root, evidence = bundle
    file = root / name
    file.parent.mkdir(parents=True, exist_ok=True)
    if operation != 'add':
        file.write_text('original synthetic package', encoding='utf-8')
    evidence['binding'] = source_binding(root, SPEC)
    if operation == 'remove':
        file.unlink()
    else:
        file.write_text('changed synthetic package', encoding='utf-8')
    updated = source_binding(root, SPEC)
    with pytest.raises(EvidenceInvalid):
        evaluate(SPEC, evidence, updated)
    current = deepcopy(evidence)
    current['binding'] = updated
    assert evaluate(SPEC, current, updated)['contract_passed'] is True
    assert evaluate(SPEC, current, updated)['release_eligible'] is False


def test_package_source_is_hashed_without_execution(bundle):
    root, evidence = bundle
    old_keys = set(evidence['binding'])
    for name in FILES:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("raise AssertionError('synthetic package must not execute')", encoding='utf-8')
    evidence['binding'] = source_binding(root, SPEC)
    assert source_binding(root, SPEC) == evidence['binding']
    assert evaluate(SPEC, evidence, source_binding(root, SPEC))['contract_passed']
    assert set(evidence['binding']) == old_keys
    assert evidence['binding']['schema_version'] == 2


def test_hidden_and_cached_files_are_not_read(bundle, monkeypatch):
    root, evidence = bundle
    for directory in ('skills', 'plugins'):
        (root / directory).mkdir()
    expected = source_binding(root, SPEC)
    excluded = ['skills/.env', 'skills/demo/.env.json', 'plugins/__pycache__/cache.py',
                'skills/.private/secret.md']
    for name in excluded:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('synthetic private sentinel', encoding='utf-8')
    read = Path.read_bytes

    def guarded(path):
        assert path not in [root / name for name in excluded]
        return read(path)

    monkeypatch.setattr(Path, 'read_bytes', guarded)
    assert source_binding(root, SPEC) == expected


@pytest.mark.parametrize('name', ['skills', 'skills/demo', 'skills/demo/references',
                                  'skills/demo/SKILL.md', 'plugins', 'plugins/tool.py'])
def test_redirected_visible_package_paths_fail_closed(bundle, monkeypatch, name):
    root, evidence = bundle
    file = root / ('plugins/tool.py' if name.startswith('plugins') else 'skills/demo/references/method.md')
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text('synthetic source', encoding='utf-8')
    (root / 'skills/demo/SKILL.md').parent.mkdir(parents=True, exist_ok=True)
    (root / 'skills/demo/SKILL.md').write_text('synthetic source', encoding='utf-8')
    resolve = Path.resolve

    def redirected(path, *args, **kwargs):
        # Simulate a filesystem redirect deterministically without OS link privilege.
        if path == root / name:
            return root.parent / 'synthetic-outside'
        return resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'resolve', redirected)
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        source_binding(root, SPEC)


def test_missing_optional_package_directories_remain_supported(bundle):
    root, evidence = bundle
    assert not (root / 'skills').exists() and not (root / 'plugins').exists()
    assert evaluate(SPEC, evidence, source_binding(root, SPEC))['contract_passed']


@pytest.mark.parametrize('changed', [False, True])
def test_cli_accepts_current_and_rejects_changed_package(bundle, monkeypatch, changed):
    root, evidence = bundle
    monkeypatch.setattr(metadata, 'distributions', REAL_DISTRIBUTIONS)
    package = root / 'skills/demo/SKILL.md'
    package.parent.mkdir(parents=True)
    package.write_text('original synthetic skill', encoding='utf-8')
    evidence['binding'] = source_binding(root, SPEC)
    spec, observations, report = [root / name for name in ('spec.json', 'evidence.json', 'report.json')]
    spec.write_text(json.dumps(SPEC), encoding='utf-8')
    observations.write_text(json.dumps(evidence), encoding='utf-8')
    if changed:
        package.write_text('modified synthetic skill', encoding='utf-8')
    result = subprocess.run([
        sys.executable, str(Path(__file__).resolve().parents[1] / 'scripts/eval_agent_stage.py'),
        '--root', str(root), '--specification', str(spec), '--observations', str(observations),
        '--report', str(report)], capture_output=True, text=True, timeout=30)
    assert result.returncode == (2 if changed else 0), result.stdout + result.stderr
    value = json.loads(report.read_text(encoding='utf-8'))
    assert value['contract_passed'] is (not changed)
    assert value['release_eligible'] is False


@pytest.mark.parametrize('name', ['skills', 'plugins'])
def test_package_directory_replaced_with_file_rejected(bundle, name):
    root, _ = bundle
    (root / name).write_text('bad package directory', encoding='utf-8')
    with pytest.raises(EvidenceInvalid):
        source_binding(root, SPEC)


@pytest.mark.parametrize('name', ['skills/demo/SKILL.md', 'plugins/tool.py'])
def test_unreadable_package_file_does_not_produce_binding(bundle, monkeypatch, name):
    root, _ = bundle
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('synthetic file', encoding='utf-8')
    original = Path.read_bytes

    def unreadable(path):
        if path == target:
            raise PermissionError('synthetic read denied')
        return original(path)

    monkeypatch.setattr(Path, 'read_bytes', unreadable)
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        source_binding(root, SPEC)


@pytest.mark.parametrize('name', ['skills', 'plugins'])
@pytest.mark.parametrize('operation', ['add', 'remove'])
def test_empty_package_directory_presence_is_bound(bundle, name, operation):
    root, evidence = bundle
    folder = root / name
    if operation == 'remove':
        folder.mkdir()
    evidence['binding'] = source_binding(root, SPEC)
    if operation == 'add':
        folder.mkdir()
    else:
        folder.rmdir()
    updated = source_binding(root, SPEC)
    with pytest.raises(EvidenceInvalid):
        evaluate(SPEC, evidence, updated)
    evidence['binding'] = updated
    assert evaluate(SPEC, evidence, updated)['contract_passed']


@pytest.mark.parametrize('name', ['skills', 'plugins'])
def test_optional_directory_stat_error_is_not_absence(bundle, monkeypatch, name):
    root, _ = bundle
    original = Path.lstat

    def unavailable(path, *args, **kwargs):
        if path == root / name:
            raise PermissionError('synthetic directory denied')
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'lstat', unavailable)
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        source_binding(root, SPEC)


@pytest.mark.parametrize('name', ['src', 'skills', 'skills/demo', 'plugins'])
@pytest.mark.parametrize('fault', ['open', 'iteration'])
def test_directory_scan_error_is_not_empty(bundle, monkeypatch, name, fault):
    root, _ = bundle
    target = root / name
    target.mkdir(parents=True, exist_ok=True)
    (target / 'unreadable.py').write_text('synthetic payload', encoding='utf-8')
    original = os.scandir

    class BrokenScan:
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False
        def __iter__(self):
            raise PermissionError('synthetic scan failed midstream')

    def unavailable(path):
        if Path(path) == target:
            if fault == 'iteration':
                return BrokenScan()
            raise PermissionError('synthetic scan denied')
        return original(path)

    monkeypatch.setattr(os, 'scandir', unavailable)
    with pytest.raises(EvidenceInvalid, match='^invalid_stage_evidence$'):
        source_binding(root, SPEC)
