"""Visibility of a cooling eligibility error. Independent cross-check on both paths."""
from pathlib import Path
import csv,json,collections
W=Path(__file__).resolve().parent
def read(f):
    with (W/(f+'.csv')).open(encoding='utf-8-sig',newline='') as t:return list(csv.DictReader(t))
def run():
    target='ac_temp_up_1c';goals=['environment','money','easy','comfort']
    allow={(v['case'],v['goal']):v['native_order'].split('/') for v in read('grid_pool') if v['mode']=='utility_v2'}
    block={(v['case'],v['goal']):v for v in read('path_check') if v['item']==target}
    drop={(v['case'],v['goal']):v for v in read('grid_delete') if v['drop']==target}
    assert set(block)==set(drop)=={k for k,v in allow.items() if target in v}
    assert len(allow)==384 and len(block)==192 and len({k for k,g in block})==48
    summaries=json.loads((W/'opportunities.json').read_text())['ac_goals']
    compare=collections.defaultdict(dict)
    for key,row in block.items():
        a=allow[key];b=row['order'].split('/')
        assert row['drop']==row['same_pool']==row['rank_same']==row['done_equal']=='True'
        assert set(a)-{target}==set(b) and target not in b and target in a
        assert a==drop[key]['original'].split('/') and b==drop[key]['rescaled'].split('/')
        ix=a.index(target)+1
        assert (a[:3]!=b[:3])==(set(a[:3])!=set(b[:3]))==(ix<=3)
        assert (a[0]!=b[0])==(ix==1)
        compare[key[0]][key[1]]=ix
    hist=collections.Counter(sum(t[g]<=3 for g in goals) for t in compare.values())
    outs={g:[sum(t[g]<=k for t in compare.values()) for k in (1,2,3)] for g in goals}
    for g,v in outs.items():
        assert v[0]==summaries[g]['changed_first'] and v[2]==summaries[g]['changed_top3']
    print('PASS conditional top 1, 2, 3 visibility out of 48',outs)
    print('Configurations observed in 0 to 4 goals:',sorted(hist.items()))
    return outs,hist
if __name__=='__main__':run()

