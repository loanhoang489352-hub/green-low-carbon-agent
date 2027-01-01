"""Second implementation. Uses respondent rows read from the original workbook XML.
Checks the point estimates via literal donor lists rather than the grouped sparse calculation.
No personal data or patterns are written to disk.
"""
from pathlib import Path
from itertools import combinations,permutations
from collections import defaultdict
import sys,os,hashlib,json,zipfile
for k in ['OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS']:os.environ[k]='1'
import numpy as np
from lxml import etree
W=Path(__file__).resolve().parent
S=W.parents[2]/'.dev-run'/W.name if len(W.parents)>=3 else W
def xml_rows(raw):
    assert hashlib.sha256(raw.read_bytes()).hexdigest()=='79f8f2f2653a0aa28a698c4942e5ac8d5c3d795006e3ee0e3accb63dc4f114cc'
    out=[]
    with zipfile.ZipFile(raw) as z:
        L='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
        strings=[''.join(x.itertext()) for x in etree.fromstring(z.read('xl/sharedStrings.xml'))] if 'xl/sharedStrings.xml' in z.namelist() else []
        for _,r in etree.iterparse(z.open('xl/worksheets/sheet1.xml'),events=('end',),tag=L+'row'):
            data={t.get('r').rstrip('0123456789'):(''.join(t.itertext()) if t.get('t')=='inlineStr' else t.findtext(L+'v')) for t in r.iter(L+'c')}
            if r.get('r')=='1':
                keys={(strings[int(t)] if strings else t):k for k,t in data.items() if t}
                col=[keys['block']]+[keys['ChoiceExp_C'+str(i)+'A1'] for i in range(1,11)]+[keys['test_defaultA1']]
            else:out.append([int(float(data[x])) for x in col])
            r.clear()
    a=np.array(out);block=a[:,0];Y=(a[:,1:-1]==1).astype(int)
    assert len(Y)==2401 and Y.sum()==7545 and (10-Y.sum(1)==a[:,-1]).all()
    return block,Y
def probs(s):
    # Each member of the cutoff tie has equal opportunity.
    v=np.round(s,10)
    cut=sorted(v,reverse=True)[1]
    take=v>cut
    return take+(v==cut)*((2-take.sum())/sum(v==cut))
def groups(hist):
    k=hist.sum(1)
    answer=defaultdict(list)
    for i,r in enumerate(hist):answer[tuple(r)].append(i)
    return {i:np.flatnonzero(k==i) for i in range(6)},answer
def direct(train,test,lam,test_perm):
    hits=np.zeros((6,6))
    perms=0; multicells=0
    small=set()
    for J in combinations(range(10),5):
        H=sorted(set(range(10))-set(J))
        a=train[:,J];y=test[:,J]
        freq=a.mean(0);sa=probs(freq)
        g0,r0=groups(train[:,H]);g1,r1=groups(test[:,H])
        B=np.zeros_like(y,float);C=B.copy()
        def ranks(ix,fallback):
            if not len(ix):return fallback
            return probs((a[ix].sum(0)+lam*freq)/(len(ix)+lam))
        for k in range(6):B[g1[k]]=ranks(g0[k],sa)
        for r,where in r1.items():C[where]=ranks(r0.get(r,[]),B[where[0]])
        assert np.allclose(B.sum(1),2) and np.allclose(C.sum(1),2)
        for k,I in g1.items():
            if not len(I):continue
            Y=y[I];n=len(I)
            paired=Y@C[I].T  # one row per recipient, one column per list
            if k in (0,5):assert np.allclose(B[I],C[I])
            if not np.allclose(C[I],C[I[0]]):multicells+=1
            # Actual list exchange is one of n! bijections, with identity included.
            if test_perm and n<=6 and (n,k) not in small and (np.ptp(paired)>0 or n==1):
                small.add((n,k));values=[sum(paired[i,p] for i,p in enumerate(perm)) for perm in permutations(range(n))]
                assert np.isclose(np.mean(values),paired.sum()/n)
                perms+=len(values)
            hits[k]+=[n,Y.sum(),(Y*sa).sum(),(Y*B[I]).sum(),paired.trace(),paired.sum()/n]
    return hits,perms,multicells
def run():
    raw=Path(sys.argv[1]) if len(sys.argv)>1 else S/'choices.xlsx'
    b,Y=xml_rows(raw)
    rng=np.random.default_rng(20261226);tot=np.zeros((6,6));all_perm=0;varies=0;parts=[]
    for j in range(1,5):
        members=np.flatnonzero(b==j)
        train=rng.permutation(members)[:round(len(members)*.7)]
        test=np.setdiff1d(members,train)
        r,f,mc=direct(Y[train],Y[test],2,True)
        all_perm+=f;varies+=mc;tot+=r
        assert r[:,0].sum()==252*len(test) and r[:,1].sum()==126*Y[test].sum()
        parts.append([int(x) if i==0 else float(x) for i,x in enumerate(r.sum(0))])
    assert tot[:,0].sum()==181692 and all_perm>0
    calc=dict(count_table=tot.tolist(),total=tot.sum(0).tolist(),block_tables=parts,literal_permutations=all_perm,
              nonconstant_list_cells=varies,criteria=['occurrences','yes','hits_A','hits_B','hits_C','hits_T'])
    print('independent XML direct offers, ordered donor pairs and small permutations',calc['total'],all_perm)
    (W/'matching_check.json').write_text(json.dumps(calc,indent=2,allow_nan=False)+'\n',encoding='utf8')
    if (W/'matching.json').exists():
        base=json.loads((W/'matching.json').read_text(encoding='utf8'))
        def row(s):return [s[k] for k in calc['criteria']]
        assert np.allclose(tot,[row(base['by_count'][str(i)]) for i in range(6)],atol=2e-7,rtol=1e-11)
        assert np.allclose(np.array(parts)[:,1:],[t['counts'] for t in base['by_block']],atol=2e-7,rtol=1e-11)
        print('PASS count strata and block totals')
if __name__=='__main__':run()

