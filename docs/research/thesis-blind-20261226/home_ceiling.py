"""EIB Climate Survey 2019–2020, Q15 and Q16. No raw rows written.
Exploratory secondary analysis. Source, dates and intended interpretation in README.
Run with the unmodified EIB ZIP as argument. Pandas is needed only for the DTA.
"""
from pathlib import Path
from collections import Counter,defaultdict
from itertools import permutations,combinations
from io import BytesIO
from hashlib import sha256
import sys,zipfile,json,math
W=Path(__file__).resolve().parent
PACK='fefeaa5ffcb9f0bd1d8241fed212e9ffd0b1e4946483c78e90b6cc4a4ce99175'
DATA='7c9c9325a2b4eed108d2461a8aaf56df2904ba4e1099ec24974974f029f8c935'
BOOK='f722f0a8767ce6e7de4a3dc77d3b85ee3b48af7bd795e676b1e998dbc014f021'
KEYS=('wght1','country','q15r1','q15r2','q15r3','q16')
PLACES={2:('CN',1000),3:('DE',2000)}
def member(path,ext,match):
    if not __debug__:raise RuntimeError('Do not use -O.')
    assert sha256(Path(path).read_bytes()).hexdigest()==PACK,'Different public archive'
    with zipfile.ZipFile(path) as z:
        name,=[n for n in z.namelist() if n.endswith(ext)]
        buf=z.read(name)
        assert sha256(buf).hexdigest()==match
        return BytesIO(buf)

def from_dta(path):
    import pandas as pd
    with pd.read_stata(member(path,'.dta',DATA),columns=list(KEYS),iterator=True,
                       convert_categoricals=False) as s:
        labels=s.value_labels()
        assert [labels['country'][i] for i in PLACES]==['China','Germany']
        for q in KEYS[2:5]:
            assert set(labels[q])==set(range(1,6))
            assert 'soon' in labels[q][3] and 'not intend' in labels[q][4]
        assert set(labels['q16'])==set(range(1,5))
        assert 'willing' in labels['q16'][2] and 'intend' in labels['q16'][3]
        df=s.read()
    assert len(df)==30088 and df.country.notna().all()
    df=df.loc[df.country.isin(PLACES),list(KEYS)]
    assert not df.isna().any().any()
    out={k:[] for k,n in PLACES.values()}
    for w,c,h,a,s,g in df.itertuples(index=False,name=None):
        assert w>0 and abs(w*10**6-round(w*10**6))<1e-6
        assert h in range(1,6) and a in range(1,6) and s in range(1,5) and g in range(1,5)
        out[PLACES[c][0]].append(((int(h),int(a),int(s)),int(g),round(w*10**6)))
    assert all(len(out[k])==n for k,n in PLACES.values())
    return out

def view(p,g,kind):
    current=tuple(3 if x==4 else 1 if x==2 and kind=='coarse' else x for x in p)
    return current+(g,) if kind=='Z' else current

def oracle(rows,kind):
    # Only past/current practice and (for Z) Q16 define a group.
    groups=defaultdict(Counter)
    for p,g,w in rows:
        yes=sum(1<<j for j,x in enumerate(p) if x==3)
        groups[view(p,g,kind)][yes]+=w
    ans=Counter(groups=len(groups),active_groups=0,positive_groups=0,conflict_groups=0,
                first=0,one_question=0,miss_first=0,miss_one_question=0)
    for key,freq in groups.items():
        acts=[1<<j for j,x in enumerate(key[:3]) if x==3]
        if not acts:continue
        ans['active_groups']+=1
        total=sum(n for mask,n in freq.items() if mask)
        ans['positive_groups']+=int(total>0)
        def reach(bits):return sum(n for m,n in freq.items() if bits&m)
        first=max(map(reach,acts))
        two=max([first]+[reach(i|j) for i,j in combinations(acts,2)])
        assert first<=two<=total
        ans.update(first=first,one_question=two,miss_first=total-first,
                   miss_one_question=total-two,conflict_groups=int(first<total))
    return dict(ans)

def fixed(rows,order):
    a=Counter(first=0,ask_then_fallback=0,two_items=0,ask_count=0,
              nonmatch_first=0,nonmatch_after=0,nonmatch_two=0,confirm_only_asks=0,
              confirm_only_shows=0)
    for p,g,w in rows:
        r=[p[i] for i in order if p[i] in (3,4)]
        if not r:continue
        first=r[0]==3
        yes=r[:2].count(3)
        ask=len(r)>1
        a.update(first=w*first,ask_then_fallback=w*(yes>0),two_items=w*yes,
                 ask_count=w*ask,nonmatch_first=w*(not first),nonmatch_after=w*(not yes),
                 nonmatch_two=w*(len(r[:2])-yes),confirm_only_asks=w,confirm_only_shows=w*first)
    return dict(a)

def count(rows):
    totals=Counter()
    counts=[[0]*(i+1) for i in range(4)]
    for p,g,w in rows:
        n=p.count(3)
        e=n+p.count(4)
        counts[e][n]+=w
        totals.update(total=w,eligible=w*(e>0),multiple=w*(e>1),positive=w*(n>0),
                      positive_multi=w*(n>0 and e>1),items=w*n,mixed=w*(0<n<e),
                      no_switch=w*(g==3),no_switch_positive=w*(g==3 and n>0))
    order={''.join('HCS'[i] for i in perm):fixed(rows,perm) for perm in permutations(range(3))}
    return dict(totals=dict(totals),eligible_by_intent=counts,
                ceiling={k:oracle(rows,k) for k in ('X','Z','coarse')},order=order)

def summarize(data):
    result={}
    for loc,rows in data.items():
        empirical=count([(p,g,1) for p,g,w in rows])
        counts=[dict(sorted(Counter(str((*p,g)[i]) for p,g,w in rows).items())) for i in range(4)]
        result[loc]=dict(marginals=counts,unweighted=empirical,domestic_millionths=count(rows))
    return result

def artifact(name,report):
    file=W/(name+'.json')
    if file.exists():
        assert json.loads(file.read_text(encoding='utf-8'))==report,'Results differ: '+name
    else:
        if (W/'SHA256SUMS.txt').exists():raise ValueError('Missing packaged output')
        file.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('PASS',name)
if __name__=='__main__':
    results=summarize(from_dta(sys.argv[1]))
    artifact('home_ceiling',results)
    for loc,data in results.items():
        r=data['unweighted']
        print(loc,r['totals'],r['eligible_by_intent'])
        for kind,val in r['ceiling'].items():print(kind,val)
        print('HCS',r['order']['HCS'])
        print('six orders: first, fallback, two items',[(k,v['first'],v['ask_then_fallback'],v['two_items']) for k,v in r['order'].items()])
        wt=data['domestic_millionths']
        print('weighted % of people with an intention',[[round(100*k[a]/wt['totals']['positive'],3) for a in ('first','one_question')] for k in wt['ceiling'].values()])
