"""Independent OOXML counts, direct IRLS refit, and sensitivity with a common target set. Outputs aggregates only."""
import os
for k in ['OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS']:os.environ[k]='1'
import sys,zipfile,collections,itertools,math,json
from pathlib import Path
import numpy as np
from lxml import etree
W=Path(__file__).resolve().parent; S=W.parents[2]/'.dev-run'/W.name if len(W.parents)>=3 else W
raw=Path(sys.argv[1]) if len(sys.argv)>1 else S/'choices.xlsx'
data=json.loads((W/'external.json').read_text(encoding='utf8'))
d=data['descriptive'];test=data['main']; keys=['block']+[f'ChoiceExp_C{q}A1' for q in range(1,11)]+['test_defaultA1']+[f'F7.2A{q}' for q in range(1,13)]
with zipfile.ZipFile(raw) as z:
    L='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    strings=[''.join(item.itertext()) for item in etree.fromstring(z.read('xl/sharedStrings.xml'))] if 'xl/sharedStrings.xml' in z.namelist() else []
    out=[]
    for _,row in etree.iterparse(z.open('xl/worksheets/sheet1.xml'),tag=L+'row',events=('end',)):
        rr={c.attrib['r'].rstrip('0123456789'):(''.join(c.itertext()) if c.get('t')=='inlineStr' else c.findtext(L+'v')) for c in row.iter(L+'c')}
        if row.attrib['r']=='1':
            p={(strings[int(v)] if strings else v):k for k,v in rr.items() if v}
            idx=[p[x] for x in keys]
        else:out.append([int(float(rr[x])) for x in idx])
        row.clear()
a=np.asarray(out);b=a[:,0];y=2-a[:,1:11];N=len(b);rs=a[:,12:];status=a[:,11]
assert N==2401 and np.array_equal(status,(1-y).sum(1))
assert np.array_equal(d['k_0_to_10'],np.bincount(y.sum(1)))
pairs=[(int(np.sum((1-y[:,i])*y[:,j])),int(np.sum(1-y[:,i]))) for i in range(10) for j in range(10) if i!=j]
assert list(np.sum(pairs,axis=0))==[d['pair_num'],d['pair_den']]
totals={}
for m in (1,3,5,7,9):
    n=h=0
    for set0 in itertools.combinations(range(10),m):
        where=(y[:,set0]==0).all(1)
        n+=int(where.sum())*(10-m);h+=int(y[where].sum())
    assert (n,h)==(d['negative_history'][str(m)]['matched'],d['negative_history'][str(m)]['missed'])
    totals[m]=[n,h]
codes={}
for j in range(11):
    rr=rs[status==j];codes[j]=dict(n=len(rr),any98=int((rr==98).any(1).sum()),any90=int((rr==90).any(1).sum()),n_1or2=int(np.isin(rr,[1,2]).all(1).sum()),
                                      anymark=int((rr==1).any(1).sum()),multi=int(((rr==1).sum(1)>=2).sum()))
rng=np.random.default_rng(20261226)
train=np.zeros(N,bool)
for j in range(1,5):
    u=np.flatnonzero(b==j);train[rng.permutation(u)[:round(.7*len(u))]]=True
order=np.argsort(rng.random((N,10)),axis=1);yn=np.take_along_axis(y,order,axis=1)
def independently(m):
    h=yn[:,:m].sum(1)
    x=np.eye(40)[((b-1)[:,None]*10+order[:,5:]).ravel()]
    y5=yn[:,5:].ravel()
    z=np.repeat(train,5);n=~z
    A=np.column_stack([x,np.repeat(np.eye(m+1)[h][:,1:],5,axis=0)])
    th=np.zeros(A.shape[1]);M=A[z];tar=y5[z]
    for cnt in range(60):
        p=1/(1+np.exp(-M@th))
        delta=np.linalg.solve((M.T*(p*(1-p)))@M,M.T@(tar-p))
        th+=delta
        if np.linalg.norm(delta,np.inf)<1.e-10:break
    pred=1/(1+np.exp(-A[n]@th));brier=np.mean((pred-y5[n])**2)
    # Conditional upon the jointly fitted task coefficients, the person-specific shift preserves order.
    xx=(A[n]@th).reshape(-1,5);xx0=(x[n]@th[:40]).reshape(-1,5)
    invariant=np.all(xx.argsort(1)==xx0.argsort(1),axis=1)
    return {'brier':brier,'gradient':float(np.max(np.abs(M.T@(tar-p)))),'iterations':cnt+1,'Xcols':M.shape[1],
       'rank':int(np.linalg.matrix_rank(M)),'rank_invariant':int(invariant.sum()),'k0':int(sum(h[~train]==0)),
       'case_count':int(y5[n].sum()),'K_coefficients':th[40:].tolist(),
       'a0':float(th[:40].min()),'a1':float(th[:40].max()),'missed':int(yn[(~train)&(h==0),5:].sum())}
refit={m:independently(m) for m in [1,2,3,4,5]}
assert abs(refit[5]['brier']-test['brier']['joint'])<1e-7
assert refit[5]['missed']==test['zero_pos'] and refit[5]['rank_invariant']==test['test']
summary=dict(codes=codes,confirmed=totals,refit=refit)
(W/'external_check.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
print(codes[10],refit[5],[(k,round(v['brier'],6)) for k,v in refit.items()])

