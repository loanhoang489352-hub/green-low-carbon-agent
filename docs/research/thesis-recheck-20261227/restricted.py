"""Negative and matched-information controls for the two-reference stopping test.
All methods read the same ordered lists. They differ only in which sets they check.
"""
from ask import rows,obj,save
from collections import Counter,defaultdict
from itertools import combinations
def run():
    values=defaultdict(dict);orders=defaultdict(dict)
    for r in rows('action_basis'):
        values[r['case']][r['id']]=(float(r['cny'] or 0),float(r['carbon'] or 0))
    for r in rows('anchor_orders'):
        orders[r['case'],r['goal']][frozenset(r['sequence'].split())]=tuple(r['sequence'].split())
    cases=defaultdict(lambda:defaultdict(Counter));why={};sizes=Counter()
    for cas,attrs in sorted(values.items()):
        keys=sorted(attrs)
        data=[attrs[t] for t in keys]
        n=len(keys);pools=[frozenset(t for j,t in enumerate(keys) if mask&(1<<j)) for mask in range(2**n)]
        maxima=[tuple(max([0]+[attrs[t][j] for t in keep]) for j in [0,1]) for keep in pools]
        order={}
        for goal in obj('weights'):
            a=orders[cas,goal];assert len(a)+1==len(pools)
            order[goal]=[a.get(pool,()) for pool in pools]
        for c,C in enumerate(pools):
            if not C:continue
            avail=[1<<j for j,t in enumerate(keys) if t not in C]
            for m in range(2,len(avail)+1):
                for pending in combinations(avail,m):
                    u=sum(pending);end=c+u
                    single={c+b for b in pending}
                    pair={c+x+y for x,y in combinations(pending,2)}
                    ends={c,end}
                    # Independent construction by OR-ing all members of each observed reference class.
                    # Only for validation. The algorithm in anchors.py does not enumerate the full classes.
                    full={c+sum(s) for j in range(m+1) for s in combinations(pending,j)}
                    group=[defaultdict(int) for _ in range(3)]
                    for a in full:
                        x,y=maxima[a]
                        for j,key in enumerate((x,y,(x,y))):group[j][key]|=a
                    cost,gas,both=({c}|set(t.values()) for t in group)
                    assert all(ends<=j<=full for j in [cost,gas,both])
                    # Include the endpoints even for the methods that otherwise check additions one at a time.
                    masks={'end':ends,'one':ends|single,'two':ends|single|pair,'money':cost,'carbon':gas,'dual':both,'all':full}
                    tests={z:sorted(v-{c},reverse=True) for z,v in masks.items()}
                    # A single reference suffices to reconstruct the classes if the other coordinate
                    # is an order-preserving function on C and the singleton extensions (ties included).
                    small=[maxima[s] for s in single|{c}]
                    exact=[all(p[j]>q[j] or p[1-j]<=q[1-j] for p in small for q in small) for j in (0,1)]
                    for j in range(2):
                        assert exact[j]==(len(group[j])==len(group[2]))
                    same=all(exact)
                    assert len(both)<=1+m+m*(m-1)//2
                    for k in ([1,3] if len(C)>=3 else [1]):
                        tags=['k'+str(k)]
                        if k==3:tags+=['m'+str(m),'common' if same else 'mixed','exact'+str(int(exact[0]))+str(int(exact[1]))]
                        for goal,v in order.items():
                            ref=v[c][:k]
                            bad={a for a in full if v[a][:k]!=ref}
                            for tag in tags:sizes[tag]+=1
                            for method,r in tests.items():
                                fail=next((b for b in r if b in bad),None)
                                compared=2+r.index(fail) if fail is not None else 1+len(r)
                                for tag in tags:
                                    z=cases[tag][method]
                                    z['full']+=len(r)+1;z['early']+=compared;z['pass']+=fail is None
                                    z['wrong']+=fail is None and bool(bad)
                                if fail is None and bad and (t:=str(k)+'-'+method) not in why:
                                    b=max(bad)
                                    why[t]=dict(case=cas,priority=goal,known=sorted(C),unknown=sorted(pools[u]),ref=ref,wrong=v[b][:k],
                                                witness=sorted(pools[b]-C),compared=[sorted(pools[a]-C) for a in r])
    original=obj('anchor_check')['samples']
    for k in [1,3]:
        target=original['core-'+str(k)]
        a=cases['k'+str(k)]
        assert a['end']['wrong']==target['endpoint_premature']
        assert a['dual']['pass']==target['exact_stop']==a['all']['pass'] and a['dual']['wrong']==0
        assert [a[z][key] for z in ['all','dual'] for key in ['full','early']]==[target[z] for z in ['full_count','early_full','representative_count','early_representative']]
    return dict(cases=cases,sizes=sizes,first_errors=why)
if __name__=='__main__':
    s=run();save('restricted_checks',s)
    print(s['sizes']);print(dict(s['cases']['k3']))
