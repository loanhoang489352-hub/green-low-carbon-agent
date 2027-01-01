"""Recompute chapter 5 paired contrasts and scenario values from the saved records.
Uses only Python's standard library. No network, project modules or databases needed.
"""
from pathlib import Path
import itertools as it, json, sys
base=Path(__file__).resolve().parent
def read(k):
    return json.loads((base/k).read_text(encoding='utf8'))
def tally(rows,fn):
    return sum(int(fn(row)) for row in rows)
def verify():
    result={}
    data=read('profile/results.json')
    rows=data['cases']
    assert len(rows)==20 and {(r['X'],r['Y']) for r in rows}==set(it.permutations(data['topics'],2))
    interest=[]
    for k in ['blank','frozen','one','three','confirm','reject']:
        interest.append([20,tally(rows,lambda r:r[k]['categories'][0]==r['Y']),tally(rows,lambda r:r['Y'] in r[k]['categories'])])
    assert interest==[[20,4,4],[20,0,1],[20,10,10],[20,10,10],[20,20,20],[20,0,0]]
    result['5-13']=interest
    lookup={(r['X'],r['Y']):r for r in rows}
    for (x,y),r in lookup.items():
        assert r['one']['actions']==r['three']['actions']==lookup[y,x]['one']['actions']
        assert r['three']['scores'][data['topics'][y][1]]>r['three']['scores'][data['topics'][x][1]]
    assert sum(r['frozen']['actions'][0]!=r['three']['actions'][0] for r in rows)==10
    extra=read('profile/posthoc.json')['cases']
    assert len(extra)==80
    tie=[]
    for x,y in [(1,3),(3,1),(1,1),(3,3)]:
        group=[r for r in extra if (r['nx'],r['ny'])==(x,y)]
        assert len(group)==20 and {(r['X'],r['Y']) for r in group}==set(lookup)
        for k in ['original','tie']:
            assert all(r['confirm_X'][k]['categories'][0]==r['X'] and r['X'] not in r['reject_X'][k]['categories'] for r in group)
        tie.append([x,y]+[tally(group,lambda r:r['inferred'][k]['categories'][0]==r['Y']) for k in ('original','tie')]
                   +[tally(group,lambda r:r['inferred']['original']['actions'][0]!=r['inferred']['tie']['actions'][0])])
    assert tie==[[1,3,10,20,10],[3,1,10,0,10],[1,1,10,10,2],[3,3,10,10,2]]
    result['5-14']=tie
    memory=read('memory/results.json')['rows']
    assert len(memory)==48
    m=[]
    new_marker=dict(洗衣='日间静音优先',空调='优先避免直吹',热水='按需提前预热',照明='优先节省灯具费用',通勤='优先减少步行',采购='优先减少包装')
    for arm in ['full','long_frozen','no_short','no_working','no_long','no_memory','new_session','empty_account']:
        group=[r for r in memory if r['arm']==arm]
        assert len(group)==6 and len({r['case'] for r in group})==6
        m.append([tally(group,lambda r:bool(r['markers'][k])) for k in ('constraint','goal','new','old')]+[tally(group,lambda r:new_marker[r['topic']] in str(r['recalled']))])
    assert m==[[6,6,6,6,6],[6,6,6,6,0],[0,6,6,0,6],[6,0,6,6,6],[6,6,6,6,0],[0]*5,[0,0,6,0,6],[0]*5],m
    result['5-15']=m
    e=read('energy/results.json')
    pairs=e['cases']
    assert len(pairs)==36 and {(r['people'],r['devices'],r['initial'],r['new']) for r in pairs}=={
        (p,d,i,j) for p,d in it.product((1,3,5),(0,1)) for i,j in it.permutations(('money','easy','comfort'),2)}
    laundry='washer_full_load'
    table=[]
    for arm in ['00','01','10','11']:
        allrows=[r['conditions'][arm] for r in pairs]
        for z,r in zip(allrows,pairs):
            assert z['priority']==z['persisted']==r['new' if arm[0]=='1' else 'initial']
            assert z['first3']==z['all'][:3] and z['initial3']==r['conditions']['00']['first3']
        table.append([tally(pairs,lambda r:r['conditions'][arm]['priority']==r['new']),
                      tally(allrows,lambda z:laundry not in z['all']),tally(allrows,lambda z:laundry not in z['first3'])])
        if arm[1]=='1':
            assert all(laundry in z['correction']['all'] for z in allrows)
            assert tally(allrows,lambda z:laundry in z['correction']['first3'])==30
    assert table==[[0,0,6],[0,36,36],[36,0,6],[36,36,36]]
    result['5-16']=table
    diffs={}
    for a,b in [('00','10'),('01','11'),('00','01'),('10','11')]:
        diffs[a+'-'+b]=[tally(pairs,lambda r:f(r['conditions'][a])!=f(r['conditions'][b])) for f in
                         (lambda z:set(z['all']),lambda z:z['first3'],lambda z:z['first3'][0])]
    assert list(diffs.values())==[[24,36,24]]*2+[[36,30,0]]*2
    result['fig5-9']=diffs
    cut=[]
    for k in range(1,5):
        counts=[0]*4
        for row in pairs:
            w=row['conditions']
            affected=[]
            for goal in '01':
                a,b=(w[goal+h]['all'] for h in '01')
                assert len(set(a))==len(a) and [x for x in a if x!=laundry]==b
                affected.append(a[:k]!=b[:k])
                assert affected[-1]==(a.index(laundry)<k)
            if k==3 and affected[0]!=affected[1]:
                assert row['devices']==1 and 'easy' in (row['initial'],row['new'])
                assert w['00' if row['initial']=='easy' else '10']['all'][:4]==['ac_clean_filter','ac_temp_up_1c','fridge_temp_setting',laundry]
            counts[2*int(not affected[0])+int(not affected[1])]+=1
        cut.append([k]+counts)
    assert cut==[[1,0,0,0,36],[2,2,8,8,18],[3,24,6,6,0],[4,36,0,0,0]]
    result['5-17']=cut
    paraphrase=read('energy/extra.json')
    assert len(paraphrase)==21
    tests=[]
    for mode in ['shortcut','plain','colloquial','control']:
        group=[z for z in paraphrase if z['mode']==mode]
        tests.append([len(group),tally(group,lambda z:z['later']['priority']==z['expected'])])
        assert all(z['first']['priority']==z['old'] and z['now']['priority']==z['later']['priority'] for z in group)
    assert tests==[[6,6],[6,0],[6,0],[3,3]]
    result['5-18']=tests
    points={(v['people'],v['devices'],v['setting']):v for v in e['extra']}
    assert len(points)==30
    water=[]
    for n in (1,3,5):
        for pack in (0,1):
            assert points[n,pack,'environment']['choices']['all']==points[n,pack,'easy']['choices']['all']
            z=points[n,pack,'money']['values']['water_bathing_shorter']
            v=n*1*9*5*52/1000
            assert z['water']==v
            if not pack:
                assert 'estimated_saving_kwh' not in z['fields'] and 'estimated_saving_co2_kg' not in z['fields']
                assert z['yuan']==round(4*v,2)
            else:
                energy=v*1000*4.186*25/3600/.95
                carbon=energy*.5554
                assert (z['kwh'],z['co2'],z['yuan'])==(round(energy,3),round(carbon,3),round(4*v+energy*.5469,2))
                water.append([v,round(energy,3),round(carbon,3),round(4*v+energy*.4883,2)])
                if n==3:
                    result['sensitivity']=[round(v*1000*4.186*t/3600/eff*.5554,3) for t,eff in [(20,1),(35,.85)]]
                    assert result['sensitivity']==[90.671,186.676]
                    assert round(z['yuan']-water[-1][-1],2)==12.59
                    washer=points[n,pack,'money']['values'][laundry]
                    assert (washer['kwh'],washer['co2'])==(50,27.77)
    assert water==[[2.34,71.603,39.768,44.32],[7.02,214.808,119.304,132.97],[11.70,358.013,198.841,221.62]]
    result['5-19']=water+[[7.02,None,None,28.08]]
    assert [z['active_days'] for z in e['levels']]==[0,1,1]
    assert all(z['record_count']==1 and z['verified_savings'] is None for z in e['levels'])
    return result
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Use python without -O.')
    print(json.dumps(verify(),ensure_ascii=False))
