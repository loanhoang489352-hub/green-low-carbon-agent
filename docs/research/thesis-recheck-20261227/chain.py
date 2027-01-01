"""From synthetic language to event store and energy planning on an isolated release."""
import json,os,itertools,tempfile,collections
from pathlib import Path
import mechanisms as m
from mechanisms import wd,base,ROOT,W,save,csvwrite
import ranking as rank
def run(tmp):
    m.setup(tmp)
    from user_profile.belief_extractor import extract_beliefs,apply_extracted_beliefs
    db=m.Store(tmp/'run.db')
    spec=json.loads((W/'chain_protocol.json').read_text(encoding='utf-8'))
    rows=[];phrases=[]
    config=list(rank.configs())[14]
    baseline=rank.ids(rank.plan(config,'environment'))
    assert len(baseline)==8 and config["city"]=="beijing" and config["family_size"]==3
    def planned(removed):
        a=rank.ids(rank.plan(config,'environment',excluded_actions=sorted(removed)))
        assert set(a)==set(baseline)-set(removed)
        return a
    def projection(uid,dom,turn,day,ctx):
        return set(db.project(uid,domain=dom,turn_id=turn,eval_date=wd(day),eval_context=ctx).excluded_targets)
    for dom in ('energy','travel'):
        for a,typ,lex in itertools.product(spec[dom],spec['intents'],range(2)):
            action=a[0];scope=typ[0]
            ph=spec['travel_context'][lex] if dom=='travel' and scope=='context_conditional' else typ[lex+1]
            msg=ph.replace('@',a[lex+1]);uid='s'+str(len(phrases)+1);ref=uid+'r'
            ext=extract_beliefs(msg,domain_hint=dom,eval_date=base)
            applied=apply_extracted_beliefs(db,uid,ext,turn_id='write',eval_date=base)
            assert not ext.used_llm
            key='guests_present' if dom=='energy' else 'weather_bad'
            event=[e for e in applied if e.category=='scoped_constraint']
            label=[e.target+':'+e.scope_type for e in event]
            match=int(label==([] if scope=='none' else [action+':'+scope]))
            if scope!='none':
                db.record_event(user_id=ref,domain=dom,category='scoped_constraint',target=action,value={'excluded':True},turn_id='write',created_at=wd(0)+'T12:00:00+00:00',scope_type=scope,attribution='standing_dislike' if scope=='standing' else 'temporary_barrier',valid_from=wd(0) if scope=='date_bounded' else None,valid_until=wd(2) if scope=='date_bounded' else None,condition={key:True} if scope=='context_conditional' else {})
            phrases.append(dict(id=uid,domain=dom,action=action,intent=scope,lex=lex,text=msg,emitted='/'.join(label),matched=match))
            for (turn,d,v),truth in zip(spec['states'],typ[3]):
                gate={'city':'beijing','priority':'environment'} if dom=='energy' else {}
                actual=projection(uid,dom,turn,d,{**gate,key:v})
                sparse=projection(uid,dom,turn,d,gate)
                exact=projection(ref,dom,turn,d,{**gate,key:v})
                sparse_ref=projection(ref,dom,turn,d,gate)
                gold={action} if truth else set()
                assert exact==gold,(action,scope,d,truth,exact)
                row=dict(id=uid,domain=dom,action=action,intent=scope,lex=lex,turn=turn,day=d,state=int(v),truth=truth,
                         full_error=int(actual!=gold),limited_error=int(sparse!=gold),ref_error=int(exact!=gold),limited_ref_error=int(sparse_ref!=gold),
                         full_restore=int(truth and action not in actual),full_block=int(not truth and action in actual),
                         other_full=int(bool(actual-{action})),other_limited=int(bool(sparse-{action})),pool_full='',pool_limited='',head_full='',top3_full='',head_limited='',top3_limited='')
                if dom=='energy':
                    target=planned(gold)
                    for k,sel in [('full',actual),('limited',sparse)]:
                        real=planned(sel)
                        row['pool_'+k]=int(set(real)!=set(target));row['head_'+k]=int(real[0]!=target[0]);row['top3_'+k]=int(real[:3]!=target[:3])
                rows.append(row)
    csvwrite('chain_events',phrases);csvwrite('chain_outcomes',rows)
    def report(dom,lex=None,intent=None):
        def ok(r):return r['domain']==dom and (lex==None or lex==r['lex']) and (intent==None or intent==r['intent'])
        P=list(filter(ok,phrases));Q=list(filter(ok,rows))
        return dict(phrases=len(P),matched=sum(p['matched'] for p in P),tests=len(Q),
            trajectories_ok=sum(not any(r['full_error'] for r in Q if r['id']==p['id']) for p in P),
            **{k:sum(r[k] for r in Q if r[k]!='') for k in list(Q[0])[8:] if Q[0][k]!=''})
    result={k:{'total':report(k),'dictionary':report(k,0),'paraphrase':report(k,1),'intent':{it[0]:report(k,intent=it[0]) for it in spec['intents']}} for k in ['energy','travel']}
    save('chain',result);print(result['energy']['total'],result['travel']['total'])
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='chain-',dir=ROOT/'.dev-run') as tmp:run(Path(tmp))

