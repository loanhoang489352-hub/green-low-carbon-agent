"""Study of synthetic daily evidence, with no inference from actual respondents."""
from pathlib import Path
import tempfile
import pathway as p
from pathway import m
def run():
    from agent.behavior_closure import compute_adaptive_difficulty as adapt,events_from_completions as daily
    target='home_reduce_electricity'
    def row(i,v=True,**extras):
        item=dict(behavior_key=target,scope='weekly_window',event_id='v'+str(i),source='user_report',
                kind='outcome',opportunity_id='op'+str(i),value=v,confirmed=True)
        item.update(extras);return item
    events={'empty':[],'pending':[row(1,confirmed=False)],'stage':[row(1,'维持',kind='stage')],
            'three_yes':[row(i) for i in range(3)],'three_no':[row(i,False) for i in range(3)],
            'balanced':[row(i,i<3) for i in range(6)],'duplicate':[row(1)]*3,
            'conflict':[row(1),row(2,False,opportunity_id='op1')],
            'replace':[row(1),row(2,False,opportunity_id='op1',supersedes='v1')],
            'other':[row(1,behavior_key='commute_cycling')],
            'window':[row(1,scope='previous')],'verified':[row(1,source='verified_tool')]}
    for key,vals in {'one_day':['partial','none'],'no_chance':['no_opportunity'],'other_action':['full']}.items():
        events[key]=daily([dict(action_date='2026-01-01',completion_level=v,action_id='water_repair_drip') for v in vals],behavior_key=target)
    rec=[]
    for k,v in events.items():
        a=adapt(v,behavior_key=target)
        rec.append(dict(input=k,records=len(v),success=a['eligible_successes'],failure=a['eligible_failures'],
                    mean=a['posterior_mean'],band=a['band'],cap=a['max_difficulty']))
    m.csvwrite('posterior',rec)
    print([(x['input'],x['mean']) for x in rec])
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='posterior-',dir=m.ROOT/'.dev-run') as t:
        p.setup(Path(t))
        try:run()
        finally:p.close()
