"""Matched budgets, after inspection of pooled and per-person results. Fixed fits."""
import external as e
from opportunities import export,within
import numpy as np,json
def floor_model(P,Y,K,d,C):
    P=np.round(P,10)
    n=len(P);B=2*n
    W=within(P,d)
    assert np.all((W==1)|(W==0)) and np.all(W.sum(1)==d)
    elig=W==0
    frac=W.copy()
    frac[elig]=e.top(P[elig],B-n*d)
    assert np.isclose(frac.sum(),B) and np.all(frac.sum(1)>=d)
    # Necessary and sufficient exchange / dual certificate of the linear program.
    lam=np.sort(P[elig])[-n*(2-d)] if d<2 else P.max()
    dual=lam*B
    for p in P:
        u=max(lam-np.sort(p)[-d],0.) if d else 0.
        dual+=np.maximum(0,p-lam+u).sum()-u*d
    assert abs(dual-(frac*P).sum())<1e-7
    fixed=(W*Y).sum(1)
    level,ij=np.unique(-P[elig],return_inverse=True)
    G=len(level); N=np.zeros((n,G));T=N.copy()
    people=np.repeat(np.arange(n),5-d)
    np.add.at(N,(people,ij),1);np.add.at(T,(people,ij),Y[elig])
    totals=C@N
    b=B-n*d
    avail=np.maximum(b-np.cumsum(totals,axis=1)+totals,0.)
    w=np.minimum(avail/np.maximum(totals,1.),1.)
    assert np.allclose((w*totals).sum(1),b)
    hits=C@fixed+(w*(C@T)).sum(1)
    ratio=hits/(C@Y.sum(1))
    q=frac.sum(1)
    return dict(d=d,expected=(frac*P).sum(),observed=(frac*Y).sum(),coverage=(frac*Y).sum()/Y.sum(),interval=e.ci(ratio),no_access=sum(q==0),excluded_with_yes=sum((q==0)&(Y.sum(1)>0)),full=sum(q==5),zero_slots=frac[K==0].sum(),zero_hits=(frac*Y)[K==0].sum(),n_tied=((frac>0)&(frac<1)).sum(),min_score=lam),ratio
def main():
    b,X,y,_,_=e.load();train,order=e.make_split(b,e.seed)
    ps,yp,keep,K,prices,J=e.task(b,X,y,5,train,order)
    Y=yp.reshape(-1,5);n=len(Y)
    idx=e.boots(b[~train],seed=e.seed+1)
    C=np.zeros((len(idx),n));np.add.at(C,(np.arange(len(idx))[:,None],idx),1)
    output={}; draws={}
    for a in ('profile','joint','price_split'):
        for d in range(3):
            output[a+str(d)],draws[a+str(d)]=floor_model(ps[a].reshape(-1,5),Y,K,d,C)
    for a,c in [('joint0','profile0'),('joint1','profile1'),('joint2','profile2'),('joint1','joint0'),('joint2','joint1')]:
        output[a+'-'+c]=dict(delta=output[a]['coverage']-output[c]['coverage'],ci=e.ci(draws[a]-draws[c]))
    assert output['joint0']['no_access']==204 and output['joint2']['observed']==676
    print(output['joint1'])
    (e.W/'floor.json').write_text(json.dumps(output,indent=2,default=export),encoding='utf8')
if __name__=='__main__':main()

