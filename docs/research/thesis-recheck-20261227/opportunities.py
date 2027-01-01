"""Post-hoc resource matching and conditional selection. No respondent-level output."""
import numpy as np
import external as e
import csv,json
from collections import Counter
from pathlib import Path
W=Path(__file__).resolve().parent
def export(o):
    return o.tolist() if hasattr(o,'tolist') else o
def within(V,k):
    return np.array([e.top(v,k) for v in V])
def pooled(V,Y,k,idx):
    # tabulate by unique scores, resample persons, recalculate marginal tie at every resample.
    u,ij=np.unique(-np.round(V.ravel(),10),return_inverse=True)
    n=len(Y); G=len(u); people=np.repeat(np.arange(n),5)
    N=np.zeros((n,G)); P=N.copy()
    np.add.at(N,(people,ij),1);np.add.at(P,(people,ij),Y.ravel())
    C=np.zeros((len(idx),n))
    np.add.at(C,(np.arange(len(idx))[:,None],idx),1)
    totals=C@N
    bp=k*n
    left=np.maximum(bp-np.cumsum(totals,axis=1)+totals,0.)
    w=np.minimum(left/np.maximum(totals,1.),1.)
    assert np.allclose((w*totals).sum(1),bp)
    return (w*(C@P)).sum(1)/Y.sum(1)[idx].sum(1)
def main():
    b,X,y,_,_=e.load();train,order=e.make_split(b,e.seed)
    ps,yp,keep,K,prices,J=e.task(b,X,y,5,train,order)
    ps['price_alone']=-prices.ravel()
    Y=yp.reshape(-1,5); n=len(Y); out={}
    idx=e.boots(b[~train],seed=e.seed+1)
    out['zero']={'n':sum(K==0),'any_yes':sum(Y[K==0].sum(1)>0),'count':np.bincount(Y[K==0].sum(1),minlength=6)}
    out['any_yes']=sum(Y.sum(1)>0)
    out['budget']={}
    for k in range(1,5):
        B=n*k;group={}; diff={}
        for a in ['profile','history','joint','price_split','cell','price_alone']:
            V=ps[a].reshape(-1,5)
            g=e.top(ps[a],B).reshape(-1,5)
            p=within(V,k)
            cnt=g.sum(1)
            vals={'pooled_hits':np.sum(g*Y),'within_hits':np.sum(p*Y),'no_slots':np.sum(cnt==0),'full_slots':np.sum(cnt==5),'no_for_positive':np.sum((cnt==0)&(Y.sum(1)>0)),'zero_exposure':np.sum(g[K==0]),'zero_hits':np.sum((g*Y)[K==0]),'win':sum(((p*Y).sum(1)>0)),'macro_within':np.mean(((p*Y).sum(1)/np.maximum(1,Y.sum(1)))[Y.sum(1)>0])}
            assert np.isclose(g.sum(),B) and np.allclose(p.sum(1),k)
            group[a]=vals
            if k==2 and a in ('profile','joint','price_split'):
                diff[a]=pooled(V,Y,k,idx)
                diff['within_'+a]=(p*Y).sum(1)[idx].sum(1)/Y.sum(1)[idx].sum(1)
        if k==2:
            out['delta']={a+'-'+c:e.ci(diff[a]-diff[c]) for a,c in [('joint','profile'),('price_split','joint'),('within_joint','within_profile')]}
        out['budget'][k]=group
    # compare all distinct outcomes within each respondent, with exact half credit for ties.
    valid=(Y[:,:,None]==1)&(Y[:,None,:]==0)
    out['people_with_both']=valid.any((1,2)).sum();out['pairs']=valid.sum()
    out['pair_order']={}
    for a,p in ps.items():
        q=np.round(p.reshape(-1,5),10)
        wins=q[:,:,None]-q[:,None,:]
        win=(wins>0).astype(float)+.5*(wins==0)
        out['pair_order'][a]=win[valid].mean()
    rows=list(csv.DictReader((W/'grid_delete.csv').open(encoding='utf-8-sig')))
    def rec(rs):
        return dict(n=len(rs),incorrect_shown_as_first=sum(int(q['position'])==1 for q in rs),incorrect_shown_in_3=sum(int(q['position'])<=3 for q in rs),changed_top3=sum(int(q['full_list3']) for q in rs),changed_first=sum(int(q['full_head']) for q in rs),indirect_hidden=sum(int(q['position'])>3 and int(q['indirect_list3']) for q in rs))
    out['propagation']={a:rec([r for r in rows if r['drop']==a]) for a in sorted({r['drop'] for r in rows})}
    out['ac_goals']={a:rec([r for r in rows if r['drop']=='ac_temp_up_1c' and r['goal']==a]) for a in sorted({r['goal'] for r in rows})}
    (W/'opportunities.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,default=export),encoding='utf8')
    print(out['zero'],out['delta'])
if __name__=='__main__':main()

