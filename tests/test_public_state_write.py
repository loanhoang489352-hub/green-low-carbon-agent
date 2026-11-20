import importlib.util
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pytest

spec = importlib.util.spec_from_file_location('public_state_write', Path(__file__).parents[1] / 'scripts/public_server.py')
control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(control)

def test_transient_windows_read_lock_is_retried_without_losing_payload(tmp_path, monkeypatch):
    dest = tmp_path / 'state.json'
    dest.write_text('{"old": true}')
    original = Path.replace
    failures = []
    def replace(path, target):
        if len(failures) < 3:
            failures.append(1)
            raise PermissionError('synthetic sharing violation')
        return original(path, target)
    monkeypatch.setattr(Path, 'replace', replace)
    monkeypatch.setattr(control.time, 'sleep', lambda _: None)
    control.write_json(dest, {'status':'running', 'value':123})
    assert json.loads(dest.read_text()) == {'status':'running', 'value':123}
    assert len(failures) == 3 and not list(tmp_path.glob('*.tmp'))

def test_concurrent_writers_use_independent_temp_files(tmp_path):
    dest = tmp_path / 'state.json'
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: control.write_json(dest, {'i':i, 'payload':'x' * 500}), range(32)))
    result = json.loads(dest.read_text())
    assert result['i'] in range(32) and result['payload'] == 'x' * 500
    assert not list(tmp_path.glob('*.tmp'))

def test_permanent_permission_error_preserves_old_state_and_cleans_tmp(tmp_path, monkeypatch):
    dest = tmp_path / 'state.json'; dest.write_text('{"old": true}')
    def denied(*_): raise PermissionError('synthetic permanent denial')
    monkeypatch.setattr(Path, 'replace', denied)
    monkeypatch.setattr(control.time, 'sleep', lambda _: None)
    with pytest.raises(PermissionError): control.write_json(dest, {'new':True})
    assert json.loads(dest.read_text()) == {'old':True}
    assert not list(tmp_path.glob('*.tmp'))
