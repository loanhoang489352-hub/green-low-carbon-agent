"""Reconstruct group counts from spreadsheet labels and solve every integer budget by DP.
This implementation never sorts groups or marginal gains to obtain the optimum.
"""
import sys,itertools,math
from collections import defaultdict
from fractions import Fraction
from home_ceiling import artifact
from home_check import from_sheet
from mentions import value,minimum
from pathlib import Path
import json

def states(rows,z):
    lists=defaultdict(list)
    for r,g,w in rows:
        desc=tuple('N' if i in (3,4) else str(i) for i in r)
        lists[desc,g if z else 0].append([a==3 for a in r])
    items=[]
    for (which,_),answers in lists.items():
        eligible=[i for i,x in enumerate(which) if x=='N']
        if not eligible:continue
        n=len(answers)
        one=max(sum(ans[i] for ans in answers) for i in eligible)
        pair=max(sum(ans[i] or ans[j] for ans in answers)
                 for i,j in itertools.product(eligible,repeat=2))
        items.append((n,one,pair,len(eligible)>1))
    return items

def allocate(groups):
    # dp[b] is the largest expected number covered with b total second slots.
    # Compute in integer multiples of the common mass unit; no floating-point decisions.
    scale=math.lcm(*(n for n,u,v,second in groups if second))
    dp=[0]
    for n,u,v,second in groups:
        limit=n if second else 0
        pay=[scale*u+(scale//n)*(v-u)*k for k in range(limit+1)]
        dp=[max(dp[b-k]+pay[k] for k in range(max(0,b-len(dp)+1),min(limit,b)+1))
            for b in range(len(dp)+limit)]
    return [Fraction(y,scale) for y in dp]

def test_small():
    cases=0
    specs=[(n,u,v,True) for n in range(1,5) for v in range(n+1) for u in range((v+1)//2,v+1)]
    for groups in itertools.combinations_with_replacement(specs,3):
        opt=allocate(groups)
        spec=dict(start=sum(g[1] for g in groups),
                  segments=sorted(((Fraction(v-u,n),n) for n,u,v,s in groups),reverse=True))
        assert opt==[value(spec,i) for i in range(1+sum(g[0] for g in groups))]
        for target in range(1+sum(g[2] for g in groups)+1):
            assert minimum(spec,target)==next((b for b,p in enumerate(opt) if p>=target),None)
        cases+=1
    return cases

def check(pack):
    attached=json.loads((Path(__file__).resolve().parent/'mentions.json').read_text(encoding='utf-8'))
    checked={'small_triples':test_small(),'samples':{}}
    for loc,rows in from_sheet(pack).items():
        blob=attached[loc]
        costs={}
        for kind in ['X','Z']:
            costs[kind]=allocate(states(rows,kind=='Z'))
            results=costs[kind]
            assert results==[value(blob['frontiers'][kind],b) for b in range(len(results))]
            for target in range(int(results[0]),int(results[-1])+2):
                assert next((b for b,k in enumerate(results) if k>=target),None)==minimum(blob['frontiers'][kind],target)
        assert len(costs['X'])==len(costs['Z'])
        assert all(y>=x for x,y in zip(costs['X'],costs['Z']))
        checked['samples'][loc]=dict(budgets=len(costs['X']),orders=[])
        for order,data in blob['results'].items():
            seq=list(map('HCS'.index,order))
            byperson=[]
            for r,g,w in rows:
                options=[r[i]==3 for i in seq if r[i] in [3,4]]
                if not options:continue
                byperson.append((options[0],options[1] if len(options)>1 else None))
            slots=sum((not x) and y is not None for x,y in byperson)
            two=sum(int(y is not None) for x,y in byperson)
            initial=sum(int(x) for x,y in byperson)
            target=sum(1 for x,y in byperson if x or y)
            blind=sum(Fraction(1) if x else Fraction(slots,two) if y else Fraction(0) for x,y in byperson)
            assert [slots,two,initial,target,blind]==[data['extra'],data['multiple'],data['first'],
                                              data['confirm'],Fraction(data['uniform'])]
            for kind,res in data['ceilings'].items():
                assert costs[kind][slots]==Fraction(res['expected'])
                assert target-costs[kind][slots]==Fraction(res['gap'])
                assert next((b for b,p in enumerate(costs[kind]) if p>=target),None)==res['minimum_to_match']
            checked['samples'][loc]['orders'].append(order)
    artifact('mentions_check',checked)
    print('PASS dynamic allocation, every total, minimum matching budgets and order controls',checked)
if __name__=='__main__':check(sys.argv[1])
