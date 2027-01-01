"""Independent ceilings on each attribute. No outcome imputed for unquantified savings."""
import json,statistics
from sensitivity import load,W,csvread
def run():
    grid,weights,ref=load()
    native={(t['case'],t['goal'],t['mode']):t['fixed_order'].split('/') for t in csvread('grid_pool')}
    out={}
    for goal,raw in [('money','cny'),('environment','carbon'),('comfort','comfort'),('easy','frequency')]:
        def value(v):
            if raw!='frequency':return v[raw]
            return round(.55*(1.,.65,.3)[v['difficulty']-1]+.45*v['frequency'],4)
        for mode in ('rule_v1','equal_weight','utility_v2'):
            rows=[]
            for k,pool in grid.items():
                vals={v['id']:value(v) for v in pool}
                by_id={v['id']:v for v in pool}
                # highest primary attribute first; quantitative availability before qualitative at equality, then deterministic ties
                def order(j):
                    a=by_id[j]
                    return (vals[j] is None,-(vals[j] or 0.),a['cny']==a['carbon']==None,a['difficulty'],j)
                oracle=sorted(vals,key=order)
                assessed=native[k,goal,mode]
                best=vals[oracle[0]];top=vals[assessed[0]]
                measured=[j for j in assessed if vals[j]!=None]
                assert best!=None
                rows.append(dict(id=k,best=best,top=top,loss=best-top if top!=None else None,
                    same_first=int(oracle[0]==assessed[0]),same_top3=int(oracle[:3]==assessed[:3]),
                    same_set3=int(set(oracle[:3])==set(assessed[:3])),at_max=int(top==best),
                    best_in_three=int(any(vals[j]==best for j in assessed[:3])),
                    max_available_in_three=int(sum(vals[j]!=None for j in assessed[:3])==min(len(measured),3))))
            losses=[r['loss'] for r in rows if r['loss']!=None]
            out[goal+'_'+mode]={q:sum(r[q] for r in rows) for q in ['same_first','same_top3','same_set3','at_max','best_in_three','max_available_in_three']}
            out[goal+'_'+mode].update(n=len(rows),quantified_top=len(losses),avg_loss=statistics.mean(losses) if losses else None,worst=max(losses) if losses else None)
    return out
if __name__=='__main__':
    r=run()
    print({k:r[k] for k in r if k.endswith('utility_v2')})
    (W/'single_axis.json').write_text(json.dumps(r,indent=2),encoding='utf8')

