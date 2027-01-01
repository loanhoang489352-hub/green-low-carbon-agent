"""Recompute the nine public-data reports in isolation and compare numeric outputs."""
import json,sys,hashlib,tempfile,shutil,math,subprocess
from pathlib import Path
W=Path(__file__).resolve().parent
if not __debug__:raise RuntimeError('Do not use -O')
if len(sys.argv)!=2:raise SystemExit('python -B rerun_survey.py /path/to/Results_Survey_Final_Sample.xlsx')
src=Path(sys.argv[1]).resolve(strict=True)
assert hashlib.sha256(src.read_bytes()).hexdigest()=='79f8f2f2653a0aa28a698c4942e5ac8d5c3d795006e3ee0e3accb63dc4f114cc','Workbook hash differs'
def compare(x,y,k=''):
    if isinstance(x,dict):
        assert isinstance(y,dict) and set(x)==set(y),k
        for i,v in x.items():
            if k=='external' and i=='versions':continue
            compare(v,y[i],k+'.'+i)
    elif isinstance(x,list):
        assert isinstance(y,list) and len(x)==len(y),k
        for j,(a,b) in enumerate(zip(x,y)):compare(a,b,k+'['+str(j)+']')
    elif isinstance(x,(float,int)) and not isinstance(x,bool):
        assert math.isclose(x,y,abs_tol=1e-7,rel_tol=1e-8),(k,x,y)
    else:assert x==y,(k,x,y)
scripts=['external','check_external','opportunities','floor','allocation_audit','refit','capacity','matching','matching_check']
with tempfile.TemporaryDirectory(prefix='survey_recheck_') as folder:
    p=Path(folder)
    for n in [s+'.py' for s in scripts]+['grid_delete.csv']:
        shutil.copyfile(W/n,p/n)
    for s in scripts:
        print('Running',s,flush=True)
        subprocess.run([sys.executable,'-B','-X','utf8',str(p/(s+'.py')),str(src)],cwd=p,check=True,stdout=subprocess.DEVNULL)
        name=('external_check' if s=='check_external' else s)
        def obj(folder):return json.loads((folder/(name+'.json')).read_text(encoding='utf-8-sig'))
        compare(obj(W),obj(p),name)
        print('PASS',name,flush=True)
print('All raw-data checks passed. Original aggregate reports preserved.')

