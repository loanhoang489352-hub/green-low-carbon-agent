"""Verify order stability for every ternary status with at least one unanswered item.
Given fixed utilities other than two pool maxima, group completions by the
raw maxima, include all admissible items per group, and compare with C.
No online users. This script reproduces the calculation from released records.
"""
import sys,itertools
from collections import Counter,defaultdict
from ask import rows,save,obj
def subsets(mask):
    b=mask
    while b:
        yield b
        b=(b-1)&mask
    yield 0
def bits(mask):
    while mask:
        yield mask&-mask
        mask&=mask-1
def reduced(known,open_set,info,eligible):
    # No retrieval or evaluation of all submasks in this method. At most two witnesses.
    terms=list(bits(open_set))
    origin=tuple(max([0]+[info[b][j] for b in bits(known)]) for j in (0,1))
    def join(x,y):return (max(x[0],y[0]),max(x[1],y[1]))
    bases={origin}
    for i,b in enumerate(terms):
        pair=join(origin,info[b])
        bases.add(pair)
        for t in terms[i+1:]:bases.add(join(pair,info[t]))
    # eligible maps values of the two maxima to the items below both, computed from the attributes.
    return sorted({known|(open_set & eligible[pair]) for pair in bases}-{known},reverse=True)
def ordercheck(data,unit,prefs):
    def key(a):
        price,carbon,comfort,freq,difficulty=data[a]
        scores=[.2 if z is None else round(.25+.75*min(1.0,z/b),4) for z,b in zip((price,carbon),unit)]
        effort=round(.55*(1,.65,.3)[difficulty-1]+.45*freq,4)
        scores.extend([comfort,effort])
        total=round(sum(round(s*t,4) for s,t in zip(scores,prefs)),4)
        return (-total,int(price is None and carbon is None),difficulty,a)
    return tuple(sorted(data,key=key))
def run():
    weights=obj('weights')
    raw=defaultdict(dict)
    for x in rows('action_basis'):
        raw[x['case']][x['id']]=tuple(float(x[f]) if int(x[f+'_available']) else None for f in ('cny','carbon'))+(float(x['comfort']),float(x['frequency']),int(x['difficulty']))
    order=defaultdict(dict)
    for q in rows('anchor_orders'):
        key=(q['case'],q['goal'])
        delset=frozenset(q['removed'].split())
        assert delset not in order[key]
        order[key][delset]=tuple(q['sequence'].split())
    assert len(raw)==96 and len(order)==384
    summary=defaultdict(Counter);examples={};stats=Counter()
    for case,data in sorted(raw.items()):
        names=sorted(data);index={1<<i:a for i,a in enumerate(names)}
        n=len(names);full=(1<<n)-1
        attrs={i:(data[x][0] or 0,data[x][1] or 0) for i,x in index.items()}
        def anchors(mask):
            return tuple(max([0]+[attrs[b][j] for b in bits(mask)]) for j in (0,1))
        coords={s:anchors(s) for s in range(full+1)}
        # A two-dimensional threshold index. Build it from single items alone.
        eligible={(x,y):sum(b for b,(f,g) in attrs.items() if f<=x and g<=y)
                     for x in {0}|{z[0] for z in attrs.values()} for y in {0}|{z[1] for z in attrs.values()}}
        orders={}
        for g,ws in weights.items():
            q=order[case,g]; assert len(q)==full
            answers={0:()}
            for s in range(1,full+1):
                keep={index[b]:data[index[b]] for b in bits(s)}
                orig=q[frozenset(set(names)-set(keep))]
                assert orig==ordercheck(keep,[v or 1 for v in coords[s]],[ws[a] for a in ('cost','carbon','comfort','effort')])
                answers[s]=orig
            stats['orders']+=full
            for k in [1,3]:orders[g,k]={s:v[:k] for s,v in answers.items()}
        for c in range(full):
            remains=full^c
            for u in subsets(remains):
                if not u:continue
                m=u.bit_count()
                all_masks=[c|t for t in subsets(u) if t]
                reps=reduced(c,u,attrs,eligible)
                assert 1+len(reps)<=min(1<<m,1+m+m*(m-1)//2)
                assert set(reps)<=set(all_masks)
                assert set(coords[x] for x in reps+[c])==set(coords[x] for x in all_masks+[c])
                for (goal,k),answer in orders.items():
                    sufficient=c.bit_count()>=k
                    tags=[f'all-{k}']
                    if sufficient and m>=2:tags.extend([f'core-{k}',f'core-{k}-m{m}'])
                    if not sufficient:
                        assert answer[c]!=answer[c|u]
                    ref=answer[c]
                    # Count materialized scores for unique lists, first C, then the full pool,
                    # then the rest in descending bit-mask order. Includes C as one lookup.
                    def cost(states):
                        for j,s in enumerate(states,2):
                            if answer[s]!=ref:return False,j
                        return True,1+len(states)
                    ok,c1=cost(all_masks);safe,c2=cost(reps)
                    assert ok==safe
                    endpoints=answer[c|u]==ref
                    assert not ok or endpoints
                    failed=int(endpoints and not ok)
                    if failed and str(k) not in examples:
                        witness=next(s for s in reps if answer[s]!=ref)
                        examples[str(k)]=dict(case=case,priority=goal,known=sorted(index[b] for b in bits(c)),unknown=sorted(index[b] for b in bits(u)),
                            middle=sorted(index[b] for b in bits(witness)),initial=ref,other=answer[witness],full=answer[c|u],
                            anchors=[coords[t] for t in (c,witness,c|u)])
                    for tag in tags:
                        a=summary[tag]
                        a['statuses']+=1;a['exact_stop']+=int(ok);a['endpoint_premature']+=failed
                        a['proposed_premature']+=int(safe and not ok);a['proposed_extra']+=int(ok and not safe)
                        a['full_count']+=len(all_masks)+1;a['representative_count']+=len(reps)+1
                        a['early_full']+=c1;a['early_representative']+=c2
                        if ok:a['stable_full']+=c1;a['stable_representative']+=c2
                        a['worst_rep']=max(a['worst_rep'],len(reps)+1)
        stats['ternary_per_goal_including_complete']+=3**n
        stats['complete_per_goal']+=2**n
    for k in (1,3):
        assert summary[f'all-{k}']['statuses']==4*(stats['ternary_per_goal_including_complete']-stats['complete_per_goal'])
    return dict(counts=stats,samples=summary,example=examples)
if __name__=='__main__':
    report=run()
    save('anchor_check',report)
    print(report['counts'],report['samples']['core-3'])
