"""Capabilities must not confuse database liveness or configuration with readiness."""
import json
import pytest

from server.capabilities import build_capability_report


def report(**changes):
    values = dict(process_alive=True, agent_state="ready", storage_state="ready",
                  retrieval_state="ready", travel_tools_state="ready", energy_rules_state="ready")
    return build_capability_report(**{**values, **changes})


def test_db_ready_does_not_publish_chat_while_agent_starts():
    value = report(agent_state="starting")
    assert value["process_alive"] is True
    assert all(not item["ready"] and item["reason"] == "agent_starting"
               for item in value["capabilities"].values())


@pytest.mark.parametrize("storage", ["starting", "failed", "unknown", "disabled"])
def test_agent_cannot_accept_tasks_without_observed_storage(storage):
    assert all(not item["ready"] for item in report(storage_state=storage)["capabilities"].values())


def test_absent_domain_probes_do_not_inherit_chat_readiness():
    value = build_capability_report(process_alive=True, agent_state="ready", storage_state="ready")
    assert value["capabilities"]["chat"]["ready"]
    assert not value["capabilities"]["travel"]["ready"]
    assert not value["capabilities"]["energy"]["ready"]
    assert value["capabilities"]["travel"]["reason"] == "travel_tools_unknown"


def test_optional_retrieval_failure_preserves_domain_rule_fallbacks():
    value = report(retrieval_state="failed")
    assert all(item["ready"] and item["degraded"] and item["reason"] == "retrieval_failed"
               for item in value["capabilities"].values())


def test_travel_failure_does_not_disable_household_planning():
    value = report(travel_tools_state="failed")["capabilities"]
    assert value["chat"]["ready"] and value["energy"]["ready"]
    assert not value["travel"]["ready"]


def test_process_exit_overrides_previously_ready_observations():
    value = report(process_alive=False)
    assert all(not item["ready"] and item["reason"] == "process_not_running"
               for item in value["capabilities"].values())


@pytest.mark.parametrize("bad", ["configured", "https://provider/?key=synthetic-secret", True, {}])
def test_invalid_or_sensitive_probe_output_is_rejected_without_echo(bad):
    with pytest.raises(ValueError) as exc:
        report(travel_tools_state=bad)
    assert "synthetic-secret" not in str(exc.value)


def test_boolean_strings_are_not_treated_as_process_liveness():
    with pytest.raises(ValueError):
        report(process_alive="false")


def test_report_is_detached_and_contains_only_public_state_codes():
    first = report()
    first["capabilities"]["chat"]["ready"] = False
    second = report()
    assert second["capabilities"]["chat"]["ready"]
    assert "path" not in json.dumps(second)
