"""No app-only stop may use an absent/coerced/stale restart count.

Only isolated files and fake identities; no process, model or network access.
"""
from copy import deepcopy
import importlib.util
from itertools import count
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest


def identity(pid):
    return {'pid': pid, 'created': 'synthetic-' + str(pid), 'exe': 'C:/synthetic/program.exe'}


@pytest.fixture
def control(tmp_path, monkeypatch):
    source = Path(os.environ['LOOP54_CONTROL_PATH']).resolve()
    spec = importlib.util.spec_from_file_location('restart_budget54', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert Path(module.__file__).resolve() == source
    runtime = tmp_path / '.public-run'
    runtime.mkdir()
    for name, value in {'ROOT': tmp_path, 'RUNTIME': runtime, 'STATE': runtime / 'state.json',
        'PREPARED': runtime / 'release.json', 'STOP': runtime / 'stop.json',
        'PROD_ENV': tmp_path / '.env.prod', 'PROD_DATA': tmp_path / 'data-prod',
        'PYTHON': tmp_path / 'python.exe', 'TUNNEL_CONFIG': runtime / 'cloudflared.yml'}.items():
        monkeypatch.setattr(module, name, value)
    return module


def record():
    return {'run_id': 'synthetic-run', 'status': 'running',
            'supervisor': identity(101), 'server': identity(102), 'tunnel': identity(103),
            'public_url': 'https://synthetic.invalid', 'restarts': {'server': 2, 'tunnel': 5}}


def no_actions(control, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('unverified budget reached a live probe or control action')
    for name in ('identity_matches', 'ready', 'port_open', 'spawn', 'stop_owned_app', 'stop_child',
                 'child_environment', 'read_env', 'write_json'):
        monkeypatch.setattr(control, name, forbidden)


def test_missing_counter_is_not_an_unused_budget(control, monkeypatch):
    data = record()
    data['restarts'] = {}
    control.STATE.write_text(json.dumps(data), encoding='utf-8')
    no_actions(control, monkeypatch)
    with pytest.raises(control.PublicStateUnavailable):
        control.restart_app()


def test_boolean_counter_is_not_an_integer_budget(control, monkeypatch):
    data = record()
    data['restarts']['server'] = False
    control.STATE.write_text(json.dumps(data), encoding='utf-8')
    no_actions(control, monkeypatch)
    with pytest.raises(control.PublicStateUnavailable):
        control.restart_app()


@pytest.mark.parametrize('mutation', [
    {}, {'restarts': None}, {'restarts': []}, {'restarts': 'private-budget-value'},
    {'restarts': {}}, {'restarts': {'tunnel': 5}},
    *[{'restarts': {'server': value}} for value in
      (None, True, False, -1, '0', '2', '', 0.0, 2.0, [], {}, float('nan'), float('inf'))],
])
def test_unknown_counter_fails_before_probes_without_writing(control, monkeypatch, mutation):
    data = record()
    if not mutation:
        data.pop('restarts')
    else:
        data.update(mutation)
    raw = json.dumps(data).encode('utf-8')
    control.STATE.write_bytes(raw)
    no_actions(control, monkeypatch)
    with pytest.raises(control.PublicStateUnavailable) as caught:
        control.restart_app()
    assert caught.value.code == 'PUBLIC_STATE_UNAVAILABLE'
    assert 'private-budget-value' not in str(caught.value)
    assert control.STATE.read_bytes() == raw
    assert sorted(p.name for p in control.RUNTIME.iterdir()) == ['state.json']
    assert not control.PROD_DATA.exists() and not control.PROD_ENV.exists()


@pytest.mark.parametrize('server', [0, 1, 2])
def test_verified_count_preserves_original_app_only_restart(control, monkeypatch, server):
    data = record()
    data['restarts']['server'] = server
    control.write_json(control.STATE, data)
    stopped = []
    replacement = identity(202)
    def stop(value):
        stopped.append(deepcopy(value))
        control.write_json(control.STATE, {**data, 'server': replacement, 'status': 'starting'})
    monkeypatch.setattr(control, 'stop_owned_app', stop)
    monkeypatch.setattr(control, 'identity_matches', lambda value: True)
    monkeypatch.setattr(control, 'ready', lambda: True)
    monkeypatch.setattr(control, 'spawn', lambda *a, **kw: pytest.fail('must not spawn'))
    ticks = count()
    monkeypatch.setattr(control, 'time', SimpleNamespace(monotonic=lambda: next(ticks) / 10, sleep=lambda _: None))
    result = control.restart_app(timeout_seconds=1)
    assert stopped == [data['server']]
    assert result['status'] == 'app_restarted' and result['server'] == replacement
    assert result['supervisor'] == data['supervisor'] and result['tunnel'] == data['tunnel']
    assert result['public_url'] == data['public_url'] and not control.STOP.exists()


@pytest.mark.parametrize('server', [3, 4, 10**50])
def test_exhausted_verified_count_keeps_original_three_attempt_limit(control, monkeypatch, server):
    data = record()
    data['restarts']['server'] = server
    control.STATE.write_text(json.dumps(data), encoding='utf-8')
    no_actions(control, monkeypatch)
    with pytest.raises(RuntimeError, match='allowance is exhausted'):
        control.restart_app()


def latest_read(control, monkeypatch, latest):
    initial = record()
    reads = []
    def read(path):
        if path == control.STOP:
            return {}
        assert path == control.STATE
        reads.append(path)
        return deepcopy(initial if len(reads) == 1 else latest)
    monkeypatch.setattr(control, 'read_json', read)
    monkeypatch.setattr(control, 'identity_matches', lambda _: True)
    monkeypatch.setattr(control, 'stop_owned_app', lambda *a: pytest.fail('changed budget must not stop app'))
    monkeypatch.setattr(control, 'spawn', lambda *a, **kw: pytest.fail('must not spawn'))
    return initial


@pytest.mark.parametrize('server', [0, 1, 3, 4])
def test_changed_counter_after_identity_probe_refuses_stop(control, monkeypatch, server):
    latest = record()
    latest['restarts']['server'] = server
    latest_read(control, monkeypatch, latest)
    with pytest.raises(RuntimeError, match='state changed'):
        control.restart_app()


@pytest.mark.parametrize('latest', [
    {**record(), 'restarts': {}}, {**record(), 'restarts': None},
    {**record(), 'restarts': {'server': '2'}}, {**record(), 'restarts': {'server': True}},
])
def test_latest_unknown_counter_does_not_reuse_initial_valid_count(control, monkeypatch, latest):
    latest_read(control, monkeypatch, latest)
    with pytest.raises(control.PublicStateUnavailable):
        control.restart_app()


def test_changed_tunnel_retry_count_does_not_change_app_allowance(control, monkeypatch):
    initial, latest = record(), record()
    latest['restarts']['tunnel'] = 20
    reads = count()
    stopped = []
    replacement = identity(202)
    def read(path):
        if path == control.STOP:
            return {}
        value = next(reads)
        if value == 0:
            return deepcopy(initial)
        return deepcopy(latest if value == 1 else {**latest, 'server': replacement})
    monkeypatch.setattr(control, 'read_json', read)
    monkeypatch.setattr(control, 'stop_owned_app', stopped.append)
    monkeypatch.setattr(control, 'identity_matches', lambda _: True)
    monkeypatch.setattr(control, 'ready', lambda: True)
    ticks = count()
    monkeypatch.setattr(control, 'time', SimpleNamespace(monotonic=lambda: next(ticks) / 10, sleep=lambda _: None))
    assert control.restart_app(timeout_seconds=1)['server'] == replacement
    assert stopped == [initial['server']]


@pytest.mark.parametrize('field,value', [('run_id', 'other-run'), ('supervisor', identity(404)),
                                        ('server', identity(405)), ('tunnel', identity(406)),
                                        ('public_url', 'https://other.invalid')])
def test_original_latest_identity_run_and_url_guards_remain(control, monkeypatch, field, value):
    latest = record()
    latest[field] = value
    latest_read(control, monkeypatch, latest)
    with pytest.raises(RuntimeError, match='state changed'):
        control.restart_app()


def test_cli_unknown_budget_is_fixed_error_without_private_echo(control, monkeypatch, capsys):
    data = record()
    data.update(restarts={'server': 'private-counter-content'}, secret='private-token-content')
    raw = json.dumps(data).encode('utf-8')
    control.STATE.write_bytes(raw)
    no_actions(control, monkeypatch)
    monkeypatch.setattr(control.sys, 'argv', [control.__file__, 'restart-app'])
    assert control.main() == 1
    captured = capsys.readouterr()
    assert captured.out == '' and 'PUBLIC_STATE_UNAVAILABLE' in captured.err
    assert 'private-' not in captured.err and str(control.STATE) not in captured.err
    assert control.STATE.read_bytes() == raw and not control.STOP.exists()
