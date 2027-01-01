"""Paired dates, crossed write order, new reasons after revocation, and change of fact versus change of rule."""
import json,itertools,tempfile
from pathlib import Path
import mechanisms as m
from mechanisms import W,ROOT,wd
from targeted import project_ids
def run(p):
    m.setup(p);s=m.Store(p/'test.db')
    spec=json.loads((W/'edits_protocol.json').read_text(encoding='utf8'))
    a='ac_temp_up_1c'
    def create(u,q,name,created=0):
        return s.record_event(user_id=u,domain='energy',category='scoped_constraint',target=a,value={'excluded':True},attribution='temporary_barrier',scope_type='date_bounded',turn_id=name,valid_from=wd(q[0]),valid_until=wd(q[1]),created_at=wd(created)+'T11:00:00+00:00')
    def edit(u,key=None,d=1):
        s.retract(user_id=u,target=a,domain='energy',turn_id='remove',event_id=key,created_at=wd(d)+'T12:00:00+00:00')
    def trace(u):
        stream=s.list_events(u,domain='energy')
        return stream,''.join(str(int(a in project_ids(stream,wd(d),False)[0])) for d in spec['days']),''.join(str(m.project(s,u,a,d,False)) for d in spec['days'])
    rows=[]
    for q,order,mode in itertools.product(spec['pairs'],['AB','BA'],['none','remove_A','remove_B','all']):
        uid=f't{len(rows)}'
        ids={name:create(uid,q[name],name).event_id for name in order}
        if mode!='none': edit(uid,None if mode=='all' else ids[mode[-1]])
        stream,actual,frozen=trace(uid)
        removed=set(rid for row in stream if row.is_retraction for rid in row.value.get('retracted_ids',[]))
        live={r.turn_id for r in stream if r.category=='scoped_constraint' and not r.is_retraction and r.event_id not in removed}
        gold={'none':set('AB'),'remove_A':{'B'},'remove_B':{'A'},'all':set()}[mode]
        assert live==gold and q[mode]==actual
        rev={'none':'none','remove_A':'remove_B','remove_B':'remove_A','all':'all'}[mode]
        surviving=[name for name in order if name in live]
        last=''.join(str(int(bool(surviving) and q[surviving[-1]][0]<=d<=q[surviving[-1]][1])) for d in spec['days'])
        wrong=q[rev]
        def err(v):return sum(x!=y for x,y in zip(v,q[mode]))
        rows.append(dict(kind=q['name'],order=order,mode=mode,remaining=''.join(sorted(live)) or '-',gold=q[mode],frozen=frozen,
           latest=last,opposite=wrong,actual=actual,err_prior=err(frozen),err_latest=err(last),err_wrong_id=err(wrong),err_actual=err(actual)))
    m.csvwrite('edits_cases',rows)
    out={}
    for typ in ['disjoint','overlap','total']:
        in_scope=[r for r in rows if typ=='total' or r['kind']==typ]
        out[typ]=dict(n=3*len(in_scope),**{c:sum(x[c] for x in in_scope) for c in ('err_prior','err_latest','err_wrong_id','err_actual')})
    h=spec['post']
    u='after'
    old=create(u,h['original'],'A')
    edit(u,old.event_id,h['remove_day'])
    create(u,h['new'],'B',h['record_day'])
    stream,new,orig=trace(u)
    assert new==orig==h['answers'];out['post']=[new,orig]
    h=spec['return']
    for key in ('facts_only','remove_at_day_2'):
        u=key
        record=m.make_event(s,u,a,'context','new0')
        full=orig=''
        for d,v in zip(h['days'],h['guests']):
            if d==2 and key=='remove_at_day_2':edit(u,record.event_id,d)
            full+=str(int(a in project_ids(s.list_events(u,domain='energy'),wd(d),v)[0]))
            orig+=str(m.project(s,u,a,d,v))
        assert full==orig==h[key];out[key]=[full,orig]
    print(out);m.save('edits',out)
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='edit-check-',dir=ROOT/'.dev-run') as d:run(Path(d))

