"""Exploratory secondary analysis, independent of the prototype. Only aggregate results leave memory.
Source: J. Wiesenthal, J. Sagebiel & Ö. Yildiz (2026), Zenodo 10.5281/zenodo.22829058, CC BY 4.0.
Run with python -B external.py optional_path_to_Results_Survey_Final_Sample.xlsx
"""
import os
for t in ['OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS']: os.environ[t]='1'
import sys,hashlib,json,platform,math
from pathlib import Path
import numpy as np, openpyxl,scipy
from scipy.optimize import minimize
from scipy.special import expit
W=Path(__file__).resolve().parent
S=W.parents[2]/'.dev-run'/W.name if len(W.parents)>=3 else W
SRC=Path(sys.argv[1]) if len(sys.argv)>1 else S/'choices.xlsx'
seed=20261226
R=4000
def export(x):
    if isinstance(x,np.ndarray):return x.tolist()
    if isinstance(x,np.generic):return x.item()
    raise TypeError(repr(x))
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load():
    assert hashlib.md5(SRC.read_bytes()).hexdigest()=='1cb9a45ac61aaf950eb2db67ae2fa01f'
    w=openpyxl.load_workbook(SRC,data_only=True,read_only=True)
    rows=w['Sheet1'].values
    cols=list(next(rows)); sel=[cols.index(t) for t in ['i_NUMBER','block']+[f'choiceA{j}' for j in range(1,51)]+[f'ChoiceExp_C{j}A1' for j in range(1,11)]+['test_defaultA1']+[f'F7.2A{j}' for j in range(1,13)]]
    sub=np.array([tuple(row[j] for j in sel) for row in rows],object);w.close()
    n=len(sub);assert len(set(sub[:,0]))==n and None not in sub[:,0]
    b=sub[:,1].astype(int); X=sub[:,2:52].reshape(-1,10,5).astype(str)
    choices=sub[:,52:62].astype(float); assert set(np.unique(choices))=={1.,2.}
    y=(choices==1).astype(int); d=sub[:,62].astype(float)
    print('N',n,'total accept',y.sum(),'counter mismatch',sum(d!=10-y.sum(1)),'choice sets',len(np.unique(X.reshape(-1,5),axis=0)))
    assert np.array_equal(d,10-y.sum(1))
    assert all(len(np.unique(X[b==i],axis=0))==1 for i in range(1,5))
    rs=sub[:,63:].astype(float);r=rs==1
    print('reason codes',np.unique(rs,return_counts=True))
    return b,X,y,rs,r
def ci(samples):
    return np.quantile(samples,[.025,.975],axis=0)
def boots(b,seed=seed,R=R):
    # Independent sampling with replacement within each of the four respondent blocks.
    rng=np.random.default_rng(seed)
    idx=[np.where(b==j)[0] for j in np.unique(b)]
    return np.hstack([rng.choice(a,(R,len(a))) for a in idx])
def desc(b,y,rs,r):
    k=y.sum(1);n=len(k);a=k*(10-k);den=9*(10-k)
    hist=np.bincount(k,minlength=11)
    c={'respondents':n,'choice_n':y.size,'accepted':y.sum(),'blocks':np.bincount(b)[1:],
       'k_0_to_10':hist,'nonconstant':np.sum((k>0)&(k<10)),'pair_num':a.sum(),'pair_den':den.sum(),
       'pair_prob':a.sum()/den.sum(),'pair_weight_people':np.mean(k[k<10]/9),
       'pos_then_yes':(k*(k-1)).sum()/(k*9).sum(),'by_block':{},'reasons':{},'negative_history':{}}
    for j in np.unique(b):
        h=b==j
        c['by_block'][str(j)]=dict(n=h.sum(),kept=int((10-k[h]).sum()),accepted=k[h].sum(),nonconst=sum((k[h]>0)&(k[h]<10)),pair_num=a[h].sum(),pair_den=den[h].sum(),pair_prob=a[h].sum()/den[h].sum())
    ix=boots(b)
    c['pair_ci']=ci(a[ix].sum(1)/den[ix].sum(1))
    c['mixed_ci']=ci(((k>0)&(k<10))[ix].mean(1))
    c['reason_missing_by_stay']={str(i):[sum(k==10-i),int(np.sum(np.isfinite(rs[k==10-i]).any(1))),int(r[k==10-i].any(1).sum())] for i in range(11)}
    for j,z in [('7plus',k<=3),('10',k==0),('7-9',(k>0)&(k<=3))]:
        c['reasons'][j]=dict(n=z.sum(),filled=np.isfinite(rs[z]).sum(0),marked=r[z].sum(0),multi=(r[z].sum(1)>=2).sum(),zero=(~r[z].any(1)).sum(),both_cost_satisfied=(r[z,2]&r[z,8]).sum(),cost_without_satisfied=(~r[z,2]&r[z,8]).sum(),patterns=len(np.unique(r[z],axis=0)))
    # All history subsets of size m with no REC choices, paired with each remaining query once.
    for m in range(1,10):
        w=np.array([math.comb(10-int(q),m) for q in k])
        u=w*k;v=w*(10-m);rel=math.comb(10,m)
        c['negative_history'][str(m)]={'m':m,'matched':v.sum(),'missed':u.sum(),'ratio':u.sum()/v.sum(),
            'ci':ci(u[ix].sum(1)/v[ix].sum(1)), 'retained_fraction':1-v.sum()/(n*(10-m)*rel),
            'lost_share_of_positive':u.sum()/(k.sum()*math.comb(9,m)), 'people_possible':(w>0).sum()}
    return c
def one(v,n=None):
    return np.eye(n if n else int(np.max(v))+1)[v][:,1:]
def fit(A,y,T):
    A=np.column_stack([np.ones(len(A)),A]);T=np.column_stack([np.ones(len(T)),T])
    def obj(t):
        z=A@t; r=expit(z)-y
        return np.logaddexp(0,z).sum()-y.dot(z),A.T@r
    z=minimize(obj,np.zeros(A.shape[1]),jac=True,method='BFGS',options=dict(gtol=1e-6,maxiter=500))
    assert np.max(np.abs(z.jac))/len(y)<1e-6,(z.message,z.fun,np.max(np.abs(z.jac)))
    return expit(T@z.x)
def top(v,B):
    if B<=0: return np.zeros(len(v))
    if B>=len(v):return np.ones(len(v))
    u=np.round(v,10)
    t=np.sort(u)[-B]
    return (u>t).astype(float)+(u==t).astype(float)*(B-(u>t).sum())/(u==t).sum()
def make_split(b,seed):
    rng=np.random.default_rng(seed);is_tr=np.zeros(len(b),bool)
    for j in np.unique(b):
        h=np.where(b==j)[0];is_tr[rng.permutation(h)[:round(.7*len(h))]]=True
    order=rng.random((len(b),10)).argsort(axis=1)
    return is_tr,order
def task(b,X,y,m,train,order,mode='profiles',extended=True):
    ii=np.arange(len(b))[:,None];y0=y[ii,order[:,:m]];yt=y[ii,order[:,m:]]
    s=y0.sum(1); cols=order[:,m:];q=10-m
    j=(b[:,None]-1)*10+cols; task_j=j.ravel()
    X0=X[ii,order[:,:m]];Xt=X[ii,cols]
    A=one(task_j,40) if mode=='profiles' else np.concatenate([one(np.unique(X[:,:,i],return_inverse=True)[1].reshape(len(b),10)[ii,cols].ravel()) for i in range(5)],axis=1)
    H=one(s.repeat(q),m+1); y_vec=yt.ravel(); pt=train.repeat(q);test=~pt;ytv=y_vec[test]
    def logistic(D):
        return fit(D[pt],y_vec[pt],D[test])
    def price(e):
        return np.array([0 if u.startswith('nicht') else int(u.split()[0]) for u in e.ravel()]).reshape(e.shape)
    p0=price(X0[:,:,4]);p=price(Xt[:,:,4])
    def ecdf(v):
        return (v<=6).astype(float)
    near=ecdf(p0); z=(y0*near).sum(1)
    # Exploratory. Distinguish history at premiums <= 6% and >=9%, allowing two smoothed rates to interact with target price class.
    H2=np.column_stack([((z+1)/(near.sum(1)+2)).repeat(q),((s-z+1)/(m-near.sum(1)+2)).repeat(q)])
    G=np.column_stack([H2,H2*ecdf(p).reshape(-1,1)])
    preds={'constant':np.full(len(ytv),y_vec[pt].mean()),'profile':logistic(A),'history':logistic(H),'joint':logistic(np.c_[A,H])}
    preds['price_split']=logistic(np.c_[A,H,G])
    preds['zero_veto']=preds['joint'].copy()
    veto=(s[~train]==0).repeat(q)
    preds['zero_veto'][veto]=0.
    if extended:
        preds['raw_rate']=s[~train].repeat(q)/m
        if mode=='profiles':
            # A strong nonparametric comparison; smooth with two observations at the training task mean.
            joint=np.zeros((40,m+1)); counts=joint.copy()
            np.add.at(joint,(task_j[pt],s.repeat(q)[pt]),y_vec[pt])
            np.add.at(counts,(task_j[pt],s.repeat(q)[pt]),1)
            full=(joint+2*joint.sum(1,keepdims=True)/counts.sum(1,keepdims=True))/(counts+2)
            preds['cell']=full[task_j[test],s.repeat(q)[test]]
    return preds,ytv,~veto,s[~train],p[~train],j[~train]
def evaluate(b,X,y,seed,m=5,details=False):
    tr,order=make_split(b,seed)
    ps,Y,keep,K,P,J=task(b,X,y,m,tr,order,extended=details)
    nt=(~tr).sum();q=10-m; B=int(keep.sum())
    loss={k:((v-Y)**2).reshape(nt,q).mean(1) for k,v in ps.items()}
    atbud={k:top(v,B) for k,v in ps.items()}; atbud['zero_veto']=keep.astype(float)
    cover={k:(v*Y).sum()/Y.sum() for k,v in atbud.items()}
    out=dict(m=m,train=tr.sum(),test=nt,total=len(Y),positives=Y.sum(),budget=B,zero_n=(K==0).sum(),zero_pos=Y[~keep].sum(),brier={k:v.mean() for k,v in loss.items()},capture=cover)
    if not details:return out
    ix=boots(b[~tr],seed=seed+1);out['train_block']=np.bincount(b[tr])[1:];out['test_block']=np.bincount(b[~tr])[1:];out['unique_targets_in_test']=len(set(J.ravel()))
    out['brier_interval']={k:ci(v[ix].mean(1)) for k,v in loss.items()}
    out['paired_brier_diff']={};out['calibration']={}
    for a,c in [('joint','profile'),('joint','history'),('joint','zero_veto'),('joint','cell'),('price_split','joint'),('joint','raw_rate')]:
        z=loss[a]-loss[c];out['paired_brier_diff'][a+'-'+c]=[z.mean(),*ci(z[ix].mean(1))]
    for k in range(m+1):
        h=(K==k).repeat(q)
        out['calibration'][str(k)]=[int(h.sum()),int(Y[h].sum()),Y[h].mean(),ps['joint'][h].mean()]
    out['within']={};out['budget_curve']={}
    for k,pred in ps.items():
        sc=pred.reshape(nt,q)
        fracs=np.array([top(v,2) for v in sc])
        out['within'][k]=dict(selected_pos=(fracs*Y.reshape(nt,q)).sum(),capture=(fracs*Y.reshape(nt,q)).sum()/Y.sum())
        out['budget_curve'][k]=[top(pred,round(len(Y)*j/10)).dot(Y)/Y.sum() for j in range(11)]
    out['paired_within']={}
    for a,c in [('joint','profile'),('price_split','joint'),('joint','history')]:
        u=np.array([top(v,2) for v in ps[a].reshape(nt,q)])
        v=np.array([top(v,2) for v in ps[c].reshape(nt,q)])
        yy=Y.reshape(nt,q)
        z=((u-v)*yy).sum(1);den=yy.sum(1)
        out['paired_within'][a+'-'+c]=[z.sum()/den.sum(),*ci(z[ix].sum(1)/den[ix].sum(1)),int(np.any(np.abs(u-v)>1.e-7,axis=1).sum())]
    out['equal_budget_positives']={k:v.dot(Y) for k,v in atbud.items()}
    assert all(abs(v.sum()-B)<1e-6 for v in atbud.values())
    out['zero_veto_by_premium']={str(x):[int(((P.ravel()==x)&~keep).sum()),int(Y[(P.ravel()==x)&~keep].sum())] for x in np.unique(P)}
    out['sse_veto']=dict(n=int((~keep).sum()),loss_joint=((ps['joint'][~keep]-Y[~keep])**2).sum(),loss_veto=Y[~keep].sum())
    out['joint_profile_calibration_by_block']={str(j):[int(np.sum(b[~tr]==j)),loss['profile'][b[~tr]==j].mean(),loss['joint'][b[~tr]==j].mean()] for j in np.unique(b)}
    return out
def run():
    b,X,y,rs,r=load()
    D=desc(b,y,rs,r)
    T=evaluate(b,X,y,seed,details=True)
    cv={};order=make_split(b,seed)[1]
    for j in np.unique(b):
        pred,Y,keep,*_=task(b,X,y,5,b!=j,order,mode='attributes',extended=False)
        cv[str(j)]={'n':len(Y),'brier':{k:((v-Y)**2).mean() for k,v in pred.items()}}
    cv['weighted']={k:np.average([a['brier'][k] for a in cv.values()],weights=[a['n'] for a in cv.values()]) for k in pred}
    sens=[evaluate(b,X,y,seed,m=m) for m in [1,3,7]]
    repeats=[evaluate(b,X,y,seed+j) for j in range(1,31)]
    diff={k:np.round([row['brier']['joint']-row['brier'][k] for row in repeats],8) for k in ['profile','history','zero_veto','price_split']}
    out=dict(source='https://doi.org/10.5281/zenodo.22829058',sha256=digest(SRC),seed=seed,boot=R,versions=[platform.python_version(),np.__version__,scipy.__version__,openpyxl.__version__],descriptive=D,main=T,block_holdout=cv,history_length=sens,
    split_differences={k:[v.min(),np.median(v),v.max(),int(sum(v<0))] for k,v in diff.items()},splits=repeats)
    (W/'external.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,default=export,allow_nan=False),encoding='utf8')
    print(json.dumps({k:v for k,v in out.items() if k not in ['splits','descriptive','main']},default=export)[:900])
if __name__=='__main__':run()

