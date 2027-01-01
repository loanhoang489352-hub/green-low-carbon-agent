"""Run with Python 3. No operational data, network or service imports."""
from pathlib import Path
from itertools import product
import ast, json, hashlib
here=Path(__file__).resolve().parent
src=here.parents[2]/'src/agent/energy/weekly.py'
tree=ast.parse(src.read_bytes())
fn,=[x for x in ast.walk(tree) if isinstance(x,ast.FunctionDef) and x.name=='_exclusion_entries']
keys,=[ast.literal_eval(x.value) for x in tree.body if isinstance(x,ast.Assign) and x.targets[0].id=='BARRIERS']
env={}
exec(compile(ast.Module([fn],type_ignores=[]),str(src),'exec'),env)
def run(a,b,link,day):
    def item(t,k,status):
        return dict(date=t,action_id='washer_full_load',level='none',barrier=k,reference_status=status)
    old=item('2026-01-01',a,'linked')
    new=item('2026-01-0'+str(day),b,link)
    val=env[fn.name]([new,old])
    assert val==env[fn.name]([old,new])
    return int(bool(val))
rows=[]
for link in ['linked','invalid_reference','invalid_selection','unlinked_legacy']:
    for a,b in product(keys,repeat=2):
        rows.append(dict(first=a,last=b,reference=link,day2=run(a,b,link,2),day7=run(a,b,link,7)))
for k in sorted(set(r['reference'] for r in rows)):
    print(k,sum(r['day2'] for r in rows if r['reference']==k),sum(r['day7'] for r in rows if r['reference']==k))
print('changes',sum(r['day2']!=r['day7'] for r in rows))
# Exact integer arithmetic. Equal attributes at the indifference point are excluded.
grid=[]
for m in range(101):
    if m==50:continue
    a,b=9*m+3*(100-m),4*m+8*(100-m)
    for e in [-20,-10,0,10,20]:
        w=min(100,max(0,m+e))
        est=9*w+3*(100-w)-(4*w+8*(100-w))
        grid.append(dict(m=m,error=e,sign=(a>b)-(a<b),estimated=(est>0)-(est<0)))
for e in [-20,-10,0,10,20]:
    g=[x for x in grid if x['error']==e]
    print(e,sum(x['estimated']==x['sign'] for x in g),sum(x['estimated']==0 for x in g))
out=dict(hash=hashlib.sha256(src.read_bytes()).hexdigest(),entries=rows,grid=grid)
(here/'component.json').write_text(json.dumps(out,indent=1),encoding='utf8')
