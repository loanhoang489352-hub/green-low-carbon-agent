"""Post-hoc analysis of opportunities lost before, and during, selection.
Published inputs: Wiesenthal, Sagebiel & Yildiz, doi:10.5281/zenodo.22829058, CC BY 4.0.
No person-level information is exported. Labels are used only after forming both rankings.
"""
import external as e
from opportunities import within
import numpy as np
import json
def ceiling(y,d):
    """Highest count of observed yes responses under a per-person floor and Q=2N."""
    p=y.sum(1).astype(int)
    n=len(p); cap=2*n; h=p.sum()
    forced=np.maximum(d-p,0).sum()
    maxhit=min(h,cap-forced)
    # Different construction: fill the minimum by answer, then pool remaining entries.
    arranged=-np.sort(-y.astype(int),axis=1)
    chosen=arranged[:,:d].sum()+np.sort(arranged[:,d:].ravel())[::-1][:(2-d)*n].sum()
    assert maxhit==chosen
    return dict(d=d,obligatory_zeros=forced,upper=maxhit,miss=h-maxhit)
def analysis(b,x,y,seed,details=False):
    tr,perm=e.make_split(b,seed)
    ps,positive,_,s,_,_=e.task(b,x,y,5,tr,perm)
    weights={m:within(ps[m].reshape(-1,5),2) for m in ['joint','profile']}
    free=weights['joint'];simple=weights['profile'];veto=s==0
    shut=free.copy();shut[veto]=0.
    assert np.allclose(free.sum(1),2) and np.allclose(simple.sum(1),2)
    obs=positive.reshape(-1,5).astype(int)
    n=len(obs);p=obs.sum(1);h=p.sum();u=np.minimum(p,2)
    high=[ceiling(obs,d) for d in range(3)]
    assert high[2]['upper']==u.sum() and h>0
    cases={'tier0_veto':shut,'joint':free,'profile':simple}
    counts={m:(obs*a).sum(1) for m,a in cases.items()}
    base=counts['joint'];alt=counts['profile'];v=counts['tier0_veto']
    delta=base-v
    assert np.all(delta>=0) and np.all(delta<=u*veto)
    def describe(m):
        excluded=veto if m=='tier0_veto' else np.zeros(n,dtype=bool)
        available=u*(~excluded)
        capacity=p-u; qualification=u-available; ranking=available-counts[m]
        assert np.all(ranking>=-1.e-8)
        assert np.allclose(p-counts[m],capacity+qualification+ranking)
        return dict(slots=cases[m].sum(),hits=counts[m].sum(),missed=h-counts[m].sum(),
            capacity=capacity.sum(),qualification=qualification.sum(),ordering=ranking.sum())
    info=dict(n=n,positives=h,veto_people=veto.sum(),veto_positives=p[veto].sum(),
        lost_ceiling_from_veto=u[veto].sum(),direct_difference=delta.sum(),difference_pp=100*delta.sum()/h,
        ceiling_pct=100*u.sum()/h,profile_gap_pct=100*(u-alt).sum()/h,
        joint_gap_pct=100*(u-base).sum()/h,
        d1_capacity_gap=high[1]['miss'],d0_capacity_gap=high[0]['miss'])
    # Additional control: all 2n positions in use, no individual floor for either policy.
    nQ=2*n
    vfree=ps['joint'].reshape(n,5)
    filtered=vfree.copy();filtered[veto,:]=-1
    def pool(scores):
        w=e.top(scores.ravel(),nQ).reshape(n,5)
        assert np.isclose(w.sum(),nQ)
        return dict(total=(w*obs).sum(),zero_history=(w[veto]*obs[veto]).sum(),zero_seats=w[veto].sum(),
            others=(w[~veto]*obs[~veto]).sum(),other_seats=w[~veto].sum())
    aa=pool(vfree);bb=pool(filtered)
    assert bb['zero_seats']==0
    diff_units=aa['total']-bb['total']
    info.update(pooled_difference=diff_units,pooled_difference_pp=100*diff_units/h,
                pooled_gained=aa['zero_history'],pooled_displaced=bb['others']-aa['others'],
                zero_history_profile=alt[veto].sum(),zero_random=2*p[veto].sum()/5)
    if not details:return info
    # No within-row ties intersect the chosen cutoff on this split.
    assert all(np.isin(a,[0.,1.]).all() for a in weights.values())
    plus=free*(1-simple);minus=simple*(1-free);common=free*simple
    diff=base-alt
    assert np.array_equal(diff,((plus-minus)*obs).sum(1))
    assert ((diff>=-minus.sum(1))&(diff<=plus.sum(1))).all()
    assert np.all((diff!=0)<=np.any(free!=simple,axis=1))
    def tab(mask):
        return dict(n=int(mask.sum()),histogram=np.bincount(p[mask],minlength=6),
            positives=p[mask].sum(),cap=u[mask].sum(),ordered=base[mask].sum(),
            profile=alt[mask].sum(),random=2*p[mask].sum()/5,
            any_hit=(base[mask]>0).sum(),missed_all=((base[mask]==0)&(p[mask]>0)).sum(),
            hits_by_p=[base[mask&(p==k)].sum() for k in range(6)])
    compare=dict(changed=np.any(free!=simple,axis=1).sum(),
        better=(diff>0).sum(),worse=(diff<0).sum(),same_changed=((diff==0)&np.any(free!=simple,axis=1)).sum(),
        additions=plus.sum(),removed=minus.sum(),both_slots=common.sum(),positive_new=(plus*obs).sum(),
        positive_removed=(minus*obs).sum(),positive_common=(common*obs).sum())
    assert compare['changed']==23
    idx=e.boots(b[~tr],e.seed+1)
    yb=p[idx].sum(1)
    def ci(vec):
        return e.ci(100*vec[idx].sum(1)/yb)
    ci_pct={'ceiling':ci(u),'reopen':ci(delta),'qualification':ci(u*veto),
        'joint_gap':ci(u-base),'profile_gap':ci(u-alt),'joint_profile':ci(diff)}
    from opportunities import pooled
    assert np.min((~veto)[idx].sum(1))*5>=nQ
    control=pooled(vfree,obs,2,idx)-pooled(filtered,obs,2,idx)
    ci_pct.update(pooled_reopen=e.ci(control*100),ordered_minus_random=ci(delta-.4*p*veto))
    return dict(same_volume={'open':aa,'veto':bb},main=info,ceiling=high,components={m:describe(m) for m in cases},all_people=tab(p>=0),
        zero_history=tab(veto),has_positive=tab(~veto),comparison=compare,conditional_intervals=ci_pct)
def main():
    b,x,y,_,_=e.load()
    data=analysis(b,x,y,e.seed,True)
    reps=[analysis(b,x,y,e.seed+r) for r in range(1,31)]
    data['sensitivity']={k:[min(z[k] for z in reps),float(np.median([z[k] for z in reps])),max(z[k] for z in reps)] for k in reps[0]}
    data['splits']=reps
    print(json.dumps({k:v for k,v in data.items() if k!='splits'},default=e.export))
    (e.W/'capacity.json').write_text(json.dumps(data,indent=2,default=e.export,allow_nan=False),encoding='utf-8')
if __name__=='__main__':main()

