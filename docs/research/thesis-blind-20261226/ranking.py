"""Isolated evaluation of pool control, normalizer changes and rank displacement. No product changes."""
import itertools,tempfile,collections,json,statistics
from pathlib import Path
import mechanisms as m
from mechanisms import csvwrite,save,ROOT
goals=['environment','money','comfort','easy']
modes=['rule_v1','equal_weight','utility_v2']
hot={'ac_temp_up_1c','water_bathing_shorter','water_heater_temp_down','electric_heater_temp'}
def configs():
    for j,(city,n,w,h,t) in enumerate(itertools.product(['beijing','shanghai','guangzhou','chengdu'],[1,3,5],[0,1],[0,1],[24,26])):
        yield dict(user_id=f'grid{j+1:02}',city=city,family_size=n,home_size_sqm=90,monthly_electricity_bill=180,uses_gas=False,ac_temp_setting=t,
           appliances=['空调','冰箱','灯具']+(['洗衣机'] if w else [])+(['电热水器'] if h else []),
           shower_minutes=8.,shower_flow_lpm=9.,showers_per_person_week=5.,water_price_per_m3=4.)
def old_configs():
    import ast
    tree=ast.parse((ROOT/'docs/research/thesis-upgrade-20261217/run_benchmarks.py').read_text(encoding='utf8'))
    f=next(s for s in tree.body if getattr(s,'name','')=='run_table_5_2_rq2')
    c=next(ast.literal_eval(node.value) for node in f.body if isinstance(node,ast.Assign) and node.targets[0].id=='configs')
    for x in c:
        yield dict(**x,user_id=x['name'],shower_minutes=8.,shower_flow_lpm=9.,showers_per_person_week=5.,water_price_per_m3=4.)
def plan(cfg,prio='money',mode='utility_v2',**kwargs):
    h=m.Profile.from_dict(dict(**cfg,priority=prio,**kwargs))
    p=m.Planner(ranking_mode=mode).generate_plan(h)
    assert p.actions and len(p.actions)==len(set(a.id for a in p.actions))
    return p.actions
def ids(arr):return [a.id for a in arr]
def get(a,axis):
    return float(getattr(a,'estimated_saving_'+axis)) if 'estimated_saving_'+axis in a.quantified_fields else None
def comp(x,y):
    return [int(x[0]!=y[0]),int(x[:3]!=y[:3]),int(set(x[:3])!=set(y[:3])),int(x!=y)]
def rsrt(act,goal,mode='utility_v2'):
    res,_=m.score(act,priority=goal,ranking_mode=mode)
    return ids(res)
def maxima(act):
    return [max((get(a,axis) or 0 for a in act),default=0) or 1 for axis in ['cny','co2_kg']]
def independent(act,goal,anchor=None,prior=.20,weights=None):
    # Reconstruct score from raw fields; avoid reading output scores or ranks.
    ws=weights or list(m.scr.PRIORITY_WEIGHT_PRESETS[goal].values())
    mx=anchor if anchor else maxima(act)
    def key(a):
        x=[get(a,axis) for axis in ['cny','co2_kg']]
        rates=[round(.25+.75*min(1.,v/s),4) if v is not None else prior for s,v in zip(mx,x)]
        comfort=m.scr.ACTION_COMFORT_SCORES.get(a.id,.8)
        freq=m.scr.ACTION_FREQUENCY_EASE.get(a.id,.8)
        effort=round(.55*([1.,.65,.3][min(3,a.difficulty)-1])+.45*freq,4)
        val=round(sum(round(z*w,4) for z,w in zip(rates+[comfort,effort],ws)),4)
        return (-val,int(all(t is None for t in x)),a.difficulty,a.id)
    return ids(sorted(act,key=key))
def narr(arr):
    # Only raw action fields here. The saved personalization_rank belongs to the source pool (money);
    # the tested priority's before/after scores are serialized separately from the scoring result.
    return [dict(id=a.id,cny=get(a,'cny'),carbon=get(a,'co2_kg'),difficulty=a.difficulty) for a in arr]
def analyze(cfgs,filename):
    matched=[];native=[];removed=[]; examples={}; toggles=[]
    for cfg in cfgs:
        uid=cfg['user_id']; shared=plan(cfg,'money')
        pools={};cap=len(shared);raw=set(ids(shared))
        q={a.id for a in shared if (get(a,'co2_kg') or 0)>0}
        ci={a.id for a in shared if get(a,'co2_kg') is None and get(a,'cny') is None}
        if uid in ['grid01','grid13','grid15','beijing_3p_all']:examples['input_'+uid]=dict(profile=cfg,actions=narr(shared))
        for mode in modes:
            goals_out={}
            for goal in goals:
                full=plan(cfg,goal,mode)
                orig=ids(full);z=rsrt(shared,goal,mode)
                assert set(z)==raw
                native.append(dict(case=uid,mode=mode,goal=goal,pool=cap,output=len(orig),identical=int(set(orig)==raw),removed='/'.join(sorted(raw-set(orig))),native_order='/'.join(orig),fixed_order='/'.join(z)))
                if set(orig)==raw:assert orig==z
                goals_out[goal]=z
                if mode!='utility_v2':continue
                assert z==independent(shared,goal)
                for prior in [0,.2,.5,1.]:
                    alt=independent(shared,goal,prior=prior);c=comp(z,alt)
                    toggles.append(dict(case=uid,goal=goal,prior=prior,head=c[0],list3=c[1],set3=c[2],full=c[3],order='/'.join(alt)))
                for a in shared:
                    subset=[b for b in shared if b.id!=a.id]
                    if len(subset)<3:continue
                    lock=independent(subset,goal,anchor=maxima(shared))
                    assert lock==[b for b in z if b!=a.id]
                    dynamic=rsrt(subset,goal);assert dynamic==independent(subset,goal)
                    c=comp(lock,dynamic);full=comp(z,dynamic);z0=z.index(a.id)+1
                    inv=sum(int(dynamic.index(x)>dynamic.index(y)) for x,y in itertools.combinations(lock,2))
                    r=dict(case=uid,goal=goal,drop=a.id,position=z0,pool=cap,original='/'.join(z),
                        anchored='/'.join(lock),rescaled='/'.join(dynamic),scale_changed=int(maxima(shared)!=maxima(subset)),
                        full_head=full[0],full_list3=full[1],full_set3=full[2],indirect_head=c[0],indirect_list3=c[1],
                        indirect_set3=c[2],indirect_any=c[3],inverted_pairs=inv)
                    removed.append(r)
                    for tag,cond in [('outside3',z0>3 and c[1]),('outside1',z0>1 and c[0]),('shift',c[0]),('indirect',c[3])]:
                        if cond and tag not in examples:
                            examples[tag]=dict(row=r,profile=cfg,full=narr(m.score(shared,priority=goal)[0]),before=m.score(shared,priority=goal)[1].to_dict(),after=m.score(subset,priority=goal)[1].to_dict())
            env,easy,money,comfort=[goals_out[g] for g in ['environment','easy','money','comfort']]
            ec=comp(env,easy);mc=comp(env,money)
            matched.append(dict(case=uid,mode=mode,pool=cap,co2_n=len(q),top1=int(env[0] in q),co2_in3=len(set(env[:3])&q),easy_top=ec[0],easy_list3=ec[1],easy_set3=ec[2],money_top=mc[0],money_list3=mc[1],money_set3=mc[2],
                comfort_clean=int(not (set(comfort[:3])&hot)),comfort_top1_qual=int(comfort[0] in ci),eco_any_qual3=int(bool(set(env[:3])&ci)),comfort_any_qual3=int(bool(set(comfort[:3])&ci))))
    csvwrite(filename+'_pool',native);csvwrite(filename+'_metrics',matched)
    csvwrite(filename+'_delete',removed);csvwrite(filename+'_priors',toggles)
    def agg(rs,keys):return dict(n=len(rs),**{k:sum(r[k] for r in rs) for k in keys})
    def dropped(rs):
        return dict(**agg(rs,['scale_changed','full_head','full_list3','full_set3','indirect_head','indirect_list3','indirect_set3','indirect_any','inverted_pairs']),
            outside3=sum(r['position']>3 for r in rs),outside1=sum(r['position']>1 for r in rs),
            outside3shift=sum(r['position']>3 and r['indirect_list3'] for r in rs),
            outside1shift=sum(r['position']>1 and r['indirect_head'] for r in rs),
            unmasked=sum(not r['scale_changed'] and r['indirect_any'] for r in rs))
    out=dict(n=len(matched)//3,pool_sizes=dict(collections.Counter(r['pool'] for r in matched if r['mode']==modes[2])),
        native={mode:{g:agg([r for r in native if r['mode']==mode and r['goal']==g],['identical','pool','output']) for g in goals} for mode in modes},
        fixed={mode:agg([r for r in matched if r['mode']==mode],list(matched[0])[2:]) for mode in modes},
        removal={'total':dropped(removed),**{g:dropped([r for r in removed if r['goal']==g]) for g in goals}},
        by_action={a:dropped([r for r in removed if r['drop']==a]) for a in sorted(set(r['drop'] for r in removed))},
        prior={str(z):agg([r for r in toggles if r['prior']==z],['head','list3','set3','full']) for z in [0,.2,.5,1.]})
    save(filename,out);save(filename+'_examples',examples)
    print(filename,out['fixed']['utility_v2'],out['removal']['total'],list(examples),flush=True)
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='thesis-rank-',dir=ROOT/'.dev-run') as t:
        m.setup(Path(t));analyze(old_configs(),'six');analyze(configs(),'grid')

