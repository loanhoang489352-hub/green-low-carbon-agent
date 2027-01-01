"""Small numerical reproductions. Run with Python 3.10+, no third-party dependencies."""
from itertools import product,combinations
from pathcheck import source_values,rerank,S,T,L,F,H
from ask import rows
from anchors import reduced
import argparse
names={S:'待机',T:'冰箱',L:'滤网',F:'洗衣',H:'淋浴'}
def maxima(d):
    return tuple(max([0]+[v[j] or 0 for v in d.values()]) for j in (0,1))
def score(d,w):
    unit=maxima(d)
    def value(v):
        x,y,comfort,freq,diff=v
        a=[round(.25+.75*min(1,t/(r or 1)),4) if t is not None else .20 for t,r in zip((x,y),unit)]
        a.extend((comfort,round(.55*(1,.65,.30)[diff-1]+.45*freq,4)))
        return round(sum(round(w[k]*i,4) for k,i in zip(('cost','carbon','comfort','effort'),a)),4)
    return {k:value(v) for k,v in d.items()}
def grid(mode='comfort',k=3,washer='?',shower='?',show=True):
    table,w=source_values();w=w[mode];data=table['grid15']
    original={frozenset(r['sequence'].split()):r['sequence'].split() for r in rows('anchor_orders') if r['case']=='grid15' and r['goal']==mode}
    options=lambda v:[False,True] if v=='?' else [v=='yes']
    outputs={}
    if show:print('北京三人例，固定已确认三项。yes 允许参加，no 排除，? 尚未回答。')
    for bath,laundry in product(options(shower),options(washer)):
        actions={S,T,L}|({H} if bath else set())|({F} if laundry else set())
        d={j:data[j] for j in sorted(actions)}
        seq=rerank(d,w);s=score(d,w)
        assert seq==original[frozenset(actions)]
        assert [s[j] for j in seq]==sorted(s.values(),reverse=True)
        outputs[laundry,bath]=seq[:k]
        if show:print('满载洗衣 %s   缩短淋浴 %s   参照 %.2f 元 / %.3f 千克  '%('可' if laundry else '否','可' if bath else '否',*maxima(d)),
                     ' > '.join('%s %.4f'%(names[j],s[j]) for j in seq[:k]))
    ok=len(set(map(tuple,outputs.values())))==1
    if show:print('次序已确定，可停问。' if ok else '次序仍可能变化，须继续核实。')
    if mode=='comfort' and washer==shower=='?':
        assert outputs[0,0]==outputs[1,1]==outputs[0,1]==[S,T,L][:k]
        assert outputs[1,0]==[S,F,T][:k] and ok==(k==1)
    return outputs
def artificial(show=True):
    # Normalised units for algebraic examples ONLY. Not household observations or releases.
    weights={z:.25 for z in ('cost','carbon','comfort','effort')}
    original={'P':(1,1,1,1,1),'Q':(1,1,.95,1,1),'A':(1,.2,.8,1,1),
              'X':(.2,1,.7,1,1),'M':(3,.2,.1,.5,3),'N':(.2,3,.1,.5,3)}
    results={}
    for flip in (0,1):
        data={k:((v[1],v[0])+v[2:] if flip else v) for k,v in original.items()}
        saved={};buckets=[{}, {}, {}]
        if show:print('抽象算例，互换金额与排放两列' if flip else '抽象算例，原列次序')
        for i in range(4):
            for q in combinations('XMN',i):
                key=''.join(q);d={t:data[t] for t in 'PQA'+key}
                out=rerank(d,weights)[:3];s=score(d,weights);x,y=maxima(d)
                saved[key]=dict(order=out,score=s,maxima=[x,y])
                for col,target in enumerate([x,y,(x,y)]):
                    buckets[col][target]=buckets[col].get(target,set())|set(q)
                if show:print('%3s   %.1f / %.1f   '%(key or '-',x,y),' > '.join('%s %.4f'%(z,s[z]) for z in out))
        assert [k for k,z in saved.items() if z['order']!=['P','Q','A']]==['XM']
        for j,b in enumerate(buckets):
            assert ({'X','M'} in list(b.values()))==(j!=flip)
        assert saved['XM']['order']==['P','Q','X']
        assert saved['XM']['score']['A']==.675 and saved['XM']['score']['X']==.75
        results[flip]=saved
    return results
def bound():
    for m in range(1,33):
        attrs={1<<i:(i+1,m-i) for i in range(m)}
        eligible={(x,y):sum(v for v,(a,b) in attrs.items() if a<=x and b<=y) for x in range(m+1) for y in range(m+1)}
        reps=set(reduced(0,(1<<m)-1,attrs,eligible))
        assert reps=={(1<<(j+1))-(1<<i) for i in range(m) for j in range(i,m)}
        assert 1+len(reps)==1+m+m*(m-1)//2
def check():
    for mode in source_values()[1]:
        for k in [1,2,3]:grid(mode,k,show=False)
    artificial(False);bound()
    print('PASS grid15, two illustrative counterexamples and sharp family sizes m=1..32')
if __name__=='__main__':
    par=argparse.ArgumentParser()
    par.add_argument('--goal',choices=['comfort','money','environment','easy'],default='comfort')
    par.add_argument('--k',type=int,choices=[1,2,3],default=3)
    for opt in ('washer','shower'):par.add_argument('--'+opt,choices=['yes','no','?'],default='?')
    par.add_argument('--example',action='store_true',help='illustrative examples, independent of the grid')
    a=par.parse_args()
    if a.example:artificial()
    else:grid(a.goal,a.k,a.washer,a.shower)
