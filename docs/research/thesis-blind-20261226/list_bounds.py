"""Independent of any chosen household utility scores. Bounds on eligible, affirmative item counts.
Only synthetic classifications, counterfactual withdrawals and held-out list depth are used.
"""
import csv, json, itertools, collections
from pathlib import Path
W=Path(__file__).resolve().parent
def table(k):
    with (W/(k+'.csv')).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def limits(actual,ref,valid):
    # Per-state item labels fixed across both lists. A prohibited item cannot count.
    x,z=set(actual),set(ref)
    low,high=-len((x-z)&valid),len((z-x)&valid)
    # Brute force all admissible label vectors. Same label in both lists for every item.
    universe=sorted(valid)
    diffs=set()
    for flag in itertools.product((0,1),repeat=len(universe)):
        pos={a for a,yes in zip(universe,flag) if yes}
        diffs.add(len(pos&z)-len(pos&x))
    assert diffs==set(range(low,high+1))
    return low,high,len(x-valid)
def run():
    c='grid15';g='environment'
    rows=[r for r in table('chain_outcomes') if r['domain']=='energy']
    assert len(rows)==160 and len({r['id'] for r in rows})==40
    assert all(int(r['other_full'])==int(r['other_limited'])==0 for r in rows)
    catalogs={r['drop']:r for r in table('grid_delete') if (r['case'],r['goal'])==(c,g)}
    paths={r['item']:r for r in table('path_check') if (r['case'],r['goal'])==(c,g)}
    assert len(catalogs)==len(paths)==8 and set(paths)==set(catalogs)
    standard=next(iter(catalogs.values()))['original'].split('/')
    assert all(q['original'].split('/')==standard for q in catalogs.values())
    assert all(paths[k]['order']==r['rescaled'] and set(paths[k]['order'].split('/'))==set(standard)-{k} for k,r in catalogs.items())
    out={}
    for setting in ['limited','full']:
        out[setting]={}
        for depth in (1,2,3):
            records=[];ct=collections.Counter();by_case=collections.Counter()
            for r in rows:
                gold=int(r['truth']);err=int(r[setting+'_error'])
                inferred=gold^err
                a=r['action']; smaller=paths[a]['order'].split('/')
                target=smaller if gold else standard
                actual=smaller if inferred else standard
                assert int(r['pool_'+setting])==int(set(target)!=set(actual))==err
                assert int(r['head_'+setting])==int(target[0]!=actual[0])
                assert int(r['top3_'+setting])==int(target[:3]!=actual[:3])
                x,z=actual[:depth],target[:depth]
                l,h,bad=limits(x,z,set(target))
                ct[l,h]+=1
                if set(x)!=set(z):by_case[a]+=1
                records.append(dict(error=err,over_restore=int(err and gold),over_block=int(err and not gold),
                   order=int(x!=z),members=int(set(x)!=set(z)),inadmissible=bad,lower=l,upper=h))
            out[setting][str(depth)]={'states':len(rows),'bounds_histogram':[[l,h,v] for (l,h),v in sorted(ct.items())],
                'membership_by_action':dict(by_case),**{k:sum(v[k] for v in records) for k in records[0]}}
    return out
if __name__=='__main__':
    data=run()
    print(json.dumps(data['limited']))
    if (W/'SHA256SUMS.txt').exists():
        assert data==json.loads((W/'list_bounds.json').read_text(encoding='utf8'))
    else:(W/'list_bounds.json').write_text(json.dumps(data,indent=2),encoding='utf8')

