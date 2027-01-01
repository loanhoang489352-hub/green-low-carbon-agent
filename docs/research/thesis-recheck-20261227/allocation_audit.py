"""Secondary paired analysis following the internal reading. No new tuning.
The estimand is task retention, not a realized effect on behavior. All saved outputs aggregate.
"""
import external as e
import numpy as np
from floor import floor_model
from opportunities import export,within
import json
from scipy.special import expit
from math import comb
def models(b,X,y,z):
    tr,O=e.make_split(b,z)
    ps,yp,keep,K,prices,J=e.task(b,X,y,5,tr,O)
    Y=yp.reshape(-1,5)
    Yall=np.take_along_axis(y,O,axis=1);fullK=Yall[:,:5].sum(1)
    D=(b[:,None]-1)*10+O[:,5:]
    A=np.column_stack((np.eye(40)[D.ravel()],np.eye(6)[fullK.repeat(5),1:]))
    M=A[tr.repeat(5)];tar=Yall[tr,5:].ravel()
    beta=np.zeros(45)
    for _ in range(50):
        phat=expit(M@beta)
        step=np.linalg.solve(M.T@(M*(phat*(1-phat))[:,None]),M.T@(tar-phat))
        beta+=step
        if np.max(np.abs(step))<1e-10:break
    assert np.max(np.abs(step))<1e-8
    assert np.max(np.abs(expit(A[(~tr).repeat(5)]@beta)-ps['joint']))<1e-5
    ps['frozen']=expit(beta[:40][J.ravel()])
    relevant={k:np.round(ps[k],10).reshape(-1,5) for k in ['profile','joint','frozen','price_split','cell']}
    assert (np.argsort(relevant['joint'],axis=1)==np.argsort(relevant['frozen'],axis=1)).all()
    return b[~tr],relevant,Y,K
def report(P,Y,K,d):
    n=len(Y);w=within(P,d)
    assert np.all((w==0)|(w==1)),d
    eligible=w==0
    w[eligible]=e.top(P[eligible],(2-d)*n)
    assert np.isclose(w.sum(),2*n) and (w.sum(1)>=d).all()
    ties=(w>0)&(w<1);T=int(ties.sum());slots=round(w[ties].sum())
    positive=(Y*w).sum(1);definite=(((w==1)&(Y==1)).sum(1)>0)
    tied_positive=(ties&(Y==1)).sum(1)
    # All marginal ties are sampled uniformly without replacement from the full boundary tie group.
    den=comb(T,slots)
    poss=np.array([1 if a else 1-comb(T-int(h),slots)/den for a,h in zip(definite,tied_positive)])
    def grp(q):
        return dict(people=q.sum(),positive=Y[q].sum(),slots=w[q].sum(),retained=positive[q].sum(),
                    expected_reached=poss[q].sum(),no_exposure=(w[q].sum(1)==0).sum())
    return dict(grp(K>=0),s0=grp(K==0),s1plus=grp(K>0),tie_n=T,tie_slots=slots)
def run():
    b,X,y,*_=e.load();bt,p,Y,K=models(b,X,y,e.seed);n=len(Y)
    idx=e.boots(bt,e.seed+1);C=np.zeros((len(idx),n));np.add.at(C,(np.arange(len(idx))[:,None],idx),1)
    out={};draw={};rec={}
    for m,V in p.items():
        for d in range(3):
            tag=m+str(d);rec[tag]=report(V,Y,K,d)
            detail,draw[tag]=floor_model(V,Y,K,d,C)
            assert abs(detail['observed']-rec[tag]['retained'])<1e-6
    out['class']=rec;out['denominator']=int(Y.sum());out['contrasts']={}
    for a,c in [('joint','profile'),('joint','frozen'),('frozen','profile'),('price_split','profile'),('cell','profile'),('cell','joint')]:
        vals={};ci={}
        for d in map(str,range(3)):
            vals[d]=float((rec[a+d]['retained']-rec[c+d]['retained'])/Y.sum())
            ci[d]=draw[a+d]-draw[c+d]
        vals['0vs2']=vals['0']-vals['2'];ci['0vs2']=ci['0']-ci['2']
        out['contrasts'][a+'-'+c]={tag:[v,*e.ci(ci[tag])] for tag,v in vals.items()}
    print(out['contrasts']['joint-profile'],out['contrasts']['joint-frozen'],flush=True)
    repeated=[]; count_checks=[]; tied=[]
    for delta in range(1,31):
        _,ps,ys,ks=models(b,X,y,e.seed+delta)
        r={};z={};counts={'seed':e.seed+delta,
            'top2':int(np.any(within(ps['profile'],2)!=within(ps['joint'],2),axis=1).sum())}
        for m in ('profile','joint','frozen','cell'):
            for d in [0,1,2]:
                w=within(ps[m],d)
                if not np.all((w==0)|(w==1)):
                    tied.append((e.seed+delta,m,d))
                # Fractional tie at the floor, then proportional allocation among all residual
                # capacities at the cutoff. Tied items have identical scores, so the global
                # count at each score is constant for all realizations of the floor tie break.
                capacity=1-w
                if d<2:
                    flat=ps[m].ravel();idx2=np.argsort(-flat)
                    threshold=flat[idx2[np.searchsorted(capacity.ravel()[idx2].cumsum(),(2-d)*n-1e-8)]]
                    larger=ps[m]>threshold;eq=ps[m]==threshold
                    available=(2-d)*n-capacity[larger].sum()
                    w[larger]=1
                    w[eq]+=capacity[eq]*available/capacity[eq].sum()
                assert np.isclose(w.sum(),2*n) and (w.sum(1)>=d-1e-8).all()
                if d==0:counts[m]=int((w.sum(1)==0).sum())
                r[m+str(d)]=(ys*w).sum()/ys.sum()
        for a,c in [('joint','profile'),('joint','frozen'),('frozen','profile'),('cell','profile')]:
            z[a+'-'+c]=[r[a+str(d)]-r[c+str(d)] for d in range(3)]
            z[a+'-'+c].append(z[a+'-'+c][0]-z[a+'-'+c][2])
        repeated.append(z);count_checks.append(counts)
    out['count_checks']=count_checks;out['tied']=tied
    out['repeat_details']=repeated
    out['repeat_summary']={}
    for k in repeated[0]:
        z=np.array([a[k] for a in repeated])
        out['repeat_summary'][k]=dict(lo=z.min(0),median=np.median(z,0),hi=z.max(0),positive=(z>0).sum(0),negative=(z<0).sum(0))
    print(out['repeat_summary']['joint-profile'])
    (e.W/'allocation_audit.json').write_text(json.dumps(out,indent=2,default=export),encoding='utf-8')
if __name__=='__main__':run()

