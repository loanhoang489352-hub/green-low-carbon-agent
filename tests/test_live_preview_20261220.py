from types import SimpleNamespace
import pytest
import paths
from agent.travel.harness import TravelHarness
from agent.travel.skills import TravelHarnessContext
from tests.test_travel_energy_staged_lifecycle_20261218 import _routes
from user_profile.utility_prefs import UtilityPrefStore
from user_profile.belief_extractor import extract_beliefs, apply_extracted_beliefs
from user_profile.belief_ledger import ScopedBeliefStore


@pytest.mark.parametrize("domain", ["travel", "energy"])
def test_last_explicit_save(tmp_path, domain):
    prefs = UtilityPrefStore(tmp_path / "prefs.db")
    reader = UtilityPrefStore(prefs.path)
    store = ScopedBeliefStore(tmp_path / "belief.db")
    def chat(text):
        apply_extracted_beliefs(store, "owner", extract_beliefs(text, domain_hint=domain))
        p = store.project("owner", domain=domain).priority_provenance
        assert p["source"] == "chat_explicit"
        return p
    old = chat("以后我希望省钱优先")
    prefs.set("owner", domain, {"carbon": 1})
    assert reader.get("owner", domain, provenance=old)["carbon"] == 1
    assert reader.get("other", domain) is None
    new = chat("我希望舒适优先")
    assert reader.get("owner", domain, provenance=new) is None
    assert reader.get("owner", domain, provenance=dict(new, source="inferred"))["carbon"] == 1


@pytest.mark.parametrize("scope", ["local", "unknown", "intercity", "cross_province"])
def test_verified_pool(tmp_path, monkeypatch, scope):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    monkeypatch.setattr(paths, "REPORTS_DIR", tmp_path)
    UtilityPrefStore().set("u", "travel", {"time":1})
    base = _routes()[0]
    routes = [dict(base, duration_min=n, line=str(n), recommendation_eligible=n>1) for n in (30,10,1)]
    data = dict(request_kind="route", travel_stage="choosing", route_scope=scope,
                origin="当前位置", destination="合成终点", routes=routes, recommended=routes[0],
                preview_indexes=[2])
    response = SimpleNamespace(message="", intent="travel_planning", tool_result=data, personalization_info={})
    out = TravelHarness().execute(TravelHarnessContext(user_id="u", conversation_id="c", message="怎么走",
                                  route_runner=lambda _: response))
    assert out.personalization_info["travel_harness"]["gates_passed"]
    assert out.tool_result["recommended"]["duration_min"] == 10
    assert out.tool_result.get("preview_indexes") == ([0,1] if scope=="local" else None)
    assert "behavior_scaffold" not in out.personalization_info
    assert not list(tmp_path.rglob("*.html"))


def test_one_turn_never_becomes_session_default(tmp_path, monkeypatch):
    from agent.travel.route_handler import RouteHandler, RouteWork
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    req = SimpleNamespace(origin="甲", destination="乙", mode="all", city="")
    def propose(msg):
        invocation = SimpleNamespace(user_id="u", conversation_id="same", message=msg)
        return RouteHandler(None, req).propose(RouteWork(invocation, req)).arguments["weights"]
    propose("以后我希望舒适优先")
    UtilityPrefStore().set("u", "travel", {"carbon":1})
    assert propose("帮我比较")["carbon"] == 1
    assert propose("这次我希望省钱优先")["cost"] > .25
    assert propose("再帮我比较")["carbon"] == 1
    assert propose("改按省时优先")["duration"] == .65
    assert propose("不要按省时优先")["carbon"] == 1

def test_repeated_save_recomputes_visible_recommendation(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    monkeypatch.setattr(paths, "REPORTS_DIR", tmp_path)
    base = _routes()[0]
    for axis, expected in [("cost", 30), ("time", 10), ("cost", 30)]:
        UtilityPrefStore().set("owner", "travel", {axis: 1})
        routes = [dict(base, duration_min=n, cost_yuan=c, line=str(n), recommendation_eligible=n>1)
                  for n, c in [(30, 2), (10, 8), (1, 0)]]
        data = dict(request_kind="route", travel_stage="choosing", route_scope="local",
                    origin="合成起点", destination="合成终点", routes=routes, recommended=routes[0])
        response = SimpleNamespace(message="", intent="travel_planning", tool_result=data, personalization_info={})
        result = TravelHarness().execute(TravelHarnessContext(
            user_id="owner", conversation_id="same", message="怎么走", route_runner=lambda _: response))
        assert result.tool_result["preview_indexes"] == [0, 1]
        assert result.tool_result["recommended"]["duration_min"] == expected
