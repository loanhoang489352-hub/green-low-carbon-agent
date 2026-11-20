"""Cache semantic judgments without caching user plans, amounts or profiles."""
import json

import httpx
import pytest

from agent.energy import jev_ranker
from agent.energy.models import EnergyAction, HouseholdProfile


def actions(amount=20):
    return [EnergyAction("ac_temp_up_1c", "electricity", "调整空调", "舒适时尝试", 10, amount, 3, 1, "夏天", "standard:x"),
            EnergyAction("fridge_temp_setting", "electricity", "检查冰箱", "依照说明书", 4, 8, 1, 1, "随时", "standard:y")]


@pytest.fixture
def ranking(monkeypatch):
    jev_ranker.reset_rank_cache()
    monkeypatch.setenv("JEV_ENERGY_RANKING_MODE", "active")
    monkeypatch.setenv("JEV_PROVIDER", "openrouter")
    monkeypatch.setenv("JEV_MODEL", "typesafe/jev-1.13")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-fixture-key")
    monkeypatch.setenv("LLM_MOCK", "false")
    real_client = httpx.Client
    calls, control = [], {"status": 200, "choice": "fit"}
    def response(request):
        payload = json.loads(request.content)
        calls.append(payload)
        choice = control["choice"]
        def answer(qid):
            selected = "poor" if qid == "a0" and choice == "fit" else choice
            return {"type": "choice", "choice": selected, "confidence": .95,
                    "probabilities": {key: float(key == selected) for key in jev_ranker.LABELS}}
        return httpx.Response(control["status"], json={"answers": {qid: answer(qid) for qid in payload["questions"]}})
    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(**kw, transport=httpx.MockTransport(response)))
    yield calls, control
    jev_ranker.reset_rank_cache()


def test_repeated_rank_only_reuses_semantics(ranking):
    calls, _ = ranking
    first, applied = jev_ranker.rank_actions(actions(20), HouseholdProfile("private-user-1"))
    second, applied_again = jev_ranker.rank_actions(actions(99), HouseholdProfile("private-user-2"))
    assert applied and applied_again and len(calls) == 1
    assert [a.id for a in first] == [a.id for a in second] == ["fridge_temp_setting", "ac_temp_up_1c"]
    assert second[1].estimated_saving_cny == 99
    assert first[1].estimated_saving_cny == 20
    assert all(a.personalization_rank["cache_hit"] for a in second)
    serialized = str(jev_ranker._rank_cache)
    assert "private-user" not in serialized and "test-fixture-key" not in serialized
    second[0].personalization_rank["judgment"] = "corrupted"
    third, _ = jev_ranker.rank_actions(actions(), HouseholdProfile("private-user-3"))
    assert third[0].personalization_rank["judgment"] == "fit"


def test_changed_confirmed_preferences_and_key_rotation_invalidate(ranking, monkeypatch):
    calls, _ = ranking
    profile = HouseholdProfile("u", priority="easy", confirmed_fields=["priority", "excluded_actions"])
    jev_ranker.rank_actions(actions(), profile)
    profile.priority = "comfort"
    jev_ranker.rank_actions(actions(), profile)
    profile.excluded_actions = ["water_bathing_shorter"]
    jev_ranker.rank_actions(actions(), profile)
    monkeypatch.setenv("OPENROUTER_API_KEY", "rotated-test-key")
    jev_ranker.rank_actions(actions(), profile)
    assert len(calls) == 4


def test_bad_response_is_not_cached(ranking):
    calls, control = ranking
    control["choice"] = "unknown"
    for _ in range(2):
        _, applied = jev_ranker.rank_actions(actions(), HouseholdProfile("u"))
        assert not applied
    assert len(calls) == 2 and not jev_ranker._rank_cache
    control["choice"] = "fit"
    control["status"] = 429
    jev_ranker.rank_actions(actions(), HouseholdProfile("u"))
    assert not jev_ranker._rank_cache


def test_cache_expires_and_has_bounded_capacity(ranking, monkeypatch):
    calls, _ = ranking
    tick = [100.0]
    monkeypatch.setattr(jev_ranker.time, "monotonic", lambda: tick[0])
    monkeypatch.setattr(jev_ranker, "RANK_CACHE_LIMIT", 2)
    profile = HouseholdProfile("u", confirmed_fields=["priority"])
    jev_ranker.rank_actions(actions(), profile)
    tick[0] += jev_ranker.RANK_CACHE_TTL + 1
    jev_ranker.rank_actions(actions(), profile)
    assert len(calls) == 2
    for priority in ["comfort", "environment"]:
        profile.priority = priority
        jev_ranker.rank_actions(actions(), profile)
    assert len(jev_ranker._rank_cache) == 2


def test_shadow_result_does_not_apply_when_reused(ranking, monkeypatch):
    calls, _ = ranking
    monkeypatch.setenv("JEV_ENERGY_RANKING_MODE", "shadow")
    for _ in range(2):
        out, applied = jev_ranker.rank_actions(actions(), HouseholdProfile("u"))
        assert [a.id for a in out] == ["ac_temp_up_1c", "fridge_temp_setting"]
        assert not applied and all(a.personalization_rank is None for a in out)
    assert len(calls) == 1
