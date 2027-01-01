"""Independent check using the Excel labels, not numeric Stata codes.
No spreadsheet engine required. Only six named columns are used. The solver
enumerates all yes/no decision trees, including suboptimal ones.
"""
from collections import Counter,defaultdict
from decimal import Decimal
from io import BytesIO
import itertools as it, re,sys,zipfile
from xml.etree import ElementTree as ET
from home_ceiling import member, BOOK, artifact, from_dta, summarize
NAMES=('H','C','S')
def from_sheet(source):
    with zipfile.ZipFile(member(source,'.xlsx',BOOK)) as z:
        ss=[''.join(t.itertext()).strip() for t in ET.fromstring(z.read('xl/sharedStrings.xml'))]
        sheet=z.read('xl/worksheets/sheet1.xml')
    def column(code):
        f=re.findall(rb'<c r="'+code.encode()+rb'(\d+)"([^>]*)>\s*<v>([^<]+)</v>',sheet)
        assert len(f)==30090 and all(int(n)==i for i,(n,_,_) in enumerate(f,1))
        assert all((b't="s"' in typ)==(code!='D' or int(n)<3) for n,typ,_ in f)
        return [ss[int(x)] if b't="s"' in typ else x.decode('ascii') for n,typ,x in f]
    cols=list(map(column,['D','F','EM','EN','EO','EP']))
    assert [c[0] for c in cols]==['wght1','country','q15r1','q15r2','q15r3','q16']
    def action(label):
        if 'systematically' in label:return 1
        if 'time to time' in label:return 2
        if 'soon' in label:return 3
        if 'not intend' in label:return 4
        assert 'applicable' in label
        return 5
    def provider(label):
        if 'already' in label:return 1
        if 'willing' in label:return 2
        if 'intend' in label:return 3
        assert 'applicable' in label
        return 4
    data={'CN':[],'DE':[]}
    for w,place,h,c,s,g in it.islice(zip(*cols),2,None):
        if place not in ('China','Germany'):continue
        unit=Decimal(w)*1000000
        assert abs(unit-round(unit))<Decimal("0.000001") and unit>0
        data[{'China':'CN','Germany':'DE'}[place]].append((tuple(map(action,[h,c,s])),provider(g),round(unit)))
    assert len(data['CN'])==1000 and len(data['DE'])==2000
    return data

def tree(cases):
    # Enumerate (asked, return if yes, return if no) for every feasible triple.
    # Each row of cases gives the set of the person's affirmative actions and mass.
    keys=sorted(set().union(*(s for s,_ in cases)))
    # The caller passes all eligible actions as a zero-weight set if needed.
    if not keys:return 0,0
    single=max(sum(w for s,w in cases if a in s) for a in keys)
    questioned=max(sum(w for s,w in cases if (a if q in s else b) in s)
                   for q,a,b in it.product(keys,repeat=3))
    return single,questioned

def optimum(rows,kind):
    blocks=defaultdict(list)
    for row,g,w in rows:
        past=tuple(('done' if kind=='coarse' and x in (1,2) else
                    'new' if x in (3,4) else str(x)) for x in row)
        key=(past,g if kind=='Z' else None)
        blocks[key].append(({a for a,x in zip(NAMES,row) if x==3},w))
    s=t=u=v=c=b=0
    for (past,_),people in blocks.items():
        candidates={a for a,x in zip(NAMES,past) if x=='new'}
        if not candidates:continue
        b+=1
        a1,a2=tree(people+[(candidates,0)])
        yes=sum(w for y,w in people if y)
        v+=yes>0
        c+=yes>a1
        s+=a1
        t+=a2
        u+=yes
    return dict(first=s,one_question=t,miss_first=u-s,miss_one_question=u-t,groups=len(blocks),
                active_groups=b,positive_groups=v,conflict_groups=c)

def check_counts(rows,result):
    freq=Counter()
    table=[[0]*(j+1) for j in range(4)]
    for row,g,w in rows:
        e=len([x for x in row if x not in (1,2,5)])
        y=sum(x==3 for x in row)
        table[e][y]+=w
        freq[g,y]+=w
    n=sum(map(sum,table))
    total=dict(total=n,eligible=n-table[0][0],multiple=sum(map(sum,table[2:])),
               positive=n-sum(r[0] for r in table),positive_multi=sum(sum(r[1:]) for r in table[2:]),
               mixed=sum(sum(r[1:-1]) for r in table),items=sum(sum(i*q for i,q in enumerate(r)) for r in table),
               no_switch=sum(freq[3,j] for j in range(4)),no_switch_positive=sum(freq[3,j] for j in range(1,4)))
    assert total==result['totals'] and result['eligible_by_intent']==table
    for k in ['X','Z','coarse']:
        assert optimum(rows,k)==result['ceiling'][k]
    extra={}
    for t in it.permutations(range(3)):
        key=''.join(NAMES[j] for j in t)
        first=both=direct=bad1=bad2=badf=swaps=losable=gainable=0
        for row,_,w in rows:
            options=[i for i in t if row[i] in {3,4}]
            if not options:continue
            y=options[0]
            if len(options)>1 and row[y]==4:
                chosen=options[1]
                swaps+=w
            else:chosen=y
            if len(options)>1:
                alt=y if chosen!=y else options[1]
                losable+=w*(row[chosen]==3 and row[alt]==4)
                gainable+=w*(row[chosen]==4 and row[alt]==3)
            if row[chosen]==3:direct+=w
            else:badf+=w
            if row[y]==3:first+=w
            else:bad1+=w
            for a in options[:2]:
                if row[a]==3:both+=w
                else:bad2+=w
        assert result['order'][key]==dict(first=first,ask_then_fallback=direct,two_items=both,
                ask_count=total['multiple'],nonmatch_first=bad1,nonmatch_after=badf,
                nonmatch_two=bad2,confirm_only_asks=total['eligible'],confirm_only_shows=first)
        gap=direct-result['ceiling']['Z']['first']
        assert not gainable
        extra[key]=dict(switch_to_second=swaps,distinct_mentions=total['eligible']+swaps,
                        adverse_possible=losable,advantage_over_Z=gap)
    return extra

def small_cases():
    from home_ceiling import oracle
    checked=0
    for size in range(4):
        acts=set(range(size))
        sets=[set(u) for n in range(size+1) for u in it.combinations(acts,n)]
        for count in [1,2,3,4]:
            for story in it.combinations_with_replacement(sets,count):
                rows=[(tuple(3 if j in sel else 4 if j<size else 1 for j in range(3)),1,i+1)
                      for i,sel in enumerate(story)]
                assert oracle(rows,'X')==optimum(rows,'X')
                checked+=1
    return checked

def run(source):
    source_a=from_sheet(source)
    source_b=from_dta(source)
    outcomes=summarize(source_b)
    artifact('home_ceiling',outcomes)
    verify=dict(cases=small_cases(),checks=[])
    for k,rows in source_a.items():
        # Compare six-column multisets in memory. No persistent identifiers used.
        assert Counter(rows)==Counter(source_b[k])
        for j in range(4):
            assert dict(Counter(str((*r,g)[j]) for r,g,_ in rows))==outcomes[k]['marginals'][j]
        info=check_counts([(r,g,1) for r,g,_ in rows],outcomes[k]['unweighted'])
        for a in info.values():assert 0<a['advantage_over_Z']<=a['adverse_possible']
        check_counts(rows,outcomes[k]['domestic_millionths'])
        verify['checks'].append(dict(sample=k,matched_rows=len(rows),by_order=info))
    artifact('home_check',verify)
    print('PASS sheet and DTA: cohorts, labels, counts, weights, ceilings, six orders,',verify['cases'],'small tests')
if __name__=='__main__':run(sys.argv[1])
