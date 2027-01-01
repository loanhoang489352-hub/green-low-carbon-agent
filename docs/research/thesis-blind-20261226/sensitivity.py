"""Standalone reconstruction of ranking from synthetic action attributes. Python stdlib."""
from pathlib import Path
import collections,csv,json,math,itertools
W=Path(__file__).resolve().parent
def csvread(fn):
    with (W/(fn+'.csv')).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def load():
    grid=collections.defaultdict(list)
    for t in csvread('action_basis'):
        for k in ['cny','carbon','comfort','frequency']:t[k]=None if not t[k] else float(t[k])
        t['difficulty']=int(t['difficulty'])
        grid[t['case']].append(t)
    truth={(t['case'],t['goal'],t['drop']):t for t in csvread('grid_delete')}
    return grid,json.loads((W/'weights.json').read_text()),truth
def evaluate(grid,weights,ref,alpha=0,prior=.2,quant=True,track=None):
    rnd=lambda x:round(x,4) if quant else x
    def cap(pool):
        return [max((v[k] or 0 for v in pool),default=0) or 1 for k in ['cny','carbon']]
    def rank(pool,ws,den):
        def cmp(a):
            axes=[rnd(.25+.75*min(1.,a[k]/m)) if a[k]!=None else prior for k,m in zip(['cny','carbon'],den)]
            axes.extend([a['comfort'],rnd(.55*[1.,.65,.30][a['difficulty']-1]+.45*a['frequency'])])
            val=rnd(sum(rnd(x*w) for x,w in zip(axes,ws)))
            return (-val,a['carbon']==None and a['cny']==None,a['difficulty'],a['id'])
        return [a['id'] for a in sorted(pool,key=cmp)]
    c=collections.Counter();source=collections.Counter();inversions=[]
    for uid,pool in grid.items():
        for g,base in weights.items():
            if alpha==1 and g!='money':continue
            ws=[(1-alpha)*base[t]+.25*alpha for t in ('cost','carbon','comfort','effort')]
            den=cap(pool);order=rank(pool,ws,den)
            for pos,tgt in enumerate(order):
                subset=[v for v in pool if v['id']!=tgt]
                hold=rank(subset,ws,den);new=rank(subset,ws,cap(subset))
                assert hold==[v for v in order if v!=tgt]
                if not alpha and prior==.2 and quant:
                    row=ref[uid,g,tgt]
                    assert all('/'.join(x)==row[k] for x,k in ((order,'original'),(hold,'anchored'),(new,'rescaled')))
                c['n']+=1;c['remaining_changed']+=int(new!=hold);c['head']+=int(new[0]!=hold[0])
                c['reordered3']+=int(new[:3]!=hold[:3])
                c['outside']+=int(pos>=3)
                if pos>=3 and new[:3]!=hold[:3]:source[tgt]+=1
                if pos>=3 and track is not None:track[uid,g,tgt]=int(new[:3]!=hold[:3])
                c['outside_change']+=int(pos>=3 and new[:3]!=hold[:3])
                c['outside_head']+=int(pos>0 and new[0]!=hold[0])
                c['outside_set']+=int(pos>=3 and set(new[:3])!=set(hold[:3]))
                c['changed_if_no_scale']+=int(den==cap(subset) and new!=hold)
    return dict(shrink=alpha,prior=prior,rounded=int(quant),**dict(c),by_item=dict(source))
def main():
    grid,weights,ref=load()
    priors=[0.,.2,.5,1.]
    tracks={p:{} for p in priors}
    res=[evaluate(grid,weights,ref,a,p,track=tracks[p] if a==0 else None) for a in [0,.25,.5,1.] for p in priors]
    ids=set.intersection(*(set(d) for d in tracks.values()))
    for r in res[:4]:
        t=tracks[r['prior']]
        r['common_outside']=len(ids)
        r['common_change']=sum(t[k] for k in sorted(ids))
        r['other_change']=sum(t[k] for k in t if k not in ids)
        assert len(t)==r['outside'] and r['common_change']+r['other_change']==r['outside_change']
    res.append(evaluate(grid,weights,ref,quant=False))
    assert res[1]['outside_change']==40 and res[1]['remaining_changed']==104
    return res
if __name__=='__main__':
    out=main()
    for r in out:print(r['shrink'],r['prior'],r['rounded'],r['outside_change'],r['remaining_changed'],r['outside_head'],r['by_item'])
    (W/'sensitivity.json').write_text(json.dumps(out,indent=2),encoding='utf-8')

