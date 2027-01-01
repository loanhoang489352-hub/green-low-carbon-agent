"""Export only synthetic actions and fixed assumptions for independent re-evaluation."""
import ranking as r
import mechanisms as m
from pathlib import Path
import tempfile
with tempfile.TemporaryDirectory(dir=m.ROOT/'.dev-run') as d:
    m.setup(Path(d))
    rows=[]; weights={}
    for cfg in r.configs():
        for a in r.plan(cfg):
            rows.append(dict(case=cfg['user_id'],city=cfg['city'],people=cfg['family_size'],
                washer=int('洗衣机' in cfg['appliances']),heater=int('电热水器' in cfg['appliances']),
                ac=cfg['ac_temp_setting'],id=a.id,cny=r.get(a,'cny'),carbon=r.get(a,'co2_kg'),difficulty=a.difficulty,
                comfort=m.scr.ACTION_COMFORT_SCORES.get(a.id,.8),frequency=m.scr.ACTION_FREQUENCY_EASE.get(a.id,.8),
                cny_available=int(r.get(a,'cny') is not None),carbon_available=int(r.get(a,'co2_kg') is not None)))
    assert len(rows)==576
    m.csvwrite('action_basis',rows)
    for g in r.goals:weights[g]=m.scr.PRIORITY_WEIGHT_PRESETS[g]
    print(weights);m.save('weights',weights)

