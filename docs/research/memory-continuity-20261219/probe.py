"""Local read-only knowledge probes. Report counts only, never endpoints or keys."""
from pathlib import Path
from urllib.parse import urlsplit
import sys, os, json, hashlib
sys.path.insert(0,'scripts')
import public_server as ctl
env = ctl.child_environment()
v = env.get("OBSIDIAN_VAULT_PATH","")
report = {'vault_present': bool(v and (Path(v)/'.obsidian').is_dir())}
if report['vault_present']:
    folder=(Path(v)/'GreenAgent'/'KnowledgeBase').resolve()
    manifest=folder/'.green-agent-manifest.json'
    if folder.is_relative_to(Path(v).resolve()) and manifest.is_file() and not manifest.is_symlink():
        entries=json.loads(manifest.read_text(encoding='utf8'))['files']
        report['managed_vault_entries']=len(entries)
        report['matching_sha256']=sum(1 for name,digest in entries.items()
            if (folder/name).resolve().is_relative_to(folder) and (folder/name).is_file()
            and hashlib.sha256((folder/name).read_bytes()).hexdigest()==digest)
    else:
        report['managed_vault_entries']=0
url=env.get('NEO4J_HTTP_URL','http://127.0.0.1:7474')
if urlsplit(url).hostname in ('127.0.0.1','localhost','::1') and urlsplit(url).scheme in ('http','https'):
    os.environ['NO_PROXY']='localhost,127.0.0.1,::1'
    for key in ['NEO4J_HTTP_URL','NEO4J_USER','NEO4J_PASSWORD','NEO4J_DATABASE']:
        if key in env:os.environ[key]=env[key]
    record=json.loads(Path('.dev-run/continuity-delivery-1219/candidate.json').read_text(encoding='utf8'))['record']
    mirror=Path('.dev-run/continuity-delivery-1219')/('verify-'+record['release_id'])
    sys.path.insert(0,str(mirror/'src'))
    from agent.turn_memory import ontology_evidence
    answer=ontology_evidence("上海市居民阶梯电价政策",{"basic_info":{"region":"上海"}})
    report.update(ontology_backend=(answer or {}).get('backend','unavailable'),
                  sourced_paths=len((answer or {}).get('hits',[])))
print(json.dumps(report,indent=2))
