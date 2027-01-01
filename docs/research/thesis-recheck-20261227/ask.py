"""Unanswered binary questions, an ordered output, and the exact stopping criterion.
Pure stdlib. Costs are protocol question counts, not behavior estimates."""
from pathlib import Path
import itertools,sys,csv,json,collections,hashlib,functools
from collections import Counter,defaultdict
W=Path(__file__).resolve().parent
if not __debug__:raise RuntimeError('Do not run this verification with -O.')
def rows(name):
    with (W/(name+'.csv')).open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))
def obj(name):
    return json.loads((W/(name+'.json')).read_text(encoding='utf8'))
def save(name,out):
    body=json.dumps(out,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n'
    target=W/(name+'.json')
    if '--write' in sys.argv:target.write_text(body,encoding='utf8')
    else:assert json.loads(body)==obj(name),name
def powers(seq,k):
    for n in range(k+1):yield from itertools.combinations(seq,n)
def solve(order,panel,top,scale=lambda ordering,pending:(),fixed=False):
    # Key is the set of revealed (or hypothetically) negative replies.
    # A branch may consult the unknown completions, never the hidden actual answer.
    key=tuple(panel)
    pools=tuple(tuple(order[tuple(x for i,x in enumerate(key) if mask&(1<<i))]) for mask in range(1<<len(key)))
    outputs=tuple(z[:top] for z in pools)
    @functools.lru_cache(None)
    def q(compatible,left):
        if all(outputs[j]==outputs[compatible[0]] for j in compatible):
            return 0,0,None
        opts=[]
        for i in left:
            sub=tuple(t for t in left if t!=i)
            a=q(tuple(t for t in compatible if t&(1<<i)),sub)
            b=q(tuple(t for t in compatible if not t&(1<<i)),sub)
            opts.append((len(compatible)+a[0]+b[0],1+max(a[1],b[1]),i))
        return min(opts)
    cases=tuple(range(len(pools)));indices=tuple(range(len(key)))
    tot,worst,initial=q(cases,indices)
    def test(method):
        log=[]
        def branch(possible,left,no,depth):
            uncertain={key[i] for i in left}
            visible=next((a for a in outputs[no] if a in uncertain),None)
            if method=='exact':
                i=q(possible,left)[2]
            else:
                node=visible
                if not node and method=='scale':
                    candidates=scale(pools[no],uncertain)
                    node=next((a for a in pools[no] if a in candidates),None)
                i=key.index(node) if node else None
            if i is None:
                for j in possible:
                    guess=outputs[no]
                    assert set(guess).isdisjoint(uncertain)
                    log.append((j,depth,guess!=outputs[j],set(guess)!=set(outputs[j]),guess[0:1]!=outputs[j][0:1],no))
                return
            reduced=tuple(t for t in left if t!=i)
            branch(tuple(j for j in possible if not j&(1<<i)),reduced,no,depth+1)
            branch(tuple(j for j in possible if j&(1<<i)),reduced,no|(1<<i),depth+1)
        branch(cases,indices,0,0)
        log.sort()
        assert [z[0] for z in log]==list(cases)
        return log
    exact=test('exact')
    assert all(not r[2] for r in exact) and sum(r[1] for r in exact)==tot and max(r[1] for r in exact)==worst
    logs={'exact':exact,'visible':test('visible')}
    if not fixed:logs['scale']=test('scale')
    return logs,outputs,initial
def exercise():
    weights=obj('weights')
    attr=defaultdict(dict)
    for a in rows('action_basis'):
        def proper(k):return float(a[k]) if int(a[k+'_available']) else None
        attr[a['case']][a['id']]=(proper('cny'),proper('carbon'),float(a['comfort']),float(a['frequency']),int(a['difficulty']))
    sealed=defaultdict(dict)
    for x in rows('ask_orders'):
        k=(x['case'],x['goal'])
        gone=tuple(x['removed'].split())
        assert gone not in sealed[k]
        sealed[k][gone]=tuple(x['sequence'].split())
    assert len(attr)==96 and len(sealed)==96*4
    counts=Counter();summary=defaultdict(Counter); examples={};hist=defaultdict(Counter)
    for (name,goal),order in sorted(sealed.items()):
        val=attr[name];ids=sorted(val);n=len(ids)
        assert set(powers(ids,3))==set(order)
        w=[weights[goal][k] for k in ('cost','carbon','comfort','effort')]
        fixed={};allids=order[()]
        for block,expect in order.items():
            current=set(ids)-set(block)
            unit=[max([val[x][i] or 0 for x in current]) or 1 for i in [0,1]]
            def criteria(x):
                a,b,c,f,d=val[x]
                feat=[.20 if z is None else round(.25+.75*z/u,4) for z,u in zip([a,b],unit)]
                feat.extend([c,round(.55*[1,.65,.3][d-1]+.45*f,4)])
                total=round(sum(round(s*h,4) for s,h in zip(feat,w)),4)
                return (-total,int(a is None and b is None),d,x)
            assert tuple(sorted(current,key=criteria))==expect,(name,goal,block)
            fixed[block]=tuple(x for x in allids if x not in block)
            counts['rankings']+=1
        def scales(pool,pending):
            need=set()
            for i in (0,1):
                mx=max(val[x][i] or 0 for x in pool)
                match={x for x in pool if val[x][i]==mx}
                if mx>0 and match<=pending:need|=match
            return need
        for k,d in itertools.product([3,1],[2,3]):
            for panel in itertools.combinations(ids,d):
                query={z:v for z,v in order.items() if set(z)<=set(panel)}
                for frozen in [False,True]:
                    label=('fixed' if frozen else 'native')+f'-k{k}-d{d}'
                    s=summary[label]
                    logs,answer,first=solve(fixed if frozen else query,panel,k,scales,frozen)
                    s['instances']+=1;s['states']+=len(answer);s['all_queries']+=d*len(answer)
                    s['same_all']+=len(set(answer))==1
                    if 'unplug_standby' in panel:s['panels_with_standby']+=1
                    for method,records in logs.items():
                        num=sum(x[1] for x in records);bad=sum(x[2] for x in records)
                        change=sum(x[3] for x in records)
                        s[method+'_queries']+=num
                        s[method+'_wrong']+=bad;s[method+'_members']+=change;s[method+'_head']+=sum(x[4] for x in records)
                        s[method+'_panels_wrong']+=int(bool(bad))
                        s[method+'_worst']=max(s[method+'_worst'],max(x[1] for x in records))
                        for rec in records:hist[label+'-'+method][rec[1]]+=1
                        if bad:
                            assert method=='visible' and not frozen
                            if 'unplug_standby' in panel:s['visibility_wrong_with_standby']+=bad
                            if label not in examples or ('unplug_standby' in panel and 'unplug_standby' not in examples[label]['panel']):
                                examples[label]=dict(case=name,goal=goal,panel=list(panel),answers=answer,visible=records,
                                    scale=logs.get('scale'),exact=logs['exact'],first=first)
                    if frozen:
                        assert logs['visible']==logs['exact'] or all(x[1]==y[1] for x,y in zip(logs['visible'],logs['exact']))
                    else:
                        delta=sum(x[1]-y[1] for x,y in zip(logs['scale'],logs['exact']))
                        assert delta>=0
                        s['scale_more']+=delta>0
                        if delta and label+'-saving' not in examples:examples[label+'-saving']=dict(case=name,goal=goal,panel=list(panel),answers=answer,exact=logs['exact'],scale=logs['scale'],first=first)
    return dict(totals=counts,main=summary,hist=hist,examples=examples)

def household():
    cells=rows('standby_cells')
    out={}
    for place in ['CN','DE']:
        area={}
        for seq in itertools.permutations('SCH'):
            q=Counter();cache={}
            for row in cells:
                if row['area']!=place:continue
                key=tuple(k for k in seq if int(row[k]) in (3,4))
                if key not in cache:
                    dataset={drop:tuple(z for z in key if z not in drop) for drop in powers(key,len(key))}
                    logs,ans,_=solve(dataset,key,1,fixed=True)
                    cache[key]=(logs,ans)
                logs,ans=cache[key]
                idx=sum((1<<i) for i,z in enumerate(key) if int(row[z])==4)
                lookup=logs['exact'][idx][1]
                assert lookup==next((i+1 for i,z in enumerate(key) if int(row[z])==3),len(key))
                target=ans[idx]
                first=key[:1] if key and int(row[key[0]])==3 else ()
                for tag,mult in [('',int(row['n'])),('w_',int(row['w']))]:
                    def add(x,y):q[tag+x]+=int(y)*mult
                    add('n',1);add('eligible',len(key)>0);add('two_plus',len(key)>1);add('all',len(key));add('exact',lookup)
                    add('one',len(key)>0);add('intend',bool(target));add('one_lost',target!=first)
                    add('S_option','S' in key);add('S_selected',target==('S',));add('no_topic',bool(key) and not target)
                    add('asked_'+str(lookup),1)
            area[''.join(seq)]=q
        out[place]=area
    return out
if __name__=='__main__':
    h=household()
    result=exercise()
    save('asking',{'survey':h,'grid':result})
    print('exact query and reference rankings checked',result['totals'])
