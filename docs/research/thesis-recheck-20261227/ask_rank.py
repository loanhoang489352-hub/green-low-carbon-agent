"""Call the sealed scorer and compare every ranking used for every nonempty subset of the original candidate pools."""
import itertools,tempfile
from pathlib import Path
import pathway as p
from pathway import r,m
def main():
    rows=[]
    for cfg in r.configs():
        base=r.plan(cfg,'money')
        ids=sorted(r.ids(base))
        for goal in r.goals:
            full=r.rsrt(base,goal)
            for n in range(len(ids)):
                for drop in itertools.combinations(ids,n):
                    z=[x for x in base if x.id not in drop]
                    assert z
                    order=r.rsrt(z,goal)
                    assert order==r.independent(z,goal)
                    fixed=r.independent(z,goal,anchor=r.maxima(base))
                    assert fixed==[x for x in full if x not in drop]
                    rows.append(dict(case=cfg['user_id'],goal=goal,removed=' '.join(drop),sequence=' '.join(order)))
    m.csvwrite('anchor_orders',rows)
    prior=[s for s in rows if len(s['removed'].split())<=3]
    m.csvwrite('ask_orders',prior)
    print('distinct calls recorded',len(rows))
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='stopping-',dir=m.ROOT/'.dev-run') as t:
        p.setup(Path(t))
        try:main()
        finally:p.close()
