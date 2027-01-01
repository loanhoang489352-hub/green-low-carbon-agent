"""Q15–Q16 cross-action check. The question concerns switching off, not unplugging.
Run 'python standby.py /path/to/unmodified/archive.zip' to recompute public cells.
Run 'python standby.py' to recompute tables from anonymized counts. No row export.
"""
from pathlib import Path
from collections import Counter,defaultdict
import sys,csv,json
W=Path(__file__).resolve().parent
def regular(path):
    from home_ceiling import from_dta
    data=from_dta(path)
    out=[]
    for country,rows in data.items():
        agg=defaultdict(Counter)
        for (h,c,s),g,w in rows:
            a=agg[h,c,g,s]
            a['n']+=1;a['w']+=w
        for (h,c,g,s),ct in sorted(agg.items()):
            out.append(dict(area=country,H=h,C=c,G=g,S=s,n=ct['n'],w=ct['w']))
    return out
def rules(h,c,g):
    return {'none':False,'H':h==4,'C':c==4,'G':g==3,'HC_any':4 in (h,c),'HC_both':h==4 and c==4,'any':4 in (h,c) or g==3}
def count(rows,field):
    base=Counter();rules_out=defaultdict(Counter);tests={}
    for x in rows:
        s=x['S'];n=x[field]
        base[s]+=n
        if s<3:continue
        for name,negative in rules(x['H'],x['C'],x['G']).items():
            t=('drop' if negative else 'keep')+('_intend' if s==3 else '_none')
            rules_out[name][t]+=n
    for mode in ['','H','C','G','HC','HCG']:
        cells=defaultdict(Counter)
        for x in rows:
            if x['S']>2:cells[tuple(x[a] for a in mode)][x['S']]+=x[field]
        conflict=[c for c in cells.values() if c[3]*c[4]]
        tests[mode or 'none']=dict(groups=len(cells),both=len(conflict),
            ambiguous=sum(c[3]+c[4] for c in conflict),minimum=sum(min(c[3],c[4]) for c in conflict),
            pairs=sum(c[3]*c[4] for c in conflict) if field=='n' else None)
    return dict(unit=1 if field=='n' else 1000000,counts=[base[i] for i in range(1,5)],
                transfer={key:[v[t] for t in ('drop_intend','drop_none','keep_intend','keep_none')] for key,v in rules_out.items()},ambiguity=tests)
def main():
    cells=W/'standby_cells.csv'
    if len(sys.argv)>1:
        rows=regular(sys.argv[1])
        with cells.open('w',encoding='utf8',newline='') as f:
            o=csv.DictWriter(f,fieldnames=list(rows[0]))
            o.writeheader();o.writerows(rows)
    with cells.open(encoding='utf8') as f:
        rows=[{k:v if k=='area' else int(v) for k,v in x.items()} for x in csv.DictReader(f)]
    result={a:{field:count([x for x in rows if x['area']==a],field) for field in ('n','w')} for a in ('CN','DE')}
    assert [sum(res['n']['counts']) for res in result.values()]==[1000,2000]
    (W/'standby.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('cells',len(rows))
if __name__=='__main__':main()
