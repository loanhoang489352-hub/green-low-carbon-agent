"""Run from the extracted bundle. Python 3.11 or newer; standard library only."""
from pathlib import Path
import csv, json, hashlib, subprocess, sys, tempfile, shutil

bundle=Path(__file__).resolve().parent
work=Path('docs/research/thesis-revised-20261213')
phase=Path('docs/research/thesis-comparison-20261213/probe.py')
if not __debug__:
    raise RuntimeError("请不要使用 -O 模式运行")
def read(p):
    return json.loads(p.read_text(encoding='utf-8'))
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def rows(p):
    with p.open(encoding='utf8',newline='') as stream:
        return list(csv.DictReader(stream))
with tempfile.TemporaryDirectory() as t:
    root=Path(t)
    for name, h in read(bundle/'SHA256.json').items():
        data=bundle/name
        assert digest(data)==h, name
        if name.startswith(('src/', 'docs/')):
            (root/name).parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(data,root/name)
    def run(rel):
        return subprocess.check_output([sys.executable,'-I','-X','utf8',str(root/rel)],cwd=root,encoding='utf8')
    run(work/'offline/replay.py')
    run(work/'offline/cost.py')
    run(work/'component.py')
    result=run(phase)
    for rel in ['component.json','offline/results.json','offline/cost.json']:
        assert read(root/work/rel)==read(bundle/work/rel), rel
    for rel,n in [('offline/replay.csv',336),('offline/wrong_end.csv',48)]:
        data=rows(root/work/rel)
        assert data==rows(bundle/work/rel) and len(data)==n
    x=read(root/work/'offline/results.json')
    assert [x['main'][s]['wrong_top'] for s in 'ABCD']==[29,15,11,4]
    assert x['wrong_end']=={'D_error':20,'C_error':12}
    assert x['main']['D']==x['main']['TTL']
    assert all(x['convenience'][s]['wrong_top']==0 for s in 'ABCD')
    grid=read(root/work/'component.json')
    assert digest(root/'src/agent/energy/weekly.py')==grid['hash']
    assert len(grid['entries'])==144 and len(grid['grid'])==500
    assert all(r['day2']==r['day7'] for r in grid['entries'])
    for typ,expected in [('linked',12),('invalid_reference',0),('invalid_selection',0),('unlinked_legacy',12)]:
        assert sum(r['day2'] for r in grid['entries'] if r['reference']==typ)==expected
    for e,keep,ties in [(-20,80,1),(-10,90,1),(0,100,0),(10,90,1),(20,80,1)]:
        g=[r for r in grid['grid'] if r['error']==e]
        assert len(g)==100 and sum(r['sign']==r['estimated'] for r in g)==keep and sum(not r['estimated'] for r in g)==ties
    for label,expected in [('archive',[0,0,0,7]),('first_slot',[10,10,10,10])]:
        for k,v in enumerate(expected,1):
            assert f'{label} {k} {v} / 10' in result
    assert 'generic slots 15 / 17' in result and 'generic slots 12 / 17' in result
    print(result)
    print('通过。逐条件记录、日期误录、非对称损失、组件、权重与阶段顺序均与归档吻合。')
