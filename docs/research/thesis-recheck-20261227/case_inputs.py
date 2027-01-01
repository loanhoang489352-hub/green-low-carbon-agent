"""Export only deterministic synthetic design constants, using the same generators as ranking.py."""
from pathlib import Path
import csv,json,hashlib
import ranking
from mechanisms import ROOT,W
def flatten(tag,c):
    vals={k:v for k,v in c.items() if k not in ['user_id','name','appliances','ac_temp_setting']}
    return dict(group=tag,case=c['user_id'],city=vals.pop('city'),family_size=vals.pop('family_size'),
        home_size_sqm=vals.pop('home_size_sqm'),monthly_electricity_bill=vals.pop('monthly_electricity_bill'),
        uses_gas=int(vals.pop('uses_gas')),ac_temp_setting=c.get('ac_temp_setting',''),
        appliances='/'.join(sorted(c['appliances'])),**vals)
def identity(row):
    return tuple(value for field,value in row.items() if field not in ['case','group'])
rows=[flatten('six',v) for v in ranking.old_configs()]+[flatten('grid',v) for v in ranking.configs()]
assert len(set(map(identity,rows)))==len(rows)==102
assert set(rows[0])=={'group','case','city','family_size','home_size_sqm','monthly_electricity_bill','uses_gas','appliances','ac_temp_setting','shower_minutes','shower_flow_lpm','showers_per_person_week','water_price_per_m3'}
with (W/'case_inputs.csv').open('w',encoding='utf-8-sig',newline='') as f:
    wr=csv.DictWriter(f,fieldnames=list(rows[0]));wr.writeheader();wr.writerows(rows)
print('six plus 96. Unique input tuples',len(set(map(identity,rows))))
import ast,mechanisms
model=mechanisms.R/'src/agent/energy/models.py'
assert hashlib.sha256(model.read_bytes()).hexdigest()==json.loads((W/'pinned.json').read_text(encoding='utf8'))['files']['src/agent/energy/models.py']
defaults=[ast.literal_eval(n.value) for n in ast.walk(ast.parse(model.read_text(encoding='utf-8-sig'))) if isinstance(n,ast.AnnAssign) and getattr(n.target,'id','')=='ac_temp_setting']
assert defaults==[24]
effective=[dict(r,ac_temp_setting=r['ac_temp_setting'] or defaults[0]) for r in rows]
overlap=[(a['case'],b['case']) for a in effective[:6] for b in effective[6:] if identity(a)==identity(b)]
assert overlap==[('beijing_3p_all','grid15')]
print('After resolving the default: matched input pair',overlap)

