"""Audit the old phrase metric, novel diagnostic sentences, and recomputation through generate_plan."""
import json,tempfile,csv,ast
from pathlib import Path
import mechanisms as m
from ranking import configs,plan,ids,rsrt,goals
W=m.W
def start(tmp):
    m.setup(tmp)
    from user_profile.conversation_facts import extract_priority_preference
    from agent.behavior_closure import STAGES_ORDERED,diagnose_barriers_and_adapt
    from user_profile.personalized_recommender import PersonalizedRecommendationEngine
    f=m.ROOT/'docs/research/thesis-upgrade-20261217/run_benchmarks.py'
    assign={n.targets[0].id:n.value for n in ast.walk(ast.parse(f.read_text(encoding='utf8'))) if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ['probe_cases','neg_controls']}
    before=ast.literal_eval(assign['probe_cases']);before['none']=ast.literal_eval(assign['neg_controls'])
    inputs=json.loads((W/'probes.json').read_text(encoding='utf8'))
    assert not set(sum((list(u) for u in before.values()),[])) & set(sum(inputs.values(),[]))
    out={};rows=[]
    for name,cases in [('prior',before),('diagnostic',inputs)]:
        out[name]={}
        for goal,ls in cases.items():
            a=0;z=0
            for phrase in ls:
                g=extract_priority_preference(phrase,energy_context=True) or 'none'
                exact=int(g==goal or (g=='eco' and goal=='environment'));a+=exact;z+=int(g=='none')
                rows.append(dict(dataset=name,text=phrase,expected=goal,returned=g,correct=exact))
            out[name][goal]=dict(n=len(ls),exact=a,no_return=z)
    m.csvwrite('phrases',rows);print(out,flush=True)
    out['sha']={'oldscript':m.sha(f),'probe':m.sha(W/'probes.json'),'function':m.sha(m.R/'src/user_profile/conversation_facts.py')}
    rec=PersonalizedRecommendationEngine()
    for mode in ['generic_first','enabled']:
        vs=[rec.generate_stage_suggestions({'eco_profile':{'behavior_stage':s}},primary_action_id='washer_full_load',primary_action_title='洗衣机满载再洗',mode=mode) for s in STAGES_ORDERED]
        out[mode]=[sum(u[:k]!=v[:k] for i,u in enumerate(vs) for v in vs[i+1:]) for k in [1,2,3]]
    out['barrier']={}
    for b in ['comfort','family','forgot','temporary_barrier','unsupported','already']:
        ad=diagnose_barriers_and_adapt({b:1},action_ids=['ac_temp_up_1c','washer_full_load'])
        out['barrier'][b]=[len(ad.coaching_notes),ad.solo_only_boost,ad.comfort_step_down_penalty,ad.attach_if_then_cue]
    print(out['generic_first'],out['enabled'],out['barrier'],flush=True)
    m.save('boundaries',out)
    with (W/'grid_delete.csv').open(encoding='utf-8-sig') as f:previous={(r['case'],r['goal'],r['drop']):r for r in csv.DictReader(f)}
    cases=[]
    for cfg in configs():
        for g in goals:
            start=plan(cfg,g);head=ids(start)
            for x in head:
                prior=previous[cfg['user_id'],g,x]
                after=ids(plan(cfg,g,excluded_actions=[x]))
                done=ids(plan(cfg,g,already_doing=[x]))
                cases.append(dict(case=cfg['user_id'],goal=g,item=x,drop=x not in after,same_pool=set(after)==set(head)-{x},
                  rank_same=after==prior['rescaled'].split('/'),done_equal=after==done,first_equal=after[0]==head[0],
                  top3_equal=after[:3]==head[:3],members_equal=set(after[:3])==set(head[:3]),
                  original_pos=head.index(x)+1,order='/'.join(after)))
    m.csvwrite('path_check',cases)
    out['plan_n']=len(cases)
    out['plan']={k:sum(r[k] for r in cases) for k in ['drop','same_pool','rank_same','done_equal','first_equal','top3_equal','members_equal']}
    out['rank_counts']={str(k):[len([r for r in cases if r['original_pos']==k]),sum(r['top3_equal'] for r in cases if r['original_pos']==k)] for k in range(1,9)}
    print(out['plan_n'],out['plan'],out['rank_counts'],flush=True)
    m.save('boundaries',out)
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='thesis-boundary-',dir=m.ROOT/'.dev-run') as t:start(Path(t))

