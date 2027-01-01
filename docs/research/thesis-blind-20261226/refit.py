"""Post hoc two-sample respondent bootstrap. No response-level output."""
import external as e
import numpy as np
from scipy.special import expit
import json
# A full-rank design with 40 intercepts and five history indicators.
X=np.c_[np.repeat(np.eye(40),6,axis=0),np.tile(np.eye(6)[:,1:],(40,1))]
def fit(cell,answer):
    n=np.bincount(cell,minlength=240)
    a=np.bincount(cell,weights=answer,minlength=240)
    flat=n.reshape(40,6).sum(1)
    assert (flat>0).all()
    p=a.reshape(40,6).sum(1)/flat
    theta=np.zeros(45)
    for i in range(60):
        h=expit(X@theta)
        score=(a-n*h)@X
        if abs(score).max()<1e-8:break
        theta+=np.linalg.solve(X.T@((n*h*(1-h))[:,None]*X),score)
    assert abs(score).max()<1e-8
    return p,h,i+1,abs(score).max()
def retained(v,y):
    top=e.top(v.ravel(),2*len(y)).reshape(y.shape)
    q=np.round(v,10)
    b=np.partition(q,-2,axis=1)[:,-2,None]
    w=(q>b); tie=(q==b)
    within=w+tie*((2-w.sum(1))/tie.sum(1))[:,None]
    assert abs(top.sum()-2*len(y))<1e-9 and np.allclose(within.sum(1),2.)
    return np.array([((v-y)**2).mean(),(top*y).sum()/y.sum(),(within*y).sum()/y.sum()])
def generate(test,train,cell,y,baseline=False):
    p,h,steps,err=fit(cell[train].ravel(),y[train].ravel())
    t=cell[test];z=y[test]
    P,H=p[t//6],h[t];a=retained(P,z);b=retained(H,z)
    if baseline:return a,b,steps,err,P,H
    return np.r_[b-a,(b-a)[1]-(b-a)[2]],steps,err
def block_draws(b,base,seed):
    rnd=np.random.default_rng(seed)
    return np.concatenate([rnd.choice(ids,(e.R,len(ids))) for i in range(1,5) if len(ids:=np.flatnonzero((b==i)&base))],axis=1)
def run():
    b,x,y,_,_=e.load()
    tr,order=e.make_split(b,e.seed)
    ii=np.arange(len(b))[:,None]
    k=y[ii,order[:,:5]].sum(1,keepdims=True).astype(int)
    cell=((b[:,None]-1)*10+order[:,5:])*6+k
    yt=y[ii,order[:,5:]]
    a,j,_,_,P,H=generate(~tr,tr,cell,yt,True)
    ps,y1,*_=e.task(b,x,y,5,tr,order,extended=False)
    for m,p,t in [('profile',P,a),('joint',H,j)]:
        original=ps[m].reshape(-1,5)
        assert np.array_equal(y1,yt[~tr].ravel())
        assert np.max(abs(original-p))<1e-6
        assert np.max(abs(t-retained(original,yt[~tr])))<1e-7
    ss=e.seed+2,e.seed+3
    trains=block_draws(b,tr,ss[0]);tests=block_draws(b,~tr,ss[1])
    assert np.all(tr[trains]) and np.all(~tr[tests])
    assert trains.shape==(e.R,1680) and tests.shape==(e.R,721)
    baseline=np.r_[j-a,(j-a)[1]-(j-a)[2]]
    print('matched original, baseline',baseline,flush=True)
    results=[];steps=[];grad=[];failed=[]
    for i,(train,test) in enumerate(zip(trains,tests)):
        try:
            res,it,err=generate(test,train,cell,yt)
            results.append(res)
            steps.append(it);grad.append(err)
        except (AssertionError,np.linalg.LinAlgError):
            failed.append(i)
    if failed:
        print('nonconvergent draws',len(failed),failed[:20])
        raise RuntimeError('Check design. No draws dropped.')
    nm=['brier','pooled','personal','contrast']
    out=dict(R=e.R,failed=len(failed),seeds=ss,original_model=a,original_joint=j,max_iter=max(steps),max_gradient=max(grad),
             comparisons={q:dict(observed=baseline[h],quantiles=np.quantile(np.array(results)[:,h],[.025,.50,.975]),
              negative=sum(r[h]<-1e-10 for r in results),positive=sum(r[h]>1e-10 for r in results)) for h,q in enumerate(nm)})
    (e.W/'refit.json').write_text(json.dumps(out,indent=2,default=e.export,allow_nan=False),encoding='utf-8')
    print({k:v['quantiles'].round(6).tolist() for k,v in out['comparisons'].items()})
if __name__=='__main__':run()

