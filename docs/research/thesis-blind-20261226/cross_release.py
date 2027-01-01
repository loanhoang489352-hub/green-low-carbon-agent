"""Compare synthetic outputs from two pinned versions. Disposable accounts, no production data."""
from pathlib import Path
import subprocess,sys,json,csv,tempfile,shutil,hashlib,os
W=Path(__file__).resolve().parent;ROOT=W.parents[2];S=ROOT/'.dev-run'/W.name
new='20261226-163512-ac15f3'
rel=ROOT/'.public-run'/'releases'/new
assert (rel/'src'/'agent'/'decision'/'scorer.py').is_file()
scripts=['mechanisms','ranking','basis','targeted','edits','chain','boundary','phrases_more']
inputs=['chain_protocol.json','probes.json','edits_protocol.json']
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def main():
    first=read(W/'pinned.json');rec=dict(protocol='Paired local synthetic replay. Network blocked, no live users. Frozen main version unchanged.',original=first['release'],other=new,file_differences=[],checks={},scripts={})
    with tempfile.TemporaryDirectory(prefix='paired_',dir=S) as d:
        d=Path(d);assert d.parents[2].resolve()==ROOT.resolve()
        for f in inputs+[n+'.py' for n in scripts]:shutil.copyfile(W/f,d/f)
        for name in scripts:
            p=d/(name+'.py')
            run=subprocess.run([sys.executable,'-B','-X','utf8',str(p)],env={**os.environ,'BLIND_EVAL_RELEASE':str(rel)},cwd=d,text=True,encoding='utf-8',stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=400)
            rec['scripts'][name]=dict(sha=digest(p),exit=run.returncode)
            print(name,run.returncode,flush=True)
            if run.returncode:
                print(run.stderr[-850:])
                raise AssertionError(name)
        after=read(d/'pinned.json')
        assert after['release']==new
        rec['files']=after['files']
        for k,v in first['files'].items():
            assert digest(ROOT/'.public-run'/'releases'/first['release']/k)==v
            if after['files'][k]!=v:rec['file_differences'].append(k)
        for path in sorted(d.glob('*')):
            f=path.name
            if f in inputs or f=='pinned.json' or path.suffix not in ('.csv','.json'):continue
            orig=W/f
            assert orig.is_file()
            a,b=digest(orig),digest(path)
            c=dict(same_bytes=a==b,reference=a,repeat=b)
            if path.suffix=='.csv':
                def rows(q):
                    with q.open(encoding='utf-8-sig',newline='') as fp:return list(csv.DictReader(fp))
                x,y=rows(orig),rows(path)
                c.update(rows=len(x),replay_rows=len(y),different=sum(l!=r for l,r in zip(x,y))+abs(len(x)-len(y)))
            else:
                x,y=read(orig),read(path)
                c['equivalent']=x==y
                if x!=y and isinstance(x,dict) and isinstance(y,dict):
                    c['different_keys']=[k for k in sorted(set(x)|set(y)) if x.get(k)!=y.get(k)]
            rec['checks'][f]=c
        rec['nonidentical']=[k for k,v in rec['checks'].items() if not v['same_bytes']]
        print('checked',len(rec['checks']),'changed sources',rec['file_differences'],'nonidentical',rec['nonidentical'])
        (W/'cross_release.json').write_text(json.dumps(rec,indent=2),encoding='utf8')
if __name__=='__main__':main()

