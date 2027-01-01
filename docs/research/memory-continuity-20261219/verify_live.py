from pathlib import Path
import json,hashlib,subprocess,sys
sys.path.insert(0,'scripts')
import public_server as ctl
work=Path('.dev-run/continuity-delivery-1219')
root=Path(json.loads(Path('.public-run/release.json').read_text(encoding='utf8'))['release'])
def get(url,limit):
    r=subprocess.run(['curl.exe','--compressed','--retry','1','--max-time',str(limit),'-sS','-L','-w','%{http_code}',url],capture_output=True,timeout=limit*2+8)
    return int(r.stdout[-3:] or 0),r.stdout[:-3]
output={}
for host in ['http://127.0.0.1:8001','https://greenagent.top']:
    code,data=get(host+'/',45)
    output[host]={'html':code,'index_sha256_matches':hashlib.sha256(data).digest()==hashlib.sha256((root/'web/index.html').read_bytes()).digest(),
    'normalized_lf_sha256_matches':hashlib.sha256(data.replace(b'\r\n',b'\n')).digest()==hashlib.sha256((root/'web/index.html').read_bytes().replace(b'\r\n',b'\n')).digest(),
    'all_versioned_assets_referenced':all((route+'?v=20261219.2').encode() in data for route in ['memory-continuity.js','stream-client.js','codex-ui.css'])}
code,data=get('http://127.0.0.1:8001/api/rag/stats',180)
r=json.loads(data) if code==200 else {}
output['local_rag']={'status':code,'enabled':r.get('rag_enabled'),'engine':r.get('engine')}
s=ctl.status()
output['runtime']={k:s.get(k) for k in ('status','run_id','local_ready','restarts')}
output['runtime']['identities_match']=all(ctl.identity_matches(s[k]) for k in ['server','supervisor','tunnel'])
output['manifest_verified']=all(hashlib.sha256((root/f).read_bytes()).hexdigest()==v['sha256'] for f,v in json.loads((root/'manifest.json').read_text(encoding='utf8'))['files'].items())
output['new_tools_logged']=all(k in Path('.public-run/app-'+s['run_id']+'.log').read_text(encoding='utf8',errors='replace') for k in ('memory_search','memory_remember','read_offload'))
(work/'live.json').write_text(json.dumps(output,indent=2),encoding='utf8')
print(json.dumps(output))
