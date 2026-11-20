"""Isolated controller input uncertainty never authorizes runtime actions."""
import importlib.util
import json
import os
from pathlib import Path
import pytest

@pytest.fixture
def control(tmp_path,monkeypatch):
    script=Path(os.environ['LOOP52_CONTROL_PATH']).resolve()
    spec=importlib.util.spec_from_file_location('isolated_state_guard52',script)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    assert Path(module.__file__).resolve()==script
    runtime=tmp_path/'.public-run';runtime.mkdir()
    for name,value in {'ROOT':tmp_path,'RUNTIME':runtime,'STATE':runtime/'state.json','PREPARED':runtime/'release.json',
        'STOP':runtime/'stop.json','PROD_ENV':tmp_path/'.env.prod','PROD_DATA':tmp_path/'data-prod',
        'PYTHON':tmp_path/'python.exe','CLOUDFLARED':tmp_path/'cloudflared.exe','TUNNEL_CONFIG':runtime/'cloudflared-config.yml'}.items():
        monkeypatch.setattr(module,name,value)
    return module

def test_bad_state_is_unknown_not_not_prepared(control,monkeypatch):
    control.STATE.write_bytes(b'\0'*1336)
    def denied(*args,**kwargs):pytest.fail('unknown state triggered a live probe')
    for name in ('identity_matches','ready','port_open'):monkeypatch.setattr(control,name,denied)
    assert control.status()=={'status':'state_unavailable','state_error':'PUBLIC_STATE_UNAVAILABLE',
        'supervisor_alive':None,'local_ready':None,'public_url':None}

def test_atomic_writer_syncs_before_replacing_target(control,monkeypatch):
    control.STATE.write_text('{"old":true}',encoding='utf-8')
    events=[];original=Path.replace
    def sync(fd):
        assert os.fstat(fd).st_size>0
        events.append('fsync')
    def replace(path,target):
        events.append('replace');return original(path,target)
    monkeypatch.setattr(control.os,'fsync',sync);monkeypatch.setattr(Path,'replace',replace)
    control.write_json(control.STATE,{'status':'running','value':'合成值'})
    assert events==['fsync','replace']
    assert json.loads(control.STATE.read_text(encoding='utf-8'))=={'status':'running','value':'合成值'}

def deny_side_effects(control,monkeypatch):
    def denied(*args,**kwargs):pytest.fail('uncertain state reached a control side effect or live probe')
    for name in ('identity_matches','ready','port_open','spawn','stop_owned_app','stop_child','read_env','child_environment','_home_cloudflared'):
        monkeypatch.setattr(control,name,denied)

@pytest.mark.parametrize('raw',[b'\0'*17,b'',b'{',b'[]',b'null',b'{}',b'\xff'])
def test_existing_unusable_state_cannot_be_treated_as_absent(control,monkeypatch,raw):
    control.STATE.write_bytes(raw);deny_side_effects(control,monkeypatch)
    with pytest.raises(control.PublicStateUnavailable) as caught:control.read_json(control.STATE)
    assert caught.value.code=='PUBLIC_STATE_UNAVAILABLE'
    value=control.status()
    assert value['status']=='state_unavailable' and value['supervisor_alive'] is value['local_ready'] is None
    assert value['public_url'] is None and control.STATE.read_bytes()==raw
    assert sorted(p.name for p in control.RUNTIME.iterdir())==['state.json']

def test_permission_error_is_unknown_without_disclosing_underlying_error(control,monkeypatch):
    original=Path.read_text
    def fail(path,*args,**kwargs):
        if path==control.STATE:raise PermissionError('synthetic-private-key-and-path')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'read_text',fail);deny_side_effects(control,monkeypatch)
    with pytest.raises(control.PublicStateUnavailable) as caught:control.read_json(control.STATE)
    assert 'private' not in str(caught.value)
    assert control.status()['status']=='state_unavailable'

def test_missing_state_keeps_initial_unprepared_semantics_without_creation(control,monkeypatch):
    deny_side_effects(control,monkeypatch)
    assert control.read_json(control.STATE)=={} and control.status()=={'status':'not_prepared'}
    assert not control.STATE.exists() and list(control.RUNTIME.iterdir())==[]

def test_valid_nonempty_json_record_is_not_rewritten_or_repaired(control):
    raw=b'{"run_id":"synthetic-run","status":"stopped","restarts":{"server":2,"tunnel":5}}'
    control.STATE.write_bytes(raw)
    assert control.read_json(control.STATE)==json.loads(raw)
    assert control.STATE.read_bytes()==raw

@pytest.mark.parametrize('raw',[b'\0'*10,b'[]',b'{}'])
def test_other_json_configuration_keeps_original_fallback(control,raw):
    path=control.RUNTIME/'other.json';path.write_bytes(raw)
    assert control.read_json(path)=={} and path.read_bytes()==raw

@pytest.mark.parametrize('action',['prepare','start','stop','restart-app','run','tunnel-setup'])
def test_direct_mutators_refuse_uncertain_state_before_side_effects(control,monkeypatch,action):
    raw=b'\0'*33;control.STATE.write_bytes(raw);deny_side_effects(control,monkeypatch)
    invoke={'prepare':control.prepare,'start':control.start,'stop':control.stop,'restart-app':control.restart_app,
            'run':lambda:control.run('synthetic-run'),'tunnel-setup':lambda:control.setup_named_tunnel('synthetic','synthetic.invalid')}
    with pytest.raises(control.PublicStateUnavailable):invoke[action]()
    assert control.STATE.read_bytes()==raw and not control.STOP.exists() and not control.PREPARED.exists()
    assert not control.PROD_ENV.exists() and not control.PROD_DATA.exists() and not control.TUNNEL_CONFIG.exists()

@pytest.mark.parametrize('action',['prepare','start','stop','restart-app','deploy','run','tunnel-setup'])
def test_cli_mutators_fail_with_fixed_private_free_diagnostic(control,monkeypatch,capsys,action):
    raw=b'{"private_token":"synthetic-never-echo"';control.STATE.write_bytes(raw);deny_side_effects(control,monkeypatch)
    monkeypatch.setattr(control.sys,'argv',[control.__file__,action,'--run-id','synthetic-run','--name','synthetic','--hostname','synthetic.invalid'])
    assert control.main()==1
    captured=capsys.readouterr()
    assert captured.out=='' and 'PUBLIC_STATE_UNAVAILABLE' in captured.err
    assert 'synthetic-never-echo' not in captured.err and str(control.STATE) not in captured.err
    assert control.STATE.read_bytes()==raw and sorted(p.name for p in control.RUNTIME.iterdir())==['state.json']

@pytest.mark.parametrize('present',[False,True])
def test_status_cli_returns_structured_unknown_with_failure_exit_only_when_needed(control,monkeypatch,capsys,present):
    if present:control.STATE.write_bytes(b'\0'*4)
    deny_side_effects(control,monkeypatch);monkeypatch.setattr(control.sys,'argv',[control.__file__,'status'])
    assert control.main()==(1 if present else 0)
    captured=capsys.readouterr();value=json.loads(captured.out)
    assert value['status']==('state_unavailable' if present else 'not_prepared') and captured.err==''
    if present:assert value['supervisor_alive'] is value['local_ready'] is value['public_url'] is None

def test_fsync_failure_preserves_old_target_and_cleans_unpublished_temp(control,monkeypatch):
    raw=b'{"previous":"synthetic"}';control.STATE.write_bytes(raw);error=OSError('synthetic-sync-failure')
    def fail(fd):raise error
    monkeypatch.setattr(control.os,'fsync',fail)
    monkeypatch.setattr(Path,'replace',lambda *args:pytest.fail('failed sync replaced target'))
    with pytest.raises(OSError) as caught:control.write_json(control.STATE,{'next':True})
    assert caught.value is error and control.STATE.read_bytes()==raw and not list(control.RUNTIME.glob('*.tmp'))

def test_flush_failure_never_attempts_fsync_or_replace(control,monkeypatch):
    raw=b'{"previous":true}';control.STATE.write_bytes(raw);original=Path.open;error=OSError('synthetic-flush-failure')
    class BrokenFlush:
        def __init__(self,stream):self.stream=stream
        def __enter__(self):return self
        def __exit__(self,*args):self.stream.close()
        def write(self,value):return self.stream.write(value)
        def flush(self):raise error
    def open_file(path,*args,**kwargs):
        stream=original(path,*args,**kwargs)
        return BrokenFlush(stream) if path.suffix=='.tmp' else stream
    monkeypatch.setattr(Path,'open',open_file)
    monkeypatch.setattr(control.os,'fsync',lambda *args:pytest.fail('failed flush reached sync'))
    monkeypatch.setattr(Path,'replace',lambda *args:pytest.fail('failed flush replaced target'))
    with pytest.raises(OSError) as caught:control.write_json(control.STATE,{'next':True})
    assert caught.value is error and control.STATE.read_bytes()==raw and not list(control.RUNTIME.glob('*.tmp'))

@pytest.mark.parametrize('value',[float('nan'),float('inf'),object()])
def test_unserializable_values_never_replace_existing_metadata(control,monkeypatch,value):
    raw=b'{"previous":true}';control.STATE.write_bytes(raw)
    monkeypatch.setattr(control.os,'fsync',lambda *args:pytest.fail('serialization failure reached sync'))
    monkeypatch.setattr(Path,'replace',lambda *args:pytest.fail('serialization failure replaced target'))
    with pytest.raises((TypeError,ValueError)):control.write_json(control.STATE,{'value':value})
    assert control.STATE.read_bytes()==raw and not list(control.RUNTIME.glob('*.tmp'))

def test_temp_is_flushed_synced_and_closed_before_atomic_replace(control,monkeypatch):
    streams=[];events=[];original_open=Path.open;original_replace=Path.replace
    def open_file(path,*args,**kwargs):
        stream=original_open(path,*args,**kwargs)
        if path.suffix=='.tmp':streams.append(stream)
        return stream
    def sync(fd):
        assert streams and not streams[-1].closed and os.fstat(fd).st_size>0
        events.append('synced')
    def replace(path,target):
        assert streams[-1].closed and events==['synced'];events.append('replaced')
        return original_replace(path,target)
    monkeypatch.setattr(Path,'open',open_file);monkeypatch.setattr(control.os,'fsync',sync);monkeypatch.setattr(Path,'replace',replace)
    control.write_json(control.STATE,{'next':'合成值'})
    assert events==['synced','replaced'] and not list(control.RUNTIME.glob('*.tmp'))
