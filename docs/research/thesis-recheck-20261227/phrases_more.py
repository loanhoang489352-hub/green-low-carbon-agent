import json,csv,collections,tempfile
from pathlib import Path
import mechanisms as m
with tempfile.TemporaryDirectory(dir=m.ROOT/'.dev-run') as tmp:
    m.setup(Path(tmp))
    from user_profile.belief_extractor import extract_beliefs
    rows=[]
    with (m.W/'phrases.csv').open(encoding='utf-8-sig') as f:
        counts=collections.Counter()
        for row in csv.DictReader(f):
            z=extract_beliefs(row['text'],domain_hint='energy',eval_date=m.base)
            assert not z.used_llm
            E=[(b.scope_type,b.value.get('priority','')) for b in z.beliefs if b.category=='soft_preference']
            standing={y for x,y in E if x=='standing'}
            exp=row['expected']
            eq=int(standing==({exp} if exp!='none' else set()))
            counts[row['dataset']+'_'+exp]+=eq
            rows.append(dict(row,all_soft=str(E),standing_correct=eq))
    m.csvwrite('phrases_both',rows)
    print(counts)
    print([r['text'] for r in rows if r['expected']=='none' and not r['standing_correct']])
    print([(r['text'],r['all_soft']) for r in rows if r['all_soft']!='[]'][-10:])

