"""Post-hoc list reassignment check. Saves statistics only, never individual answers.
A = offer frequencies, B = conditional on count, C = exact pattern, T = mean of permutations of C within the same count.
Each evaluation respondent has 252 masks, not 252 independent observations.
"""
import external as e
import json
from itertools import combinations
from pathlib import Path
import numpy as np
from scipy.sparse import csr_matrix
from time import perf_counter
W=Path(__file__).resolve().parent
BITS=2**np.arange(10)
MASKS=np.array(list(combinations(range(10),5)))
TARGETS=np.array([[j for j in range(10) if j not in m] for m in MASKS])
K32=np.array([int(x).bit_count() for x in range(32)])
G=(np.arange(6)[:,None]==K32).astype(float)
assert len(MASKS)==252 and (np.bincount(TARGETS.ravel())==126).all()
METRICS=['A','B','C','T','C_minus_T','T_minus_B','C_minus_B','B_minus_A']
COMP=['occurrences','yes','hits_A','hits_B','hits_C','hits_T','no_match','only_one_person','distinct_patterns','distinct_lists','uses_different_list','signed_gain','match_support_lt5','mix_positives']
def div(n,d):return n/np.maximum(d,1)
def slots(z):
    """The five numerators in each cell have the same, positive denominator."""
    t=np.partition(z,3,axis=-1)[...,3:4]
    above=z>t
    ties=z==t
    return above+ties*((2-above.sum(-1,keepdims=True))/ties.sum(-1,keepdims=True))
def smoothed(a,k,lamb):
    # Ranking by (hits + lambda * marginal frequency)/(cell size + lambda)
    # Multiplying through by block size makes all tie checks exact on small integers.
    m=a.sum(1,keepdims=True)
    az=slots(m[:,:,:5])
    s=m[:,:,5:]
    base=m[:,:,:5]*lamb
    bz=slots(k[:,:,:5]*s+base)
    bz=np.where(k[:,:,5:]>0,bz,az)
    cz=slots(a[:,:,:5]*s+base)
    cz=np.where(a[:,:,5:]>0,cz,bz[:,K32,:])
    assert np.array_equal(cz[:,[0,-1],:],bz[:,[0,-1],:])
    return az,bz,cz
def weights(block,y,rep):
    """Global multiplicities. Same train/test draw used for every mask."""
    keys=(block-1)*1024+y@BITS
    codes,index=np.unique(keys,return_inverse=True)
    index=index.ravel()
    tr,_=e.make_split(block,e.seed)
    assert tr.sum()==1680 and (~tr).sum()==721
    nrows=31+rep
    num=len(codes)
    def wrt(selected,seed):
        out=np.zeros((nrows,num),float)
        if rep:
            draws=e.boots(block[selected],seed,rep)
            ix=index[selected]
            for r,row in enumerate(draws,31):
                out[r,:]=np.bincount(ix[row],minlength=num)
        return out
    train=wrt(tr,20261230)
    test=wrt(~tr,20261231)
    for j in range(31):
        is_train,_=e.make_split(block,e.seed+j)
        train[j]=np.bincount(index[is_train],minlength=num)
        test[j]=np.bincount(index[~is_train],minlength=num)
    assert (train.sum(1)==1680).all() and (test.sum(1)==721).all()
    answers=((codes[:,None] & BITS)!=0).astype(int)
    assert np.array_equal(answers[index],y)
    return codes//1024+1,answers,train,test
def selector(h,tar):
    # For each pattern use the same row of 5 withheld answers and one person count.
    R=np.nonzero(np.column_stack([tar,np.ones(len(tar),int)]))
    return csr_matrix((np.ones(len(R[0])),(6*h[R[0]]+R[1],R[0])),shape=(32*6,len(tar)))
def mdots(X,Y):return np.einsum('hij,hij->h',X,Y)
def rowmetrics(a,k,p,q,lamb,audit):
    A,B,C=smoothed(a,k,lamb)
    n=p[:,:,5:];t=p[:,:,:5]
    # sum of item exposures from C fixed per group, averaged over all bijections including identity
    T=div(G@(C*n),q[:,:,5:])
    M=np.column_stack((t.sum((1,2)),mdots(t.sum(1,keepdims=True),A),mdots(q[:,:,:5],B),mdots(t,C),mdots(q[:,:,:5],T)))
    if audit is not None:
        y=q[0,:,:5];ng=q[0,:,5]
        pc=p[0,:,5];dc=C[0];zc=dc[n[0,:,0]>0]
        assert np.allclose(zc.sum(1),2) and np.allclose(T[0].sum(1),(ng>0)*2)
        assert np.allclose((G@(dc*pc[:,None])),T[0]*ng[:,None])
        mix=np.zeros(6);mix_y=np.zeros(6);dl=np.zeros(6)
        for g in range(6):
            chosen=(K32==g)&(pc>0)
            if chosen.sum()>1:
                mix[g]=ng[g];mix_y[g]=y[g].sum()
                if (np.ptp(dc[chosen],axis=0)>1e-12).any():dl[g]=ng[g]
        # signed_gain is the number of retained positives above B for this cell (signed)
        diff=(abs(dc-B[0,K32])>1e-10).any(1)
        m=np.column_stack((ng,y.sum(1),(y*A[0]).sum(1),(y*B[0]).sum(1),
             G@(t[0]*dc).sum(1),(y*T[0]).sum(1),G@(pc*(a[0,:,5]==0)),(ng==1),mix,dl,
             G@(pc*diff),G@(t[0]*(dc-B[0,K32])).sum(1),G@(pc*(a[0,:,5]<5)),mix_y))
        audit+=m
        assert np.allclose(m[:,1:6].sum(0),M[0])
    return M
def vals(M):
    x=M[:,1:]/M[:,0:1]
    a,b,c,t=x.T
    v=np.column_stack((x,c-t,t-b,c-b,b-a))
    assert np.allclose(v[:,4]+v[:,5],v[:,6])
    return v
def summarise(v):
    return {k:float(r) for k,r in zip(METRICS,v)}
def table_by_count(audit):
    u=np.vstack((audit,audit.sum(0)))
    assert round(u[-1,0])==721*252 and np.allclose(u[[0,5],3],u[[0,5],4])
    assert np.allclose(u[[0,5],3],u[[0,5],5])
    return {k:dict(zip(COMP,row)) for k,row in zip(['0','1','2','3','4','5','all'],u)}
def main(b,y,R=4000):
    start=perf_counter()
    block,ans,train,test=weights(b,y,R)
    denom=126*(test@ans.sum(1))
    results={a:np.zeros((len(train) if a==2 else 1,5)) for a in [2,0,10]}
    audit=np.zeros((6,len(COMP)))
    blockwise=[]
    for bl in range(1,5):
        keep=block==bl
        Y=ans[keep]
        tr=train[:,keep].T.copy(order='C');te=test[:,keep].T.copy(order='C')
        assert np.ptp(tr.sum(0))==np.ptp(te.sum(0))==0
        curr=np.zeros((1,5))
        for H,J in zip(MASKS,TARGETS):
            h=Y[:,H]@BITS[:5];tar=Y[:,J]
            P=selector(h,tar)
            a=(P@tr).T.reshape(-1,32,6)
            p=(P@te).T.reshape(-1,32,6)
            k=G@a;q=G@p
            m=rowmetrics(a,k,p,q,2,audit)
            results[2]+=m
            curr+=m[:1]
            for lam in [0,10]:
                results[lam]+=rowmetrics(a[:1],k[:1],p[:1],q[:1],lam,None)
        blockwise.append(dict(block=bl,people=te[:,0].sum(),counts=curr[0],scores=summarise(vals(curr)[0])))
        print('completed block',bl,round(perf_counter()-start,1),'s',flush=True)
    assert np.allclose(results[2][:,0],denom)
    v=vals(results[2]);Q=v[1:31]
    out=dict(purpose='exploratory response-pattern matching; not field impact',source_sha256=e.digest(e.SRC),
        masks=252,repeats_per_answer=126,train_people=1680,test_people=721,main_seed=e.seed,prior=2,
        boot_seeds=[20261230,20261231],R=R,heldout_yes=int(denom[0]//126),
        totals=results[2][0],by_count=table_by_count(audit),by_block=blockwise,point=summarise(v[0]),
        sensitivity={str(pr):summarise(vals(r)[0]) for pr,r in results.items()},
        additional_splits={str(e.seed+n+1):summarise(row) for n,row in enumerate(Q)},
        split_range={k:dict(low=x.min(),high=x.max(),median=np.median(x),positive=int((x>1e-10).sum()),zero=int((abs(x)<=1e-10).sum())) for k,x in zip(METRICS,Q.T)})
    if R:
        out['bootstrap']={k:dict(q025=v1,median=v2,q975=v3) for k,(v1,v2,v3) in zip(METRICS,np.quantile(v[31:],[.025,.5,.975],axis=0).T)}
    return out
if __name__=='__main__':
    b,X,y,*_=e.load()
    out=main(b,y)
    print(out['point'],out['bootstrap'])
    (W/'matching.json').write_text(json.dumps(out,indent=2,default=e.export,allow_nan=False)+'\n',encoding='utf8')

