from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import httpx
import pytest
from agent.routing import jev


@pytest.fixture
def router(monkeypatch):
    for key,value in dict(JEV_ROUTING_MODE='active',JEV_PROVIDER='openrouter',
                          JEV_MODEL='typesafe/jev-1.13',OPENROUTER_API_KEY='stub').items():
        monkeypatch.setenv(key,value)
    state = SimpleNamespace(now=7, calls=0, code=403, msg='This model is not available in your region.')
    monkeypatch.setattr(jev, '_REGION_PAUSE', {})
    monkeypatch.setattr(jev, 'time', SimpleNamespace(monotonic=lambda:state.now))
    def stream(*args,**kwargs):
        state.calls += 1
        return httpx.Response(state.code, json={'error':{'message':state.msg}})
    from contextlib import nullcontext
    monkeypatch.setattr(jev.httpx,'Client',lambda **kw: nullcontext(
        SimpleNamespace(stream=lambda *a,**kw:nullcontext(stream(*a,**kw)))))
    def run():
        records=[]
        assert jev.propose('公共交通怎么坐',{},on_result=records.append) is None
        assert 'stub' not in str(records)
        return records[0]['outcome']
    state.run=run
    return state


def test_region_scoped_concurrent_expiry(router,monkeypatch):
    assert router.run()=='region_unavailable'
    router.now+=1799
    with ThreadPoolExecutor(4) as pool:
        assert set(pool.map(lambda _:router.run(),range(10)))=={'region_paused'}
    assert router.calls==1
    with monkeypatch.context() as patch:
        patch.setenv('OPENROUTER_API_KEY','stub-2')
        assert router.run()=='region_unavailable'
    with monkeypatch.context() as patch:
        patch.setenv('JEV_MODEL','typesafe/jev-latest')
        assert router.run()=='region_unavailable'
    assert router.calls==3
    router.now+=1
    assert router.run()=='region_unavailable' and router.calls==4


@pytest.mark.parametrize('code',[401,402,403,429,500])
def test_other_denial_never_pauses(router,code):
    router.code=code
    if code==403:router.msg='Forbidden'
    assert router.run()==router.run()==f'http_{code}'
    assert router.calls==2
