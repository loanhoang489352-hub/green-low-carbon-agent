"""Fixed total of distinct person/action pairs. Sample ceilings, not field costs.
Run on the EIB ZIP, or run mentions_check.py for independent reconstruction.
"""
from collections import defaultdict,Counter
from fractions import Fraction
from itertools import permutations
from math import ceil
from home_ceiling import artifact,from_dta,view,oracle,fixed
import sys

def summarize_slopes(rows,kind):
    bins=defaultdict(list)
    for p,g,_ in rows:bins[view(p,g,kind)].append((p,g,1))
    u=0
    rates=Counter()
    for key,group in bins.items():
        score=oracle(group,kind)
        u+=score['first']
        if key[:3].count(3)<2:continue
        rates[Fraction(score['one_question']-score['first'],len(group))]+=len(group)
    # No cell keys, no item answers, no identifiers. Group by attainable gain.
    return dict(start=u,segments=[[str(rate),rates[rate]] for rate in sorted(rates,reverse=True)])

def value(spec,budget):
    left=budget
    v=Fraction(spec['start'])
    for rate,n in spec['segments']:
        count=min(n,left)
        v+=Fraction(rate)*count
        left-=count
    assert not left and budget>=0
    return v

def minimum(spec,target):
    short=target-spec['start']
    if short<=0:return 0
    used=0
    for rate,n in spec['segments']:
        q=Fraction(rate)
        if n*q>=short:return used+ceil(short/q)
        short-=n*q
        used+=n
    return None

def summary(data):
    output={}
    for loc,raw in data.items():
        rows=[(p,g,1) for p,g,_ in raw]
        limits={k:summarize_slopes(rows,k) for k in ['X','Z']}
        outcomes={}
        for order in permutations(range(3)):
            ans=fixed(rows,order)
            single=ans['first']
            direct=ans['ask_then_fallback']
            n=ans['ask_count']
            extra=0
            for p,_,_ in rows:
                vals=[p[i] for i in order if p[i] in (3,4)]
                extra+=int(len(vals)>1 and vals[0]==4)
            base=Fraction(single)+Fraction((direct-single)*extra,n)
            ref={}
            for kind,spec in limits.items():
                top=value(spec,extra)
                ref[kind]=dict(expected=str(top),gap=str(direct-top),
                               minimum_to_match=minimum(spec,direct))
            outcomes[''.join('HCS'[j] for j in order)]=dict(multiple=n,extra=extra,first=single,
                uniform=str(base),confirm=direct,ceilings=ref)
        output[loc]=dict(frontiers=limits,results=outcomes)
    return output

if __name__=='__main__':
    res=summary(from_dta(sys.argv[1]))
    artifact('mentions',res)
    for loc,blob in res.items():
        print(loc,blob['frontiers'])
        for order,v in blob['results'].items():
            print(order,v['extra'],round(float(Fraction(v['uniform'])),3),v['confirm'],
                  [(k,round(float(Fraction(c['expected'])),4),round(float(Fraction(c['gap'])),4),
                    c['minimum_to_match']) for k,c in v['ceilings'].items()])
