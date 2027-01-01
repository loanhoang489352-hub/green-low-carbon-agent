"""Frozen release for the December memory repair. Production switch uses public_server only."""
import datetime as dt
import json
import hashlib
from pathlib import Path
import shutil
import sqlite3
import sys
import uuid
import subprocess
import time
import public_server as ctl
import publish_travel_skill_market as gate

BASE = '20261218-175102-15c58c'
ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.dev-run/continuity-delivery-1219'
POINTER = ROOT / '.public-run/release.json'
FILES = """plugins/core_tools.py src/agent/context_builder.py src/agent/context_compactor.py
src/agent/core.py src/agent/energy/handler.py src/agent/loop/actions.py
src/agent/routing/demand.py src/agent/routing/router.py src/agent/routing/state_machine.py
src/agent/routing/task_context.py src/agent/routing/task_stack.py src/agent/skill_router.py
src/agent/tool_dispatcher.py src/agent/tools/memory_tools.py src/agent/turn_memory.py
src/agent/travel/handler.py src/agent/travel/recovery.py src/agent/travel/state.py
src/knowledge/obsidian_sync.py src/llm/client.py src/memory/cognitive_memory.py
src/memory/codex_memory.py src/memory/archive_search.py src/memory/session_state.py
src/memory/working.py src/scheduler.py src/server/conversation_archive.py
src/server/routers/__init__.py src/server/routers/chat.py src/server/routers/memory.py
src/server/routers/runs.py src/server/routers/system.py src/server/stream_runs.py
src/user_profile/wiki_retrieval.py web/codex-ui.css web/index.html web/stream-client.js
web/memory-continuity.js""".split()


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def info(path):
    return dict(sha256=digest(path), bytes=path.stat().st_size)


def original():
    before = read(POINTER)
    source = Path(before['release']).resolve()
    check(before['release_id'] == BASE and source == (POINTER.parent/'releases'/BASE).resolve()
          and Path(before['data_dir']).resolve() == ROOT/'data-prod' and before['port'] == 8001, 'base changed')
    check(digest(source/'manifest.json') == '45e3fabcf321d0903255488237388999c7079ee70c7a9d13ea8dfd035f522ace', 'manifest bytes changed')
    check(hashlib.sha256((source/'manifest.json').read_bytes().replace(b'\r\n',b'\n')).hexdigest() == 'c9b59d14745b7b58bbbbaa7c95de55af2bc065ca0ed2c7287b837906cb214ac3', 'manifest changed')
    files = read(source/'manifest.json')['files']
    check(all(info(source/k) == v for k, v in files.items()), 'base hash drift')
    return before, source, files


def build():
    before, source, files = original()
    WORK.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    rid = now.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6]
    target = source.parent/rid
    target.mkdir()
    candidate = {}
    for key in sorted(set(files) | set(FILES)):
        src = (ROOT if key in FILES else source)/key
        dest = target/key
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src,dest)
        candidate[key] = info(dest)
        if key.endswith('.py'):
            compile(dest.read_bytes(), str(dest), 'exec')
    meta = dict(release_id=rid, base_release_id=BASE, prepared_at=now.isoformat(timespec='seconds'),
                file_count=len(candidate), target_count=len(FILES), unchanged_count=len(candidate)-len(FILES),
                targets=FILES, files=candidate)
    save(target/'manifest.json', meta)
    record = dict(before, release=str(target), release_id=rid, prepared_at=meta['prepared_at'])
    receipt = dict(record=record, manifest_sha256=digest(target/'manifest.json'), file_count=len(candidate),
                   targets=len(FILES), unchanged=len(candidate)-len(FILES))
    save(WORK/'candidate.json',receipt)
    return receipt


def check_live(rid):
    state = ctl.status()
    check(state.get('status') == 'running' and state.get('local_ready') and
          state.get('public_url','').rstrip('/') == 'https://greenagent.top' and
          Path(state['release']).name == rid and all(ctl.identity_matches(state[k])
          for k in ('supervisor','server','tunnel')), 'wrong runtime')
    check(not gate.active_streams(), 'active streams')
    dbpath = ROOT/'data-prod/dialogue_state.db'
    with sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True) as c:
        check(not c.execute("select count(*) from agent_runs where status='running'").fetchone()[0], 'active agent')
    check(gate.public_ready(), 'public readiness')
    return state['run_id']


def preflight():
    before, source, files = original()
    receipt = read(WORK/'candidate.json')
    record = receipt['record']
    target = Path(record['release']).resolve()
    check(target.parent == source.parent and target.name == record['release_id'] and target != source
          and record['port'] == before['port'] and record['data_dir'] == before['data_dir'], 'bad candidate')
    check(digest(target/'manifest.json') == receipt['manifest_sha256'], 'manifest drift')
    candidate = read(target/'manifest.json')['files']
    check(set(candidate) == set(files) | set(FILES), 'scope drift')
    check(set(gate.files(target)) == set(candidate), 'unexpected release file')
    for key, value in candidate.items():
        check(info(target/key) == value == (info(ROOT/key) if key in FILES else files[key]), 'drift '+key)
    return check_live(BASE), before, record


def switch(old, new):
    check(read(POINTER)==old, 'pointer changed')
    state = ctl.status()
    check(Path(state['release']).name==old['release_id'] and not gate.active_streams(), 'runtime changed')
    ctl.stop()
    gate.wait_stopped(state['run_id'])
    try:
        ctl.write_json(POINTER, new)
        started=ctl.start()
        return gate.wait_started(started['run_id'])['run_id']
    except Exception:
        current=ctl.status()
        if current.get('supervisor_alive') and Path(current.get('release','')).name==new['release_id']:
            ctl.stop()
            gate.wait_stopped(current['run_id'])
        ctl.write_json(POINTER, old)
        gate.wait_started(ctl.start()['run_id'])
        raise


def apply():
    old_id, before, record = preflight()
    checks=read(WORK/'checks.json')
    check(checks.get('manifest_sha256') == read(WORK/'candidate.json')['manifest_sha256']
          and checks.get('passed') is True, 'candidate tests missing')
    save(WORK/'previous.json',before)
    data = ROOT/'data-prod'
    backup=data/'.maintenance-backups'/('pre-memory-'+record['release_id'])
    backup.mkdir(parents=True)
    for path in data.glob('*.db'):
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as src, sqlite3.connect(backup/path.name) as dest:
            src.backup(dest)
            check(dest.execute('PRAGMA quick_check').fetchall()==[('ok',)], 'backup failure')
    check(preflight() == (old_id, before, record), 'preflight changed')
    result = dict(release_id=record['release_id'], backup_count=len(list(backup.glob('*.db'))),
                  run_id=switch(before,record))
    save(WORK/'published.json',result)
    return result


def verify():
    candidate = read(WORK/'candidate.json')
    record = candidate['record']
    check(record == read(POINTER), 'wrong release')
    tests={}
    for host in ['http://127.0.0.1:8001','https://greenagent.top']:
        for path in ['/api/ready','/memory-continuity.js','/stream-client.js','/codex-ui.css','/api/memory/overview','/api/memory/export-obsidian','/api/conversations','/api/memory/pin','/api/memory/forget','/api/memory/correct','/api/memory/remember']:
            url=host+path
            static = not path.startswith('/api/')
            if static:
                url+='?v=20261219.2'
            post=path.split('/')[-1] in ('pin','forget','correct','remember')
            cmd=['curl.exe','-sS','--max-time','15','-w','%{http_code}']
            if post:cmd+=['-H','Content-Type: application/json','-d','{}']
            r=subprocess.run(cmd+[url],capture_output=True,timeout=18)
            status=int(r.stdout[-3:] or 0)
            valid=status==(200 if static or path=='/api/ready' else 401)
            if static:
                valid = valid and hashlib.sha256(r.stdout[:-3]).hexdigest()==digest(Path(record['release'])/'web'/path[1:])
            tests[url]={'status':status,'ok':valid}
    state=ctl.status()
    result=dict(checks=tests,all_ok=all(t['ok'] for t in tests.values()), restarts=state.get('restarts'),
                run_id=state.get('run_id'), local_ready=state.get('local_ready'),status=state.get('status'))
    save(WORK/'verification.json',result)
    return result


if __name__ == '__main__':
    action = sys.argv[1]
    handlers={'build':build, 'preflight':lambda: preflight()[0], 'apply':apply,
              'rollback':lambda: switch(read(WORK/'candidate.json')['record'], read(WORK/'previous.json')),
              'verify':verify}
    print(json.dumps(handlers[action](),ensure_ascii=False))

