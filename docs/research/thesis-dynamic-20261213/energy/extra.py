from pathlib import Path
import hashlib,json
here=Path(__file__).resolve().parent
f=here/'results.json'
previous=hashlib.sha256(f.read_bytes()).hexdigest()
import run as r
assert previous==hashlib.sha256(f.read_bytes()).hexdigest()
cases=[s.strip('|').split('|') for s in (here/'extra-protocol.md').read_text(encoding='utf8').splitlines() if s.startswith('|')][2:]
out=[]
for goal,*phrases in cases:
    for old in (['easy'] if goal.startswith('保持') else [k for k in r.pnames if k!=goal]):
        for k,phrase in enumerate(phrases):
            uid='test-reword-'+str(len(out))
            r.seed(uid,3,1,old)
            z0=r.ask(uid,session='start')
            z1=r.ask(uid,phrase,session='edit')
            z2=r.ask(uid,session='next')
            expected='easy' if goal.startswith('保持') else goal
            out.append(dict(old=old,expected=expected,expression=phrase,mode=['shortcut','plain','colloquial'][k] if not goal.startswith('保持') else 'control',first=r.state(z0),now=r.state(z1),later=r.state(z2),matches=r.latest(uid)==expected==r.state(z2)['priority']))
for row in out:print(row['expression'],row['old'],row['later']['priority'],row['matches'])
(here/'extra.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
