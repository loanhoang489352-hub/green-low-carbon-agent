"""Post-hoc loss comparison in section 5.4.5. Synthetic, equal calendar weights."""
import csv
import json
from pathlib import Path

here = Path(__file__).resolve().parent
with (here / 'replay.csv').open(encoding='utf8',newline='') as data:
    rows = [r for r in csv.DictReader(data) if r['strategy']=='C' and r['group']=='undated']
assert len(rows)==16
report = {}
for penalty in [1, 2]:
    loss = {}
    for h in [5, 10]:
        early = sum(int(r['day'])>=h and r['should_qualify']=='0' for r in rows)
        late = sum(int(r['day'])<h and r['should_qualify']=='1' for r in rows)
        loss[h] = dict(early=early,late=late,total=late+penalty*early)
    bounds = {}
    for day in sorted({int(r['day']) for r in rows}):
        g=[r for r in rows if int(r['day'])==day]
        assert len(set(r['input'] for r in g))==1 and len(g)==4
        p=sum(int(r['should_qualify']) for r in g)/len(g)
        bounds[day]=min(p,penalty*(1-p))
    report[penalty]={'loss':loss,'perfect_information_value':bounds}
assert [r['total'] for r in report[2]['loss'].values()]==[7,5]
assert list(report[2]['perfect_information_value'].values())==[0,.25,.5,.5]
assert sum(report[1]['perfect_information_value'].values())*4==4
(here/'cost.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
print(report)
