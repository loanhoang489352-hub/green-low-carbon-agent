import json
from pathlib import Path
import sqlite3
from concurrent.futures import ThreadPoolExecutor
import pytest
from user_profile.behavior_store import BehaviorStore, BehaviorConflict

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def store(tmp_path):
    return BehaviorStore(tmp_path / 'private' / 'events.db', ROOT / 'config/behavior_support.json')


def event(eid='a', **kw):
    return dict(consent=True,event_id=eid,behavior_key='commute_transit',scope='2026-W46',kind='outcome',value=True,opportunity_id='2026-11-15-AM',**kw)


def test_empty_is_explicit_prior_without_creating_database(store):
    view = store.state('u','commute_transit','2026-W46')
    assert view['state']['posterior']['mean'] == .5
    assert not store.path.exists()


def test_save_replay_and_one_trial_count(store):
    first = store.append('u', event())
    assert first['receipt']['created'] is True
    assert store.append('u',event())['receipt']['created'] is False
    assert store.append('u',event('b'))['state']['posterior']['alpha'] == 2
    assert store.state('u','commute_transit','2026-W46')['state']['posterior']['mean'] == pytest.approx(2/3)


def test_same_identity_different_payload_conflicts(store):
    store.append('u',event())
    changed=event();changed['value']=False
    with pytest.raises(BehaviorConflict):store.append('u',changed)


def test_correction_and_withdrawal_recompute(store):
    store.append('u',event())
    corrected=event('b',supersedes='a');corrected['value']=False
    assert store.append('u',corrected)['state']['posterior']['beta']==2
    withdrawn=event('c',supersedes='b');withdrawn.update(kind='withdrawal',value=None)
    assert store.append('u',withdrawn)['state']['posterior']['mean']==.5


def test_owner_target_and_time_scope_isolation(store):
    store.append('u',event())
    for owner,target,scope in [('v','commute_transit','2026-W46'),('u','home_reduce_water','2026-W46'),('u','commute_transit','2026-W47')]:
        assert store.state(owner,target,scope)['state']['posterior']['mean']==.5
    assert store.append('v',event())['receipt']['created'] is True


def test_cannot_correct_other_owner_observation(store):
    store.append('u',event())
    with pytest.raises(ValueError):store.append('v',event('b',supersedes='a'))
    assert store.state('v','commute_transit','2026-W46')['events']==[]


@pytest.mark.parametrize('change',[{'consent':False},{'source':'verified_tool'},{'value':'yes'},{'event_id':[]},{'kind':{}},{'scope':''},{'supersedes':'absent'},
                                 {'kind':'withdrawal','value':{'arbitrary':'content'},'supersedes':'absent'}])
def test_invalid_or_unconsented_events_not_saved(store,change):
    data=event();data.update(change)
    with pytest.raises(ValueError):store.append('u',data)
    if store.path.exists():assert store.state('u','commute_transit','2026-W46')['events']==[]


def test_real_database_insert_failure_rolls_back(store):
    store.append('u',event())
    conn=sqlite3.connect(store.path)
    conn.execute("CREATE TRIGGER fail_insert BEFORE INSERT ON behavior_events BEGIN SELECT RAISE(ABORT,'synthetic'); END")
    conn.commit();conn.close()
    with pytest.raises(sqlite3.IntegrityError):store.append('u',event('b'))
    assert len(store.state('u','commute_transit','2026-W46')['events'])==1


def test_concurrent_idempotent_replay(store):
    store.append('u',event('seed'))
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:store.append('u',event('same')),range(2)))
    assert sum(r['receipt']['created'] for r in results)==1


def test_clock_reversal_does_not_reverse_correction_causality(store,monkeypatch):
    from user_profile import behavior_store
    monkeypatch.setattr(behavior_store.time,'time',lambda:100)
    store.append('u',event())
    monkeypatch.setattr(behavior_store.time,'time',lambda:50)
    fixed=event('b',supersedes='a');fixed['value']=False
    store.append('u',fixed)
    assert store.state('u','commute_transit','2026-W46')['state']['posterior']['beta']==2


def test_stage_is_explicit_and_does_not_count_as_outcome(store):
    data=event();data.update(kind='stage',value='准备');data.pop('opportunity_id')
    state=store.append('u',data)['state']
    assert state['ttm']['stage']=='准备'
    assert state['posterior']['mean']==.5


def test_route_auth_first_and_no_body_owner(monkeypatch,store):
    from server.routers import behavior as route
    from server.errors import APIError
    class Registry:
        def __init__(self):self.routes={}
        def add_route(self,m,p,fn,**kw):assert kw['auth_required'];self.routes[m,p]=fn
    class Handler:
        current_user=None
        path='/api/behavior/state?behavior_key=commute_transit&scope=2026-W46&user_id=other'
        def send_json(self,data,**kw):self.sent=data
    registry=Registry();route.register_behavior_routes(registry);handler=Handler()
    monkeypatch.setattr(route,'BehaviorStore',lambda:store)
    with pytest.raises(APIError):registry.routes['POST','/api/behavior/events'](handler,event())
    assert not store.path.exists()
    handler.current_user={'user_id':'u'};data=event();data['user_id']='other'
    registry.routes['POST','/api/behavior/events'](handler,data)
    assert handler.sent['receipt']['saved']
    assert not store.state('other','commute_transit','2026-W46')['events']
