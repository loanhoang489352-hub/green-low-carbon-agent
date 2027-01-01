"""Offline thesis replication checks. Run in Python 3.10+ without -O. No external I/O."""
from pathlib import Path
from math import comb, isclose
from collections import Counter, defaultdict
import json,csv,hashlib,sys,math
W=Path(__file__).resolve().parent
if not __debug__:raise RuntimeError('Checks require Python without -O.')
def obj(name):
    return json.loads((W/(name+'.json')).read_text(encoding='utf-8-sig'))
def rows(name):
    with (W/(name+'.csv')).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))
def close(a,b,tol=1e-9):assert math.isclose(a,b,rel_tol=tol,abs_tol=tol),(a,b)
def totals(data,key):return sum(int(r[key]) for r in data)
def confirm_manifest():
    path=W/'SHA256SUMS.txt'
    if not path.exists():
        print('No packaged manifest in this working directory. Checking results only.')
        return
    data=path.read_text(encoding='utf-8').splitlines()
    for entry in data:
        h,n=entry.split('  ',1)
        assert Path(n).name==n and not n.startswith('.')
        assert hashlib.sha256((W/n).read_bytes()).hexdigest()==h,n
    print('PASS integrity',len(data),'files')
def reassignment():
    m=obj('matching'); v=obj('matching_check')
    assert m['test_people']==721 and m['train_people']==1680 and m['masks']==comb(10,5)==252
    assert m['R']==4000 and m['boot_seeds']==[20261230,20261231] and m['prior']==2
    assert m['source_sha256']=='79f8f2f2653a0aa28a698c4942e5ac8d5c3d795006e3ee0e3accb63dc4f114cc'
    assert m['repeats_per_answer']==comb(9,5)==126 and m['heldout_yes']==2234
    table=m['by_count']
    for j,row in enumerate(v['count_table']):
        a=table[str(j)]
        for key,x in zip(v['criteria'],row):close(x,a[key])
        close(a['hits_C']-a['hits_B'],a['signed_gain'])
        assert a['occurrences']>=a['distinct_patterns']>=a['distinct_lists']
        if j in [0,5]:
            assert a['uses_different_list']==a['distinct_patterns']==a['no_match']==0
            close(a['hits_C'],a['hits_T']);close(a['hits_B'],a['hits_C'])
    for k,value in table['all'].items():close(value,sum(table[str(i)][k] for i in range(6)))
    for j,part in enumerate(v['block_tables']):
        p=m['by_block'][j]
        close(part[0],p['people']*252)
        for a,b in zip(part[1:],p['counts']):close(a,b)
    for col,k in enumerate(v['criteria']):
        close(v['total'][col],sum(row[col] for row in v['block_tables']))
        close(v['total'][col],table['all'][k])
    people,n,a,b,c,t=v['total']
    assert people==721*252 and n==2234*126 and (a,b,c)==(168237,167663,166856)
    assert v['literal_permutations']==4737 and v['nonconstant_list_cells']==3120
    close(t,165113.6339727142)
    for k,val in zip(['A','B','C','T'],[a,b,c,t]):close(val/n,m['point'][k])
    for row in [m['point'],*m['sensitivity'].values(),*m['additional_splits'].values()]:
        for l,r in [('C','T'),('T','B'),('C','B'),('B','A')]:
            close(row[l]-row[r],row[l+'_minus_'+r])
        close(row['C_minus_T']+row['T_minus_B'],row['C_minus_B'])
    for key,h in [('C_minus_T',30),('T_minus_B',0),('C_minus_B',6)]:
        col=[s[key] for s in m['additional_splits'].values()]
        assert len(col)==30 and sum(x>1e-10 for x in col)==h
        close(min(col),m['split_range'][key]['low']);close(max(col),m['split_range'][key]['high'])
    for k,expect in [('C_minus_T',[.62,.28,.83]),('T_minus_B',[-.91,-1.13,-.65]),('C_minus_B',[-.29,-.66,-.02])]:
        w=m['bootstrap'][k]
        assert [round(100*s,2) for s in [m['point'][k],w['q025'],w['q975']]]==expect
    # Two people with different positive choices. Randomization includes the identity permutation.
    y=[[1,0,0],[0,1,0]];r=[[1,0,1],[0,1,1]]
    from itertools import permutations
    count=lambda p:sum(y[i][j]*r[p[i]][j] for i in range(2) for j in range(3))
    assert sorted(count(p) for p in permutations(range(2)))==[0,2]
    close(sum(sum(q)*sum(t) for q,t in zip(zip(*y),zip(*r)))/2,1)
    print('PASS list reassignment: 721 people, 252 masks, XML donor pairs and frequency counts, 30 other splits')

def survey():
    raw=obj('external');chk=obj('external_check');d=raw['descriptive']
    hist=d['k_0_to_10']
    assert len(hist)==11 and sum(hist)==d['respondents']==2401 and sum(hist[1:10])==1557
    assert sum(j*n for j,n in enumerate(hist))==d['accepted']==7545
    assert 10*sum(hist)==d['choice_n']==24010
    for m in range(1,10):
        den=sum(n*comb(10-j,m)*(10-m) for j,n in enumerate(hist))
        num=sum(n*comb(10-j,m)*j for j,n in enumerate(hist))
        r=d['negative_history'][str(m)]
        assert r['matched']==den and r['missed']==num
        close(num/den,r['ratio']);close(num/(d['accepted']*comb(9,m)),r['lost_share_of_positive'])
        if str(m) in chk['confirmed']:assert [den,num]==chk['confirmed'][str(m)]
    close(sum(n*j/9 for j,n in enumerate(hist[:-1]))/sum(hist[:-1]),d['pair_weight_people'])
    assert d['pair_num']==29237 and d['pair_den']==148185
    reasons=d['reasons']['10']
    assert reasons['n']==695 and reasons['multi']==679 and reasons['both_cost_satisfied']==580
    assert reasons['marked'][8]==reasons['both_cost_satisfied']+reasons['cost_without_satisfied']
    assert chk['codes']['10']['multi']==679
    a=raw['main']
    assert (a['train'],a['test'],a['total'],a['positives'])==(1680,721,3605,1133)
    assert chk['refit']['5']['rank_invariant']==721
    close(chk['refit']['5']['brier'],a['brier']['joint'],1e-7)
    assert round(a['brier']['profile'],4)==.187 and round(a['brier']['joint'],4)==.1157
    assert a['zero_pos']==111 and a['zero_n']==278 and a['budget']==2215
    print('PASS survey',sum(hist),'respondents, 9 information levels, Brier %.6f to %.6f'%(a['brier']['profile'],a['brier']['joint']))
    al=obj('allocation_audit');sc=al['class'];floor=obj('floor')
    for k,v in sc.items():
        assert v['people']==721 and v['positive']==1133
        close(v['slots'],1442)
        for col in ('people','positive','slots','retained'):
            close(v[col],v['s0'][col]+v['s1plus'][col])
        if k in floor:close(v['retained'],floor[k]['observed'])
    for key,values in al['contrasts'].items():
        l,r=key.split('-')
        for d in '012':
            close((sc[l+d]['retained']-sc[r+d]['retained'])/1133,values[d][0])
            assert values[d][1]<=values[d][2]
        close(values['0'][0]-values['2'][0],values['0vs2'][0])
    diff=al['contrasts']['joint-profile']
    assert [round(diff[x][0]*100,2) for x in ['0','1','2','0vs2']]==[19.92,17.38,-.09,20.01]
    assert [round(t*100,2) for t in diff['0vs2'][1:]]==[16.91,23.35]
    assert sc['joint0']['no_exposure']==204 and sc['profile0']['no_exposure']==27
    close(sc['joint2']['retained'],676);close(sc['profile2']['retained'],677)
    close(al['contrasts']['joint-frozen']['2'][0],0.)
    assert len(al['repeat_details'])==30 and len(al['count_checks'])==30
    assert min(t['joint'] for t in al['count_checks'])==146 and max(t['joint'] for t in al['count_checks'])==288
    refit=obj('refit')
    assert refit['failed']==0 and refit['R']==4000
    for q,name in [('0','pooled'),('2','personal'),('0vs2','contrast')]:
        close(refit['comparisons'][name]['observed'],diff[q][0],1e-7)
    close(refit['comparisons']['brier']['observed'],a['brier']['joint']-a['brier']['profile'],1e-7)
    print('PASS 1442 slots, contrast %.4f pp, pooled and per-person checks, fixed fit + refit'%(100*diff['0vs2'][0]))
def opportunity_counts():
    import itertools,list_bounds
    cap=obj('capacity')
    survey=obj('allocation_audit')['class']
    for k in ['zero_history','has_positive','all_people']:
        z=cap[k];hist=z['histogram']
        assert sum(hist)==z['n'] and len(hist)==6
        assert sum(i*f for i,f in enumerate(hist))==z['positives']
        assert sum(min(i,2)*f for i,f in enumerate(hist))==z['cap']
        assert sum(z['hits_by_p'])==z['ordered']
        assert all(0<=h<=min(k,2)*f for k,(h,f) in enumerate(zip(z['hits_by_p'],hist)))
        close(.4*z['positives'],z['random'])
        assert z['any_hit']+z['missed_all']==z['n']-hist[0]
    pos=cap['all_people'];zero=cap['zero_history'];c=cap['components']
    assert pos['n']==721 and pos['positives']==1133 and pos['cap']==760
    assert (zero['positives'],zero['ordered'],zero['cap'],zero['profile'])==(111,90,105,90)
    assert cap['ceiling'][1]['upper']==cap['ceiling'][0]['upper']==1133
    for d,case in enumerate(cap['ceiling']):
        required=sum(max(0,d-i)*w for i,w in enumerate(pos['histogram']))
        assert case['obligatory_zeros']==required
        assert case['upper']==min(1442-required,pos['positives'])
        assert case['upper']+case['miss']==pos['positives']
    for tag,q in c.items():
        close(q['capacity']+q['qualification']+q['ordering']+q['hits'],1133)
        close(q['capacity'],373)
        if tag!='tier0_veto':
            close(q['hits'],survey[tag+'2']['retained'])
        else:
            close(q['hits'],survey['joint2']['s1plus']['retained'])
    assert [c[m]['hits'] for m in ['profile','joint','tier0_veto']]==[677,676,586]
    t=cap['comparison']
    close(t['both_slots']+t['removed'],1442);close(t['both_slots']+t['additions'],1442)
    assert t['better']+t['worse']+t['same_changed']==t['changed']==23
    assert t['positive_common']+t['positive_new']==676
    assert t['positive_common']+t['positive_removed']==677
    assert t['better']-t['worse']==-1
    same=cap['same_volume']
    for u in same.values():
        close(u['other_seats']+u['zero_seats'],1442)
        close(u['zero_history']+u['others'],u['total'])
    close(same['open']['total'],survey['joint0']['retained'])
    close(same['veto']['total'],932.75)
    close(same['open']['total']-same['veto']['total'],cap['main']['pooled_difference'])
    assert [round(x,2) for x in cap['conditional_intervals']['pooled_reopen']]==[-.56,2.11]
    rep=cap['splits']
    assert len(rep)==30 and sum(float(v['d1_capacity_gap'])>0 for v in rep)==4
    assert [sum(s(v['pooled_difference']) for v in rep) for s in [lambda x:x>0,lambda x:x<0,lambda x:x==0]]==[27,2,1]
    # Enumerate all small labelled menus and all feasible selections, including nonidentical people.
    checked=0
    for n,q in [(2,3),(3,2)]:
        for m in itertools.product(range(q+1),repeat=n):
            for d in range(q+1):
                for b in range(n*d,n*q+1):
                    u=min(sum(m),b-sum(max(d-x,0) for x in m))
                    best=max(sum(min(k,x) for k,x in zip(w,m)) for w in itertools.product(range(d,q+1),repeat=n) if sum(w)==b)
                    assert u==best
                    checked+=1
    print('PASS quota ceiling: %d enumerated test cases, 373 capacity losses and 84 ordering losses'%checked)
    print('PASS veto: 105 upper-bound losses, 90 extra hits with personal seats, 3.16 net with 1442 shared seats')
    limits=list_bounds.run()
    assert limits==obj('list_bounds')
    assert limits['limited']['2']['bounds_histogram']==[[-1,1,2],[0,0,134],[0,1,24]]
    print('PASS household list bounds for 160 decisions, two input conditions, three depths and all binary valuations')
def feedback():
    data=rows('scope_rows');schedule=obj('scope')
    assert len(data)==48 and len(set((r['case'],r['day']) for r in data))==48
    ages=defaultdict(list)
    for r in data:
        typ=r['case'];d=int(r['day'])
        truth=typ in ('context_on','long') or (typ=='dated' and 2<=d<=6)
        assert int(r['truth'])==truth
        ages[d].append(int(truth))
    assert sum(min(a.count(0),a.count(1)) for a in ages.values())==18
    for method,d in schedule['arms'].items():
        wrong_restore=sum(r['truth']=='1' and r[method]=='0' for r in data)
        wrong_block=sum(r['truth']=='0' and r[method]=='1' for r in data)
        assert [wrong_restore,wrong_block]==[d['wrong_restore'],d['wrong_block']]
    pri=rows('priorities')
    assert len(pri)==96 and all(r['expected']==r['actual'] for r in pri)
    for k,n,err,last in ((2,192,48,14),(3,2048,936,252)):
        a=rows('targeted'+str(k))
        assert len(a)==n
        assert len(set((r['seq'],r['withdraw_mask'],r['day'],r['guests']) for r in a))==n
        for r in a:
            seq=r['seq'].split('/');mask=int(r['withdraw_mask'])
            left=[t for i,t in enumerate(seq) if not (mask>>i)&1]
            assert len(left)==k-int(r['removed'])
            valid={'long':True,'dated':2<=int(r['day'])<=6,'once':False,'context':r['guests']=='1'}
            gold=any(valid[t] for t in left)
            assert gold==int(r['truth'])==int(r['identified'])
            assert int(r['last_survivor'])==(valid[left[-1]] if left else False)
            assert (int(r['release'])!=gold)==(bool(mask) and gold)
        assert sum(t['truth']!=t['release'] for t in a)==totals(a,'prior_pool_wrong')==err
        assert sum(t['truth']!=t['last_survivor'] for t in a)==last
        assert totals(a,'prior_top3_wrong')==totals(a,'prior_head_wrong')==totals(a,'ref_pool_wrong')==0
        assert sum(int(t['truth']) for t in a if 0<int(t['removed'])<k)==err
        print('PASS',k,'reasons,',n,'decisions, early restorations',err,'vs 0')
    ed=rows('edits_cases');spec=obj('edits_protocol')
    assert len(ed)==16
    for r in ed:
        rule=next(t for t in spec['pairs'] if t['name']==r['kind'])
        remaining={'none':'AB','remove_A':'B','remove_B':'A','all':''}[r['mode']]
        expected=''.join(str(int(any(rule[v][0]<=day<=rule[v][1] for v in remaining))) for day in spec['days'])
        assert expected==r['gold']==rule[r['mode']]==r['actual']
        for method,k in [('prior','frozen'),('actual','actual'),('wrong_id','opposite'),('latest','latest')]:
            assert sum(x!=y for x,y in zip(expected,r[k]))==int(r['err_'+method])
    assert [totals(ed,'err_'+k) for k in ('prior','latest','wrong_id','actual')]==[14,5,20,0]
    post=obj('edits')
    for k,v in [('post','001'),('facts_only','101'),('remove_at_day_2','100')]:
        assert post[k]==[v,v]
    print('PASS age-only minimum 18/48, same-type dates 14, 5, 20 and 0 errors out of 48')
def language():
    spec=obj('chain_protocol')
    rows_by_id={v['id']:v for v in rows('chain_events')}
    data=rows('chain_outcomes')
    assert len(rows_by_id)==60 and len(data)==240
    assert len(set((r['id'],r['turn'],r['day'],r['state']) for r in data))==240
    for r in data:
        t=rows_by_id[r['id']]
        assert all(t[k]==r[k] for k in ('domain','lex','action','intent'))
        gold=next(u[-1] for u in spec['intents'] if u[0]==r['intent'])
        i=spec['states'].index([r['turn'],int(r['day']),r['state']=='1'])
        assert gold[i]==int(r['truth'])
    for domain,overall in [('energy',(160,44,52,0,16)),('travel',(80,18,26,0,8))]:
        a=[r for r in data if r['domain']==domain]
        assert (len(a),*(totals(a,k) for k in ('full_error','limited_error','ref_error','limited_ref_error')))==overall
        summary=obj('chain')[domain]['total']
        for k,v in summary.items():
            if k in a[0]:assert v==totals(a,k)
    print('PASS 60 synthetic utterances, 240 component decisions')
    phrases=rows('phrases_both')
    p=[r for r in phrases if r['dataset']=='prior' and r['expected']!='none']
    t=[r for r in phrases if r['dataset']=='diagnostic' and r['expected']!='none']
    u=[r for r in phrases if r['dataset']=='diagnostic' and r['expected']=='none']
    assert (len(p),totals(p,'correct'))==(12,12)
    assert (len(t),totals(t,'correct'),totals(t,'standing_correct'))==(32,8,15)
    assert (len(u),totals(u,'correct'),totals(u,'standing_correct'))==(16,16,8)
    print('PASS 18 initial and 48 diagnostic goal statements')
def pools():
    from itertools import product
    samples=rows('case_inputs')
    assert len(samples)==102
    six=[a for a in samples if a['group']=='six']
    grid=[a for a in samples if a['group']=='grid']
    assert len(six)==6 and len(grid)==96
    assert all(not a['ac_temp_setting'] for a in six)
    def key(a):
        return tuple(sorted((k,v or '24' if k=='ac_temp_setting' else v) for k,v in a.items() if k not in ('case','group')))
    assert len({key(a) for a in grid})==96 and len({key(a) for a in six})==6
    pairs=[(a['case'],b['case']) for a in six for b in grid if key(a)==key(b)]
    assert pairs==[('beijing_3p_all','grid15')]
    def values(tag,case,filename):
        return [{k:v for k,v in r.items() if k!='case'} for r in rows(tag+'_'+filename) if r['case']==case]
    for f,n in [('pool',12),('metrics',3),('delete',32),('priors',16)]:
        a,b=values('six',pairs[0][0],f),values('grid',pairs[0][1],f)
        assert len(a)==n and a==b,(f,len(a),len(b))
    attrs=defaultdict(set)
    for a in rows('action_basis'):
        attrs[a['case']].add(a['id'])
    for t,s,expect in [('grid',grid,(576,384)),('six',six,(49,31))]:
        q=rows(t+'_pool')
        assert len(q)==len(s)*12
        check=set(product([a['case'] for a in s],['rule_v1','equal_weight','utility_v2'],['environment','money','easy','comfort']))
        assert {(r['case'],r['mode'],r['goal']) for r in q}==check
        base={}
        for r in q:
            orig=r['native_order'].split('/');fixed=r['fixed_order'].split('/')
            assert len(set(orig))==len(orig)==int(r['output'])
            assert len(set(fixed))==len(fixed)==int(r['pool'])
            assert base.setdefault(r['case'],set(fixed))==set(fixed)
            if t=='grid':assert set(fixed)==attrs[r['case']]
            assert set(orig)<=set(fixed) and set(fixed)-set(orig)==set(filter(None,r['removed'].split('/')))
            assert int(r['identical'])==int(set(orig)==set(fixed))
            if set(orig)==set(fixed):assert orig==fixed
            else:assert (r['mode'],r['goal'])==('rule_v1','comfort')
        native=[r for r in q if (r['mode'],r['goal'])==('rule_v1','comfort')]
        assert (totals(native,'pool'),totals(native,'output'))==expect
    print('PASS separate sets: 49 to 31 and 576 to 384. AC default 24: 1 shared configuration, 63 paired rows agree.')
def ranking():
    import sensitivity,single_axis
    attrs=rows('action_basis')
    assert len(attrs)==576 and len(set(v['case'] for v in attrs))==96
    for r in attrs:
        for k in ['cny','carbon']:assert int(r[k+'_available'])==int(bool(r[k]))
    assert all(int(v['difficulty'])==1 for v in attrs)
    assert single_axis.run()==obj('single_axis')
    results=sensitivity.main()
    assert results==obj('sensitivity')
    assert [r['common_outside'] for r in results[:4]]==[532]*4
    assert [r['common_change'] for r in results[:4]]==[20,16,32,32]
    assert [r['outside_change'] for r in results[:4]]==[20,40,64,160]
    deletions=rows('grid_delete')
    paths={(v['case'],v['goal'],v['item']):v for v in rows('path_check')}
    assert len(deletions)==len(paths)==2304
    counts=Counter()
    for v in deletions:
        t=paths[v['case'],v['goal'],v['drop']]
        assert all(t[k]=='True' for k in ('drop','same_pool','rank_same','done_equal'))
        assert t['order']==v['rescaled']
        old,h,new=[v[k].split('/') for k in ('original','anchored','rescaled')]
        assert old[int(v['position'])-1]==v['drop']
        assert h==[q for q in old if q!=v['drop']] and set(h)==set(new)
        inv=sum(new.index(a)>new.index(b) for i,a in enumerate(h) for b in h[i+1:])
        assert inv==int(v['inverted_pairs'])
        counts['pairs']+=inv;counts['any']+=bool(inv);counts['scale']+=int(v['scale_changed'])
        counts['first']+=h[0]!=new[0];counts['three']+=h[:3]!=new[:3]
        counts['same_first']+=old[0]==new[0];counts['same_top3']+=old[:3]==new[:3]
        if int(v['position'])>3:
            counts['out']+=1
            counts['outchanged']+=h[:3]!=new[:3]
            counts['members']+=set(h[:3])!=set(new[:3])
            if h[:3]!=new[:3]:assert v['drop']=='water_bathing_shorter'
    assert counts==dict(pairs=168,any=104,scale=400,first=24,three=92,same_first=1904,same_top3=1112,out=1152,outchanged=40,members=16),counts
    print('PASS 96 configurations, 2304 removals, 104 reorderings, 40/1152 outside top 3')
    print('PASS common subset n=532, cases changing the top three 20 / 16 / 32 / 32')
    Wm=3*5*52*9/1000
    electricity=lambda temp,eff:1000*Wm*4.186*temp/(3600*eff)
    E=electricity(25,.95)
    assert round(E,3)==214.808 and round(E*.5554,3)==119.304
    assert [round(Wm*4+E*p,2) for p in [.4883,.5469]]==[132.97,145.56]
    assert [round(electricity(20,1.),3),round(electricity(35,.85),3)]==[163.254,336.111]
    print('PASS conditional water, power, costs and indirect emissions only')
def households():
    from home_check import small_cases
    x=obj('home_ceiling')
    y=obj('home_check')
    assert small_cases()==y['cases']==581
    assert {c['sample'] for c in y['checks']}==set(x)=={'CN','DE'}
    for check in y['checks']:
        loc=check['sample']
        blob=x[loc]
        un=blob['unweighted']
        assert check['matched_rows']==un['totals']['total']
        marg=blob['marginals']
        assert all(sum(col.values())==check['matched_rows'] for col in marg)
        assert sum(v['3'] for v in marg[:3])==un['totals']['items']
        assert marg[3]['3']==un['totals']['no_switch']
        for name in ('unweighted','domestic_millionths'):
            d=blob[name]
            a=d['totals']; b=d['ceiling']; o=d['order']
            t=d['eligible_by_intent']
            assert [len(v) for v in t]==[1,2,3,4]
            assert a['total']==sum(map(sum,t)) and a['eligible']==a['total']-t[0][0]
            assert a['items']==sum(i*m for row in t for i,m in enumerate(row))
            assert a['positive']==sum(sum(row[1:]) for row in t)
            assert a['multiple']==sum(map(sum,t[2:]))
            assert a['mixed']==t[2][1]+t[3][1]+t[3][2]
            assert a['positive_multi']==sum(sum(row[1:]) for row in t[2:])
            assert a['items']-a['positive']==t[2][2]+t[3][2]+2*t[3][3]
            for typ in b.values():
                assert typ['first']<=typ['one_question']<=a['positive']
                assert typ['miss_first']==a['positive']-typ['first']
                assert typ['miss_one_question']==a['positive']-typ['one_question']
            for key in ['first','one_question']:
                assert b['coarse'][key]<=b['X'][key]<=b['Z'][key]
            assert len(o)==6
            for order,p in o.items():
                assert p['first']<=b['coarse']['first'] and b['Z']['first']<p['ask_then_fallback']<=b['coarse']['one_question']
                assert p['ask_count']==a['multiple'] and p['confirm_only_asks']==a['eligible']
                assert p['confirm_only_shows']==p['first']==a['eligible']-p['nonmatch_first']
                assert p['ask_then_fallback']==a['eligible']-p['nonmatch_after']
                assert p['two_items']+p['nonmatch_two']==a['eligible']+a['multiple']
                assert p['ask_then_fallback']<=p['two_items']<=a['items']
                assert o[order[1]+order[0]+order[2]]['ask_then_fallback']==p['ask_then_fallback']
                if name=='unweighted':
                    follow=check['by_order'][order]
                    assert follow['advantage_over_Z']==p['ask_then_fallback']-b['Z']['first']
                    assert 0<follow['advantage_over_Z']<=follow['adverse_possible']<=a['multiple']
                    assert follow['distinct_mentions']==a['eligible']+follow['switch_to_second']
                    assert p['ask_then_fallback']-p['first']<=follow['switch_to_second']<=a['multiple']
        a=un['totals']; b=un['ceiling']; o=un['order']
        reported=[a[i] for i in ('total','eligible','multiple','positive','items','mixed','no_switch','no_switch_positive')]
        reported.extend(b[j][k] for j in ['X','Z'] for k in ['first','one_question'])
        reported.extend(o['HCS'][k] for k in ('first','ask_then_fallback','two_items','nonmatch_after'))
        reported.extend([min(p['ask_then_fallback'] for p in o.values()),max(p['ask_then_fallback'] for p in o.values())])
        assert reported==({'CN':[1000,302,84,176,232,20,32,7,170,175,172,176,162,175,220,127,174,175],
                           'DE':[2000,915,352,450,571,106,480,96,416,446,424,448,379,441,525,474,441,446]}[loc])
    print('PASS household survey: two samples, grouped ceilings, direct confirmation, sensitivity and 581 toy cases')

def contact_budgets():
    from fractions import Fraction
    from mentions import value,minimum
    from mentions_check import allocate,test_small
    raw=obj('mentions')
    diag=obj('mentions_check')
    h=obj('home_ceiling')
    counter={d['sample']:d['by_order'] for d in obj('home_check')['checks']}
    assert diag['small_triples']==test_small()==1771
    for loc,blob in raw.items():
        unit=h[loc]['unweighted']
        n=unit['totals']['multiple']
        assert diag['samples'][loc]['budgets']==n+1
        assert len(blob['results'])==len(diag['samples'][loc]['orders'])==6
        reconstructed={}
        for kind,spec in blob['frontiers'].items():
            rates=[Fraction(a) for a,k in spec['segments']]
            assert rates==sorted(set(rates),reverse=True)
            blocks=[]
            for a,k in spec['segments']:
                hit=Fraction(a)*k
                assert hit.denominator==1 and 0<=hit<=k
                blocks.append((k,0,int(hit),True))
            dp=allocate(blocks)
            optimum=[value(spec,i) for i in range(n+1)]
            assert [spec['start']+v for v in dp]==optimum
            assert optimum[0]==unit['ceiling'][kind]['first']
            assert optimum[-1]==unit['ceiling'][kind]['one_question']
            reconstructed[kind]=optimum
        assert all(x<=z for x,z in zip(reconstructed['X'],reconstructed['Z']))
        for order,row in blob['results'].items():
            paired=unit['order'][order];B=row['extra']
            assert B==counter[loc][order]['switch_to_second']
            assert row['first']==paired['first'] and row['confirm']==paired['ask_then_fallback']
            uniform=Fraction(row['first'])+(row['confirm']-row['first'])*Fraction(B,n)
            assert uniform==Fraction(row['uniform'])<=reconstructed['X'][B]
            for k,claim in row['ceilings'].items():
                assert Fraction(claim['expected'])==reconstructed[k][B]
                assert Fraction(claim['gap'])==row['confirm']-reconstructed[k][B]
                need=next((i for i,r in enumerate(reconstructed[k]) if r>=row['confirm']),None)
                assert need==claim['minimum_to_match']==minimum(blob['frontiers'][k],row['confirm'])
        r=blob['results']['HCS']
        assert [r['extra'],r['uniform'],r['confirm']]+[j for k in ('X','Z') for j in
            (r['ceilings'][k]['expected'],r['ceilings'][k]['minimum_to_match'])]=={
            'CN':[33,'4679/28',175,'3296/19',65,'176',16],
            'DE':[235,'73989/176',441,'15399/35',253,'4024/9',123]}[loc]
        signs=[sum((Fraction(r['ceilings']['Z']['gap'])>0)-(Fraction(r['ceilings']['Z']['gap'])<0)==s
                   for r in blob['results'].values()) for s in (-1,0,1)]
        assert signs=={'CN':[6,0,0],'DE':[3,1,2]}[loc]
    print('PASS equal exposure: 85 + 353 integer budgets, two information sets and 1,771 checks')

def chapters():
    import ask,trees,anchors,restricted,pathcheck,demo
    pathcheck.check()
    demo.check()
    def check(name,v):
        assert json.loads(json.dumps(v,allow_nan=False))==obj(name),name
    print('Enumerating all unresolved states ...',flush=True)
    a=anchors.run()
    check('anchor_check',a)
    s=a['samples']['core-3']
    assert [s[n] for n in 'statuses exact_stop endpoint_premature full_count representative_count early_full early_representative'.split()]==[181440,17880,288,1289856,465680,421584,365788]
    print('PASS reconstructed orders and stability on 587520 states per depth',flush=True)
    r=restricted.run()
    check('restricted_checks',r)
    assert [r['sizes']['exact'+k] for k in ['11','10','01','00']]==[159728,8592,8544,4576]
    assert [r['cases']['k3'][k]['early'] for k in ['end','one','two','money','carbon','dual','all']]==[362880,404300,418912,365788,364636,365788,421584]
    print('PASS seven tests, single-coordinate versus joint classes',flush=True)
    h=ask.household()
    b=ask.exercise()
    check('asking',dict(survey=h,grid=b))
    t=trees.verify()
    check('ask_check',t)
    for i,expect in zip([2,3],[[24192,456,26288,26288],[72960,2160,123832,123864]]):
        name='native-k3-d'+str(i);x=b['main'][name];y=t[name]
        assert [x['states'],x['visible_wrong'],x['exact_queries'],y['greedy']]==expect
    print('PASS all fixed and varying references, exact query trees and EC-squared',flush=True)

if __name__=='__main__':
    confirm_manifest()
    chapters()
    survey()
    opportunity_counts()
    reassignment()
    households()
    contact_budgets()
    feedback()
    import replay
    replay.run()
    language()
    pools()
    ranking()
    import visibility
    v,h=visibility.run()
    assert [v[k][-1] for k in ['environment','money','easy','comfort']]==[36,32,12,0]
    assert h=={0:12,1:4,2:20,3:12}
    traces=obj('cross_release')
    assert len(traces['checks'])==30 and not traces['nonidentical']
    assert len(traces['file_differences'])==3 and traces['original']==obj('pinned')['release']
    validated=0
    for file,a in traces['checks'].items():
        assert a['same_bytes'] and a['reference']==a['repeat']
        if (W/file).exists():
            assert hashlib.sha256((W/file).read_bytes()).hexdigest()==a['reference']
            validated+=1
    print('PASS version check: 30 paired digests,',validated,'locally included files')
    print('PASS offline results. To refit the survey models from the public data see README.md.')

