"""Offline consistency checks on the recorded, anonymised controlled inputs.
These reconstruct decisions and aggregates. They do not launch the product.
Run with an optional original EIB archive to verify the cells from both formats.
"""
import json,math,re,sys,itertools
from collections import Counter,defaultdict
from ask import obj,rows
from anchors import ordercheck
STAGES=('无意向','意向','准备','行动','维持')
S='unplug_standby'
A='ac_temp_up_1c'
H='water_bathing_shorter'
T='fridge_temp_setting'
L='ac_clean_filter'
F='washer_full_load'
def same(a,b):
    assert math.isclose(a,b,rel_tol=1e-11,abs_tol=1e-11),(a,b)
def ctr(items,columns):
    q=Counter(tuple(r[k] for k in columns) for r in items)
    assert max(q.values())==1
    return len(q)
def survey(raw=None):
    import standby
    cells=[{k:v if k=='area' else int(v) for k,v in x.items()} for x in rows('standby_cells')]
    assert ctr(cells,'area H C G S'.split())==426
    if raw:
        from home_check import from_sheet
        from home_ceiling import from_dta
        labels=from_sheet(raw)
        assert labels==from_dta(raw)
        tally=defaultdict(lambda:[0,0])
        for loc,sample in labels.items():
            for (h,c,s),g,w in sample:
                cell=tally[loc,h,c,g,s]
                cell[0]+=1;cell[1]+=w
        assert tally=={tuple(r[k] for k in 'area H C G S'.split()):[r['n'],r['w']] for r in cells}
        print('PASS original survey, coded Stata and independent Excel labels, 426 cells')
    prepared=obj('standby')
    survey=obj('asking')['survey']
    for place in ['CN','DE']:
        people=[x for x in cells if x['area']==place]
        for col,prefix in [('n',''),('w','w_')]:
            got=standby.count(people,col)
            assert got==prepared[place][col]
            # Unweighted/weighted sums from disjoint joint cells. Do not assume an agent was used.
            for perm in itertools.permutations('HCS'):
                order=''.join(perm)
                total=Counter()
                for x in people:
                    mask=[k for k in order if x[k] in (3,4)]
                    positive=[k for k in mask if x[k]==3]
                    nr=mask.index(positive[0])+1 if positive else len(mask)
                    for k,y in {'eligible':bool(mask),'intend':bool(positive),'no_topic':bool(mask and not positive),
                               'two_plus':len(mask)>1,'all':len(mask),'exact':nr,'one_lost':bool(positive and nr>1),
                               'S_option':('S' in mask),'S_selected':positive[:1]==['S'],
                               'asked_'+str(nr):1}.items():
                        total[k]+=y*x[col]
                assert all(survey[place][order].get(prefix+k,0)==v for k,v in total.items())
        ng=prepared[place]['n']
        rates=prepared[place]['w']
        r=survey[place]['SCH']
        expected=([5,12],[8,6],[12,13],[1,5],[3,3],[15,13]) if place=='CN' else ([47,119],[22,62],[60,132],[9,49],[44,99],[90,153])
        assert tuple(ng['transfer'][v][:2] for v in ('H','C','HC_any','HC_both','G','any'))==expected
        assert [ng['ambiguity']['HCG'][k] for k in ('groups','both','ambiguous','minimum')]==(
            [40,7,47,8] if place=='CN' else [74,50,380,102])
        assert [r[k] for k in 'eligible two_plus intend all exact one_lost asked_1 asked_2 asked_3'.split()]==(
            [302,84,176,406,334,7,276,20,6] if place=='CN' else [915,352,450,1372,1168,36,715,147,53])
        tests=[round(100*rates['transfer']['HC_any'][i]/rates['counts'][2+i],2) for i in [0,1]]
        tests.extend(round(100*(1-r[t+'exact']/r[t+'all']),2) for t in ('','w_'))
        assert tests==([16.19,50.01,17.73,17.82] if place=='CN' else [24.68,61.57,14.87,16.26]),tests
        ns=[q['exact'] for q in survey[place].values()]
        assert [min(ns),max(ns)]==([334,341] if place=='CN' else [1168,1208])
        print('PASS',place,'Q15/16, all six fixed orders, eligible and read counts',r['eligible'],r['exact'])
def habits():
    a=rows('standby_input')
    assert ctr(a,['lex','intent','step'])==80
    for r in a:
        x,i,t=int(r['lex']),int(r['intent']),r['step']
        v=r['rank'].split()
        for what,field in [(S,'place'),(A,'control')]:
            assert int(r[field])==(v.index(what)+1 if what in v else 0)
        denied=(i in (1,5,6) and t=='write') or (i in (1,5) and t=='later')
        assert (S not in v)==(x==1 and denied),(x,i,t)
        assert (A not in v)==(x==4 and denied)
        if S in v:assert v[1]==S
        if x==1:
            assert (S in r['habits'])==(i==1 and denied)
            assert (S in r['excluded'])==(i in [5,6] and denied)
    b=rows('registration')
    assert ctr(b,['grid','tv','light','status'])==1152
    pairs=defaultdict(dict)
    for r in b:
        y,tv=int(r['light']),int(r['tv'])
        v=r['rank'].split()
        assert (S in v)==bool(r['status']=='none' and y)
        if S in v:
            assert int(r['place'])==v.index(S)+1
            assert float(r['kwh'])==round(100*int(r['size'])/6,3)
            pairs[int(r['grid'])][tv]=r
    assert len(pairs)==96
    assert [sum(d[j]['place']=='1' for d in pairs.values()) for j in [0,1]]==[56,64]
    assert [sum(d[0]['rank'].split()[:j]!=d[1]['rank'].split()[:j] for d in pairs.values()) for j in [1,3]]==[8,12]
    assert all(float(d[0]['kwh'])<float(d[1]['kwh']) for d in pairs.values())
    assert [float(pairs[15][j]['kwh']) for j in [0,1]]==[83.333,100]
    print('PASS 24 utterance sequences, 80 request steps, 1152 registrations, 8 head and 12 top-three changes')
def memory():
    a=rows('reason_bits')
    assert ctr(a,['action','first','second','withdraw','day','guest'])==384
    allowed=Counter()
    for r in a:
        active={'dated':2<=int(r['day'])<=6,'context':r['guest']=='1','long':True,'once':False}
        names=[r['first'],r['second']]
        left={'none':names,'first':names[1:],'second':names[:1],'all':[]}[r['withdraw']]
        must=any(active[t] for t in left)
        assert int(r['gold'])==int(r['bits'])==must==bool(int(r['stored']) & int(r['active']))
        assert int(r['native'])==int(bool(must and r['withdraw']=='none'))
        if must and not int(r['native']):allowed[r['action']]+=1
    assert allowed=={S:48,A:48}
    a=rows('reason_pair')
    assert ctr(a,['grid','goal','action'])==768
    b={(r['case'],r['goal'],r['removed']):r['sequence'].split() for r in rows('anchor_orders')}
    c=defaultdict(Counter)
    for r in a:
        x,y,k=r['allow'].split(),r['block'].split(),r['action']
        assert set(x)-{k}==set(y)
        tag='grid%02d'%int(r['grid'])
        assert x==b[tag,r['goal'],''] and y==b[tag,r['goal'],k if k in x else '']
        for f,m in [('present',k in x),('head',x[0]!=y[0]),('top3',x[:3]!=y[:3]),('set3',set(x[:3])!=set(y[:3]))]:
            assert int(r[f])==m
            c[k][f]+=m
    assert [[c[k][n] for n in ('present','head','top3')] for k in (A,S)]==[[192,0,80],[384,280,384]]
    print('PASS two-reason bit tables and paired lists for two actions',dict(c))
def source_values():
    weights=obj('weights')
    data=defaultdict(dict)
    for r in rows('action_basis'):
        data[r['case']][r['id']]=tuple(float(r[n]) if r[n] else None for n in ('cny','carbon'))+(float(r['comfort']),float(r['frequency']),int(r['difficulty']))
    return data,weights
def rerank(d,w):
    unit=[max(x[j] or 0 for x in d.values()) or 1 for j in [0,1]]
    return list(ordercheck(d,unit,[w[j] for j in ('cost','carbon','comfort','effort')]))
def valuation():
    b=rows('valuation_basis')
    assert ctr(b,['case','id'])==240
    f={(r['case'],r['id']):r for r in b}
    data,weights=source_values()
    for r in b:
        name,k=r['case'],r['id']
        amt,kg=data[name][k][:2]
        assert amt==float(r['original']) and kg==float(r['kg'])
        e,w=map(float,(r['kwh'],r['water_cost']))
        assert float(r['p1'])==round(.4883*e+w,2)
        assert float(r['p2'])==round(.5383*e+w,2)
        if int(name[-2:])<=24:
            assert amt==round(.5969*e+w,2) and abs(round(e*.5554,3)-kg)<.0011
        if k==H:same(e,w*250*4.186*25/3600/.95)
    q=rows('valuation_path')
    assert ctr(q,['case','goal','setting'])==576
    bins=defaultdict(Counter)
    for r in q:
        name,typ=r['case'],r['setting']
        d=data[name].copy()
        w=weights[r['goal']]
        x,y=r['old'].split(),r['new'].split()
        assert x==rerank(d,w)
        if typ=='standby_unverified':d[S]=(None,None)+d[S][2:]
        else:
            assert int(name[-2:])<=24
            for k,v in d.items():
                if (name,k) in f:d[k]=(float(f[name,k][typ]),)+v[1:]
                elif v[0] is not None:assert k==H and v[1] is None and v[0] in (9.36,28.08,46.8)
        assert y==rerank(d,w)
        b=bins[typ];b['all']+=1;b['head']+=x[0]!=y[0];b['top3']+=x[:3]!=y[:3]
        b['set']+=set(x[:3])!=set(y[:3]);b['rank']+=x!=y
    assert [[bins[t][v] for v in ('all','head','set','top3','rank')] for t in ['p2','p1','standby_unverified']]==[
        [96,4,1,5,7],[96,4,2,6,12],[384,280,208,384,384]]
    print('PASS all 576 tariff and missing-attribute counterfactuals')
def priority():
    labels=dict(money='省钱',comfort='保持舒适',easy='少折腾',environment='减碳')
    data,weights=source_values()
    p=rows('priority_path')
    assert ctr(p,['sequence','step'])==480
    assert len(set(tuple(r[c] for c in ['base','task','turn','q','h']) for r in p))==96
    results=defaultdict(Counter);unwritten=Counter()
    for r in p:
        assert len({r['turn'],r['base'],r['task']})==3
        step=r['step'];goal=r['expected']
        assert goal==r[{'task':'task','next':'task','initial':'base','revisit':'base','turn':'turn'}[step]]
        w=json.loads(r['weights']);wref=json.loads(r['reference'])
        assert wref==weights[goal]
        x,y=r['rank'].split(),r['benchmark'].split()
        assert x==rerank(data['grid15'],w) and y==rerank(data['grid15'],wref)
        mismatch=labels[goal] not in r['message_title']
        if step in ['task','next'] and w!=wref:
            assert goal=='environment' and not r['read']
            assert (not r['written'])==(r['q']=='0')
            unwritten[step,r['q']]+=x[0]!=y[0]
        if step=='turn':assert mismatch==(r['h']=='0')
        g=results[step]
        g['n']+=1;g['title']+=mismatch;g['weights']+=w!=wref;g['head']+=x[0]!=y[0];g['rank']+=x[:3]!=y[:3]
    assert set(unwritten.values())=={8}
    for k,v in results.items():
        assert [v[q] for q in ('n','title','weights','head','rank')]==([96,24,24,16,16] if k in ['task','next'] else [96,48,0,0,0] if k=='turn' else [96,0,0,0,0]),v
    print('PASS priorities, 96 sequences, 480 titles, weights and actual action lists')
def stages():
    arr=rows('stage_path')
    assert ctr(arr,['grid','exclude','input'])==960
    evidence=defaultdict(list);base=defaultdict(dict)
    for r in arr:
        assert r['stage']==r['input']==r['post_stage'] in STAGES
        assert r['head']==r['rank'].split()[0] and r['root']==r['rank']==r['post_rank']
        assert r['post_show']==r['post_title']==r['post_exposed']=='1' and r['draft_exposed']=='0'
        assert r['actions']==r['post_actions']
        assert int(r['when_if'])==(r['stage'] in ('准备','行动'))
        assert (S not in r['rank'].split())==(r['exclude']=='1')
        evidence[r['grid'],r['exclude']].append(r)
        base[r['grid'],r['stage']][r['exclude']]=r
    assert len(evidence)==192
    count=0
    for rs in evidence.values():
        assert len(rs)==5
        for u,v in itertools.combinations(rs,2):
            assert all(u[key]!=v[key] for key in ('cue','post_top','kind'))
            assert all(u[key]==v[key] for key in ('actions','source','scores','rank','body','head','root'))
            count+=1
    assert count==1920
    assert sum(b['0']['head']!=b['1']['head'] for b in base.values())==56*5
    tests=rows('stage_controls');assert len(tests)==44
    for z in tests:
        k=z['case'];expected='意向'
        if k.startswith('dual_'):expected=k.split('_')[1]
        if k.startswith('overrides_'):expected=k.split('_')[-1]
        if k=='global':expected='维持'
        assert z['output']==expected and z['head']==H and z['shown']=='1'
    assert sum(z['case'].startswith('dual_') for z in tests)==25
    saved=rows('posterior')
    assert ctr(saved,['input'])==15
    for z in saved:
        s,f=int(z['success']),int(z['failure'])
        assert (s,f)==dict(three_yes=(3,0),three_no=(0,3),balanced=(3,3),duplicate=(1,0),replace=(0,1),one_day=(1,0),other_action=(1,0)).get(z['input'],(0,0))
        assert float(z['mean'])==round((2+s)/(4+s+f),4)
        assert int(z['cap'])=={'three_yes':3,'three_no':1}.get(z['input'],2)
    print('PASS 1920 stage pairs, 44 controls and 15 synthetic completion sequences')
def retrieval():
    q=obj('evidence_index');n=q['count'];assert n==811==len(q['length'])
    assert (q['n_sources'],q['k1'],q['b'])==(129,1.5,.75)
    mean=sum(q['length'])/n
    results={}
    for query,r in q['query'].items():
        terms=[]
        for token in re.findall(r'[\u4e00-\u9fff]+|[a-z0-9_.]+',query.lower()):
            if token[0]>='\u4e00' and len(token)>1:terms.extend(a+b for a,b in zip(token,token[1:]))
            else:terms.append(token)
        assert terms==r['terms']
        vals=defaultdict(float)
        for t in terms:
            seen=q['posting'][t]
            assert len({z[0] for z in seen})==len(seen)
            for j,tf in seen:
                norm=1.5*(.25+.75*q['length'][j]/mean)
                vals[j]+=math.log((n+1)/(len(seen)+.5))*2.5*tf/(tf+norm)
        top=sorted(vals,key=vals.get,reverse=True)[:5]
        names=['d%04d'%(j+1) for j in top]
        assert r['ids']==names,(query,r['ids'],names)
        for j,t in zip(top,r['scores']):same(vals[j],t)
        results[query]=names
    a=rows('evidence_path')
    assert ctr(a,['action','wording','stage','k','method'])==1000
    totals=defaultdict(Counter);swaps={}
    for r in a:
        text,st,k,method=r['question'],r['stage'],int(r['k']),r['method']
        act,num=int(r['action']),int(r['wording'])
        assert q['questions'][act-1][num-1]==text
        ask='TTM 行为改变'+('' if 'generic' in method else ' '+st)+'阶段'
        pure=results[text]
        if method=='technical':hits=pure[:k]
        elif method.startswith('joint'):hits=results[text+' '+ask][:k]
        else:hits=list(dict.fromkeys(pure[:k-1]+results[ask][:1]+pure))[:k]
        assert r['ids'].split()==hits
        tags={z for i in hits for z in q['tags'].get(i,[])}
        assert [int(r[z]) for z in ('tech','guide','joint')]==[act in tags,0 in tags,{0,act}<=tags]
        for col in ('tech','guide','joint'):totals[k,method][col]+=int(r[col])
        if method=='joint':swaps[k,act,num,st]=r['joint']
    for k,targ in ((3,[[50,0,0],[60,75,35],[54,86,40],[45,100,45],[45,100,45]]),
                   (5,[[55,0,0],[65,90,55],[61,100,61],[55,100,55],[55,100,55]])):
        assert [[totals[k,m][col] for col in ('tech','guide','joint')] for m in ['technical','joint_generic','joint','separate_generic','separate']]==targ
        flips=sum(swaps[depth,a,w,s]!=swaps[depth,a,w,STAGES[(STAGES.index(s)+1)%5]] for depth,a,w,s in swaps if depth==k)
        assert flips=={3:8,5:2}[k]
    print('PASS BM25 scores,',len(results),'unique tokenised queries, 1000 retrieval rows, pooled and rotated counts')
def check(raw=None):
    survey(raw)
    habits();memory();priority();stages();retrieval();valuation()
if __name__=='__main__':check(sys.argv[1] if len(sys.argv)>1 else None)
