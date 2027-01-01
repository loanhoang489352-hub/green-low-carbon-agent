"""Independent, explicit trees for 2/3 unknowns. Equal mass and two non-calibrated shifts.
No import of the dynamic-programming solver or prototype. Compares a fixed rank order,
a uniform EC-squared edge-cut greedy and every deterministic adaptive tree up to depth 3.
"""
from pathlib import Path
from collections import defaultdict,Counter
import csv,json,sys,itertools
W=Path(__file__).resolve().parent
def load(name):
    return json.loads((W/(name+'.json')).read_text(encoding='utf8'))
def evaluate(block,k,available,first_order):
    n=len(block)
    answers=list(itertools.product([0,1],repeat=n))
    mapping={a:available[frozenset(x for x,v in zip(block,a) if v)][:k] for a in answers}
    pref=tuple(block.index(x) for x in first_order if x in block)
    def one_rule(sub,unused):
        if len({mapping[v] for v in sub})==1:
            zero={v:0 for v in sub}
            return zero,zero,[zero]
        sizes={}
        edges={}
        allplans=[];rankcost=None
        for t in unused:
            groups=[[a for a in sub if a[t]==z] for z in [0,1]]
            uncut=sum(len(g)*sum(mapping[a]!=mapping[b] for a,b in itertools.combinations(g,2)) for g in groups)
            # With uniform weights the omitted factors are common to all admissible tests.
            children=[one_rule(g,tuple(y for y in unused if y!=t)) for g in groups]
            def deeper(a,b):
                return {v:q+1 for child in (a,b) for v,q in child.items()}
            if t==next(item for item in pref if item in unused):
                rankcost=deeper(children[0][0],children[1][0])
            edges[uncut,t]=deeper(children[0][1],children[1][1])
            for x,y in itertools.product(children[0][2],children[1][2]):
                allplans.append(deeper(x,y))
        assert rankcost is not None
        return rankcost,edges[min(edges)],allplans
    fixed,edge,trees=one_rule(answers,tuple(range(n)))
    costs=lambda t:sum(t.values())
    candidate=min(trees,key=lambda d:(costs(d),max(d.values())))
    report={'preorder':costs(fixed),'greedy':costs(edge),'minimum':costs(candidate),
            'different_preorder':int(costs(fixed)>costs(candidate)),'different_greedy':int(costs(edge)>costs(candidate)),
            'worst':max(candidate.values()),'n':1,'mass':len(answers)}
    # Reconstruct the exact tie-break at *each* subtree separately for shifted distributions.
    def exact(sub,unused):
        if len({mapping[v] for v in sub})<=1:return {a:0 for a in sub}
        candidates={}
        for j in unused:
            path={a:h+1 for bit in [0,1] for a,h in exact([u for u in sub if u[j]==bit],tuple(z for z in unused if z!=j)).items()}
            candidates[sum(path.values()),max(path.values()),j]=path
        return candidates[min(candidates)]
    chosen=exact(answers,tuple(range(n)))
    assert costs(chosen)==costs(candidate)
    for p in [1,4]:
        label='p20_' if p==1 else 'p80_'
        weight={a:p**sum(a)*(5-p)**(n-sum(a)) for a in answers}
        assert sum(weight.values())==5**n
        def expected(plan):
            return sum(q*weight[v] for v,q in plan.items())
        report.update({label+'original':expected(chosen),label+'optimum':min(map(expected,trees)),label+'greedy':expected(edge),label+'base':5**n})
    return report
def verify():
    if not __debug__:raise RuntimeError('Assertions required')
    with (W/'anchor_orders.csv').open(encoding='utf-8-sig') as f:
        by=defaultdict(dict)
        for v in csv.DictReader(f):
            by[v['case'],v['goal']][frozenset(v['removed'].split())]=tuple(v['sequence'].split())
    result=defaultdict(Counter)
    main=load('asking')['grid']['main']
    for pair,choices in by.items():
        all_ranks=choices[frozenset()]
        for d,k in itertools.product([2,3],[1,3]):
            key=f'native-k{k}-d{d}'
            for group in itertools.combinations(sorted(all_ranks),d):
                report=evaluate(group,k,choices,all_ranks)
                result[key].update(report)
    for key,v in result.items():
        src=main[key]
        assert v['minimum']==src['exact_queries'] and v['n']==src['instances'] and v['mass']==src['states']
        assert min(v['greedy'],v['preorder'])>=v['minimum']
        for a in ['p20_','p80_']:assert v[a+'optimum']<=v[a+'original']
    return result
if __name__=='__main__':
    result=verify()
    if '--write' in sys.argv:(W/'ask_check.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n',encoding='utf8')
    else:assert result==load('ask_check')
    print(result['native-k3-d2'],result['native-k3-d3'])
