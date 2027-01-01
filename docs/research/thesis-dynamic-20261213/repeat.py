"""Repeat experiments inside a fresh sibling directory and compare observations."""
from pathlib import Path
import shutil,subprocess,tempfile,hashlib,sys,json
here=Path(__file__).resolve().parent
root=here.parents[2]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
data={}
with tempfile.TemporaryDirectory(prefix="test-dynamic-",dir=here.parent) as temp:
    scratch=Path(temp).resolve()
    assert scratch.parent==here.parent and scratch.name.startswith("test-dynamic-")
    for sub in ("profile","memory","energy"):
        (scratch/sub).mkdir()
        for p in (here/sub).iterdir():
            if p.suffix in (".md",".py"):shutil.copyfile(p,scratch/sub/p.name)
    for task,observations in [('profile/run.py',['results.json']),('profile/posthoc.py',['posthoc.json']),
                               ('memory/run.py',['results.json']),('energy/run.py',['results.json']),
                               ('energy/extra.py',['results.json','extra.json'])]:
        exe=sys.executable if task.startswith('profile') else root/'.venv/Scripts/python.exe'
        res=subprocess.run([exe,'-B','-X','utf8',scratch/task],cwd=root,capture_output=True,timeout=240)
        if res.returncode:
            print(res.stderr.decode('utf8',errors='replace')[-800:])
            raise RuntimeError(task)
        checks={}
        for name in observations:
            p=Path(task).parent/name
            assert sha(here/p)==sha(scratch/p),str(p)
            checks[name]=sha(here/p)
        data[task]=checks
        print(task, 'identical',flush=True)
(here/'repeat.json').write_text(json.dumps(data,indent=2),encoding='utf8')
