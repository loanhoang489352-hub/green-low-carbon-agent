"""Canonical household evidence survives graph projection and actual reasoner prompts.

All names, quantities and timestamps are synthetic. No model/network is used.
"""
from copy import deepcopy
import json

import pytest

from agent.context_builder import ContextBuilder, ContextOptions, _serialize_profile_facts
from agent.llm_reasoner import LLMReasoner, MockLLMClient
from user_profile.profile_graph import UserProfileGraph
from user_profile.user_profile import UserProfileManager
from user_profile.domains import build_domain_summary, profile_memory_context


@pytest.fixture
def manager(tmp_path, monkeypatch):
    manager = UserProfileManager(str(tmp_path / "profiles.db"))
    manager.create_profile("synthetic")
    monkeypatch.setattr("user_profile.user_profile.UserProfileManager", lambda: manager)
    return manager


def set_usage(manager, usage, *, old_value=None):
    old_graph = UserProfileGraph("synthetic")
    if old_value is not None:
        old_graph.add_household_fact("monthly_electricity_bill", old_value, confidence=1.0)
    def mutate(profile):
        profile["behavior_profile"]["home_energy_usage"] = deepcopy(usage)
        profile["graph"] = old_graph.to_dict()
    assert manager.mutate_profile("synthetic", mutate)
    return manager.get_profile("synthetic", refresh=True)


def build():
    return ContextBuilder().build("synthetic", options=ContextOptions(
        include_knowledge=False, include_schema=False))


def test_real_profile_graph_to_reasoner_payload_keeps_estimate_and_revision(manager):
    profile = set_usage(manager, {
        "monthly_electricity_bill": 218,
        "_evidence": {"monthly_electricity_bill": {
            "value": 218, "source": "chat_explicit", "status": "estimated",
            "estimated": True, "period": "month", "confidence": .63,
            "observed_at": "2026-10-22T09:00:00", "confirmed_at": "2026-10-22T09:00:01"}}},
        old_value=777)
    ctx = build()
    client = MockLLMClient('{"explanation":"根据已有设备选择优先行动。","follow_up_questions":[],"confidence":0.8}')
    result = LLMReasoner(client).explain(ctx.profile_section, ctx.knowledge_section,
        ctx.schema_section, {"actions": []}, "请解释方案")
    assert not result.used_template_fallback
    payload = client.calls[0]["user"]
    for text in ("monthly_electricity_bill = 218", "status=estimated", "estimated=true",
                 "period=month", "evidence: chat_explicit", "confidence=0.63",
                 "observed_at=2026-10-22T09:00:00", "confirmed_at=2026-10-22T09:00:01",
                 "revision=" + profile["updated_at"]):
        assert text in payload
    assert "777" not in payload
    assert payload.count("monthly_electricity_bill = 218") == 1


def test_equal_confidence_explicit_correction_replaces_value_and_estimate():
    graph = UserProfileGraph("synthetic")
    graph.add_household_fact("monthly_electricity_bill", 218, confidence=.8,
        status="estimated", estimated=True, period="month", revision="old")
    graph.add_household_fact("monthly_electricity_bill", 205, confidence=.8,
        status="confirmed", period="month", revision="new")
    node = graph.nodes["energy_monthly_electricity_bill"]
    assert node.properties["value"] == 205
    assert node.properties["revision"] == "new"
    assert node.properties["status"] == "confirmed" and node.properties["estimated"] is False
    restored = UserProfileGraph.from_dict(graph.to_dict())
    assert restored.nodes[node.node_id].properties == node.properties
    if graph._graph is not None:
        assert graph._graph.nodes[node.node_id]["properties"] == node.properties


def test_lower_confidence_candidate_ignored_but_canonical_projection_wins():
    graph = UserProfileGraph("synthetic")
    graph.add_household_fact("family_size", 4, confidence=.9)
    graph.add_household_fact("family_size", 3, source="inferred", confidence=.5)
    assert graph.nodes["energy_family_size"].properties["value"] == 4
    graph.add_household_fact("family_size", 3, source="chat_explicit", confidence=.5, authoritative=True)
    assert graph.nodes["energy_family_size"].properties["value"] == 3
    assert next(edge for edge in graph.edges if edge.target == "energy_family_size").weight == .5


@pytest.mark.parametrize("status", ["unknown", "skipped"])
def test_intake_missing_value_does_not_resurrect_stale_graph_number(manager, status):
    set_usage(manager, {"monthly_electricity_bill": None,
        "_intake": {"monthly_electricity_bill": {"status": status, "updated_at": "2026-10-23T09:00:00"}}}, old_value=777)
    payload = build().render()
    assert "monthly_electricity_bill = None" in payload
    assert f"status={status}" in payload and "estimated=false" in payload
    assert "confidence=unknown" in payload
    assert "777" not in payload


@pytest.mark.parametrize("status", ["unknown", "skipped"])
def test_explicit_unknown_evidence_never_outputs_old_numeric_value(manager, status):
    set_usage(manager, {"monthly_electricity_bill": 777,
        "_evidence": {"monthly_electricity_bill": {"value": 777,
            "source": "chat_explicit", "status": status, "estimated": True}}})
    payload = build().render()
    assert "monthly_electricity_bill = None" in payload and "777" not in payload
    assert f"status={status}" in payload and "estimated=false" in payload


def test_stale_or_wrong_type_evidence_cannot_confirm_new_value(manager):
    set_usage(manager, {"uses_gas": False, "monthly_electricity_bill": 205,
        "_evidence": {"uses_gas": {"value": 0, "source": "chat_explicit", "status": "confirmed"},
            "monthly_electricity_bill": {"value": 218, "source": "chat_explicit",
                "status": "estimated", "estimated": True, "period": "month", "confidence": 1.0}}})
    payload = build().render()
    assert "uses_gas = False" in payload and "monthly_electricity_bill = 205" in payload
    assert payload.count("status=unconfirmed") == 2
    assert "estimated=true" not in payload and "period=month" not in payload
    assert "confidence=1.00" not in payload


def test_legacy_no_evidence_is_not_certainty(manager):
    set_usage(manager, {"family_size": 3})
    payload = build().render()
    assert "family_size = 3" in payload
    assert "evidence: legacy_profile" in payload and "status=unconfirmed" in payload
    assert "confidence=unknown" in payload


def test_canonical_metadata_overrides_higher_confidence_legacy_graph(manager):
    set_usage(manager, {"monthly_electricity_bill": 205,
        "_evidence": {"monthly_electricity_bill": {"value": 205, "source": "user_form",
            "status": "confirmed", "confidence": .7, "period": "month"}}}, old_value=777)
    payload = build().render()
    assert "monthly_electricity_bill = 205" in payload and "confidence=0.70" in payload
    assert "777" not in payload and payload.count("monthly_electricity_bill") == 1


def test_newer_unknown_withdraws_old_number_but_later_confirmation_wins(manager):
    usage = {"monthly_electricity_bill": 205,
        "_evidence": {"monthly_electricity_bill": {"value": 205, "source": "chat_explicit",
            "status": "confirmed", "confirmed_at": "2026-10-22T09:00:00"}},
        "_intake": {"monthly_electricity_bill": {"status": "unknown", "updated_at": "2026-10-23T09:00:00"}}}
    set_usage(manager, usage)
    assert "monthly_electricity_bill = None" in build().render()
    usage["_evidence"]["monthly_electricity_bill"]["confirmed_at"] = "2026-10-23T10:00:00"
    set_usage(manager, usage)
    assert "monthly_electricity_bill = 205" in build().render()


def test_status_with_no_value_omits_stale_graph_only_fact(manager):
    set_usage(manager, {}, old_value=777)
    assert "monthly_electricity_bill" not in build().render()


def test_legacy_basic_household_fields_remain_visible_without_false_confirmation(manager):
    def mutate(profile):
        profile["basic_info"].update({"family_type": "3", "region": "beijing"})
        profile["behavior_profile"]["home_energy_usage"] = {}
    assert manager.mutate_profile("synthetic", mutate)
    payload = build().render()
    assert "family_size = 3" in payload and "city = beijing" in payload
    assert payload.count("status=unconfirmed") >= 2


def test_nested_values_and_metadata_keep_existing_pii_redaction():
    graph = UserProfileGraph("synthetic")
    graph.add_household_fact("appliances", ["13800001234"], status="estimated", period="alice@example.com")
    payload = _serialize_profile_facts(graph.n_hop_subgraph()["nodes"])
    assert "13800001234" not in payload and "138****1234" in payload
    assert "alice@example.com" not in payload and "a***@example.com" in payload


def test_small_context_budget_never_cuts_fact_away_from_its_evidence():
    graph = UserProfileGraph("synthetic")
    for index in range(30):
        graph.add_household_fact(f"field_{index}", index, status="estimated", period="month", revision="r" * 80)
    ctx = ContextBuilder(profile_graph_factory=lambda _: graph).build("synthetic",
        options=ContextOptions(include_knowledge=False, include_schema=False, max_chars=500))
    assert ctx.char_count() <= 500 and ctx.meta["truncated"]
    for line in ctx.profile_section.splitlines():
        if "HAS_HOUSEHOLD_FACT" in line:
            assert "status=estimated" in line and "estimated=true" in line and line.endswith("]")


@pytest.mark.parametrize("confidence", [None, "1.0", True, 1.5, -1])
def test_invalid_confidence_never_serializes_as_certain(manager, confidence):
    set_usage(manager, {"family_size": 3,
        "_evidence": {"family_size": {"value": 3, "source": "chat_explicit",
            "status": "confirmed", "confidence": confidence}}})
    assert "confidence=unknown" in build().render()


def test_non_finite_legacy_graph_confidence_is_not_certain():
    graph = UserProfileGraph("synthetic")
    graph.add_household_fact("family_size", 3, confidence=float("nan"))
    assert "confidence=unknown" in _serialize_profile_facts(graph.n_hop_subgraph()["nodes"])


def test_profile_snapshot_preserves_compatible_values_and_inspectable_evidence(manager):
    profile = set_usage(manager, {"family_size": 3, "monthly_electricity_bill": 218,
        "_evidence": {"family_size": {"value": 3, "source": "user_form", "status": "confirmed", "confidence": .9},
            "monthly_electricity_bill": {"value": 218, "source": "chat_explicit", "status": "estimated",
                "estimated": True, "confidence": .63, "period": "month", "confirmed_at": "2026-10-23T09:00:00"}}})
    snapshot = profile_memory_context(profile, "home_energy")
    assert snapshot["confirmed"] == {"home_energy": {"family_size": 3}}
    assert snapshot["estimates"]["home_energy"]["monthly_electricity_bill"] == {
        "value": 218, "estimated": True, "period": "month", "source": "chat_explicit"}
    fact = snapshot["fact_evidence"]["home_energy"]["monthly_electricity_bill"]
    assert fact == {"value": 218, "source": "chat_explicit", "status": "estimated", "confidence": .63,
        "estimated": True, "unit": "CNY", "period": "month", "observed_at": None,
        "confirmed_at": "2026-10-23T09:00:00", "revision": profile["updated_at"]}
    assert set(snapshot["fact_evidence"]) == {"home_energy"}
    client = MockLLMClient('{"explanation":"请按现有资料选择行动。","follow_up_questions":[],"confidence":0.8}')
    LLMReasoner(client).explain(json.dumps(snapshot, ensure_ascii=False), "", "", {"actions": []})
    assert '"confidence": 0.63' in client.calls[0]["user"]
    assert '"revision": "' + profile["updated_at"] + '"' in client.calls[0]["user"]


@pytest.mark.parametrize("status", ["unknown", "skipped"])
def test_profile_snapshot_retains_unknown_status_without_precision_or_missing(manager, status):
    profile = set_usage(manager, {"shower_flow_lpm": None,
        "_intake": {"shower_flow_lpm": {"status": status, "updated_at": "2026-10-23T09:00:00"}}})
    view = build_domain_summary(profile)
    field = next(item for item in view["domains"]["home_energy"]["fields"] if item["field"] == "shower_flow_lpm")
    assert field["status"] == status and field["value"] is None
    assert view["domains"]["home_energy"]["present_count"] == 0
    snapshot = profile_memory_context(profile)
    assert "shower_flow_lpm" not in snapshot["confirmed"]["home_energy"]
    assert "shower_flow_lpm" not in snapshot["estimates"]["home_energy"]
    assert snapshot["fact_evidence"]["home_energy"]["shower_flow_lpm"]["status"] == status
    assert snapshot["intake_answers"]["home_energy"]["shower_flow_lpm"] == {
        "status": status, "value": None, "observed_at": "2026-10-23T09:00:00", "revision": profile["updated_at"]}


def test_profile_snapshot_does_not_launder_old_evidence_confidence_or_clock(manager):
    profile = set_usage(manager, {"monthly_electricity_bill": 205,
        "_evidence": {"monthly_electricity_bill": {"value": 218, "source": "chat_explicit",
            "status": "confirmed", "confidence": 1.0, "confirmed_at": "2026-10-22T09:00:00"}}})
    fact = profile_memory_context(profile)["fact_evidence"]["home_energy"]["monthly_electricity_bill"]
    assert fact["value"] == 205 and fact["status"] == "unconfirmed"
    assert fact["confidence"] is None and fact["confirmed_at"] is None and fact["observed_at"] is None


def test_profile_snapshot_latest_unknown_and_later_confirmation_match_graph_projection(manager):
    usage = {"monthly_electricity_bill": 205,
        "_evidence": {"monthly_electricity_bill": {"value": 205, "source": "chat_explicit",
            "status": "confirmed", "confirmed_at": "2026-10-22T09:00:00"}},
        "_intake": {"monthly_electricity_bill": {"status": "unknown", "updated_at": "2026-10-23T09:00:00"}}}
    profile = set_usage(manager, usage)
    snapshot = profile_memory_context(profile)
    assert "monthly_electricity_bill" not in snapshot["confirmed"]["home_energy"]
    assert snapshot["fact_evidence"]["home_energy"]["monthly_electricity_bill"]["value"] is None
    usage["_evidence"]["monthly_electricity_bill"]["confirmed_at"] = "2026-10-23T10:00:00"
    profile = set_usage(manager, usage)
    snapshot = profile_memory_context(profile)
    assert snapshot["confirmed"]["home_energy"]["monthly_electricity_bill"] == 205
    assert "monthly_electricity_bill" not in snapshot["intake_answers"]["home_energy"]
