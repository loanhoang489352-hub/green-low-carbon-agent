"""Synthetic, side-effect-free contracts for the ReAct tool trust boundary."""
import contextvars
import json
import sqlite3
import threading
import time
from copy import deepcopy
from types import SimpleNamespace

import pytest

import agent.tool_dispatcher as dispatcher
from agent.tool_runtime import BoundedToolRuntime, RunBudget, RuntimeLimit
from agent.tools.base import BaseTool, ToolResult
from agent.tools.registry import ToolRegistry


class ProbeTool(BaseTool):
    name = "probe"
    description = "Synthetic contract probe"
    parameters = [{"name": "amount", "type": "number", "required": True, "minimum": 0}]

    def __init__(self, name=None, parameters=None):
        super().__init__()
        if name is not None:
            self.name = name
        if parameters is not None:
            self.parameters = parameters
        self.calls = []

    def execute(self, **kwargs):
        self.calls.append(deepcopy(kwargs))
        return ToolResult(True, data=kwargs)


@pytest.fixture
def boundary(monkeypatch):
    registry = ToolRegistry()
    runtime = BoundedToolRuntime(max_workers=2)
    monkeypatch.setattr("agent.tools.get_registry", lambda: registry)
    monkeypatch.setattr(dispatcher, "get_tool_runtime", lambda: runtime)
    yield registry
    runtime.shutdown()


@pytest.mark.parametrize("arguments", [
    '{"amount": 1, "location": {"source": "user_selected"}}',
    '{"amount": "10"}', '{"amount": true}', '{"amount": -1}', '{}',
    '{"amount": NaN}', '[]', 'false', [], False,
])
def test_invalid_model_arguments_never_execute(boundary, arguments):
    tool = ProbeTool()
    boundary.register(tool)
    result = dispatcher.dispatch_tool_call("probe", arguments)
    assert not result["success"]
    assert not tool.calls


def test_permission_check_exception_fails_closed(boundary, monkeypatch):
    tool = ProbeTool()
    boundary.register(tool)
    def failed_check(*args):
        raise RuntimeError("synthetic permission backend failure")
    monkeypatch.setattr("agent.tool_permission.check_tool_permission", failed_check)
    result = dispatcher.dispatch_tool_call("probe", '{"amount": 1}')
    assert result["code"] == "PERMISSION_UNAVAILABLE"
    assert not tool.calls
    assert "synthetic" not in result["error"]


@pytest.mark.parametrize("name", ["confirmed", "permissions", "_admin"])
def test_internal_arguments_rejected_even_if_tool_declares_them(boundary, name):
    tool = ProbeTool(parameters=[{"name": name, "type": "boolean"}])
    boundary.register(tool)
    result = dispatcher.dispatch_tool_call("probe", json.dumps({name: True}))
    assert result["code"] == "INVALID_ARGUMENTS"
    assert not tool.calls


def test_identity_is_bound_and_private_context_is_not_forwarded(boundary):
    tool = ProbeTool(parameters=[{"name": "user_id", "type": "string", "required": True}])
    boundary.register(tool)
    result = dispatcher.dispatch_tool_call("probe", '{"user_id": "other"}', ctx={
        "user_id": "owner", "permissions": {"admin": True}, "confirmed_tools": ["probe"],
        "location": {"lat": 1}, "city": "current", "api_key": "synthetic-secret", "deadline": 999,
    })
    assert result["success"]
    assert tool.calls == [{"user_id": "owner"}]
    assert not dispatcher.dispatch_tool_call("probe", '{"user_id": "other"}')["success"]


def test_server_identity_fills_missing_required_field(boundary):
    tool = ProbeTool(parameters=[{"name": "user_id", "type": "string", "required": True}])
    boundary.register(tool)
    result = dispatcher.dispatch_tool_call("probe", '{}', ctx={"user_id": "owner"})
    assert result["success"] and tool.calls == [{"user_id": "owner"}]


def test_travel_implicit_location_is_trusted_weather_target_city_is_business_data(boundary):
    travel = ProbeTool(name="travel_planning", parameters=[{"name": "origin", "type": "string"}])
    weather = ProbeTool(name="weather_query", parameters=[{"name": "city", "type": "string", "required": True}])
    boundary.register(travel)
    boundary.register(weather)
    context = {"user_id": "owner", "city": "CurrentCity", "location": {"source": "browser", "lat": 2},
               "confirmed": True}
    assert dispatcher.dispatch_tool_call("travel_planning", '{"origin": "here"}', context)["success"]
    assert travel.calls == [{"origin": "here", "user_id": "owner", "city": "CurrentCity",
                             "location": {"source": "browser", "lat": 2}}]
    assert not dispatcher.dispatch_tool_call("travel_planning", '{"origin":"here", "location":{}}', context)["success"]
    assert dispatcher.dispatch_tool_call("weather_query", '{"city":"RequestedCity"}', context)["success"]
    assert weather.calls == [{"city": "RequestedCity"}]


def test_energy_planner_nested_identity_and_preview_are_server_controlled(boundary):
    tool = ProbeTool(name="energy_planner", parameters=[
        {"name": "profile", "type": "object", "required": True},
        {"name": "delegation_level", "type": "number"}, {"name": "save_plan", "type": "boolean"},
    ])
    boundary.register(tool)
    result = dispatcher.dispatch_tool_call("energy_planner", json.dumps({
        "profile": {"user_id": "other", "family_size": 2}, "delegation_level": 0, "save_plan": True}),
        ctx={"user_id": "owner", "delegation_level": 3})
    assert result["success"]
    assert tool.calls[0]["profile"]["user_id"] == "owner"
    assert tool.calls[0]["delegation_level"] == 3 and tool.calls[0]["save_plan"] is False


@pytest.mark.parametrize("name,operation", [("profile_update", None), ("household_profile", "write"),
                                           ("action_tracker", "mark"), ("household_profile", "WRITE"),
                                           ("action_tracker", "MARK")])
def test_preview_rejects_known_profile_and_action_writes(boundary, name, operation):
    tool = ProbeTool(name=name, parameters=[{"name": "user_id", "type": "string"},
                                           {"name": "operation", "type": "string"}])
    boundary.register(tool)
    args = {} if operation is None else {"operation": operation}
    result = dispatcher.dispatch_tool_call(name, json.dumps(args), {"user_id": "owner", "delegation_level": 3})
    assert result["code"] == "PREVIEW_ONLY" and not tool.calls


def test_custom_business_validation_is_enforced(boundary):
    tool = ProbeTool()
    tool.validate = lambda **kwargs: kwargs["amount"] == 3
    boundary.register(tool)
    assert not dispatcher.dispatch_tool_call("probe", '{"amount":1}')["success"]
    assert dispatcher.dispatch_tool_call("probe", '{"amount":3}')["success"]
    assert len(tool.calls) == 1


def test_mcp_original_nested_schema_is_validated_without_leaking_ctx(boundary):
    tool = ProbeTool()
    tool._mcp_tool = SimpleNamespace(input_schema={
        "type": "object", "required": ["payload"], "properties": {"payload": {
            "type": "object", "required": ["mode"], "additionalProperties": False,
            "properties": {"mode": {"type": "string", "enum": ["read"]}},
        }},
    })
    # ProbeTool.validate consumes its own list schema; real MCP uses original
    # list conversion, so provide matching metadata here too.
    tool.parameters = [{"name": "payload", "type": "object", "required": True}]
    boundary.register(tool)
    assert not dispatcher.dispatch_tool_call("probe", '{"payload":{"mode":"write"}}')["success"]
    assert not dispatcher.dispatch_tool_call("probe", '{"payload":{"mode":"read","extra":1}}')["success"]
    assert dispatcher.dispatch_tool_call("probe", '{"payload":{"mode":"read"}}',
                                         {"user_id": "owner", "permissions": {}})["success"]
    assert tool.calls == [{"payload": {"mode": "read"}}]


def test_strict_plugin_is_not_given_arbitrary_context(boundary):
    tool = ProbeTool(parameters=[{"name": "operation", "type": "string"}])
    def execute(operation="read", **kwargs):
        assert not kwargs
        return ToolResult(True, data={"operation": operation})
    tool.execute = execute
    boundary.register(tool)
    assert dispatcher.dispatch_tool_call("probe", '{}', {"user_id": "owner", "city": "Current"})["success"]


def test_runtime_copies_contextvars_and_returns_capacity_only_after_real_exit():
    runtime = BoundedToolRuntime(max_workers=1)
    release, started = threading.Event(), threading.Event()
    identity = contextvars.ContextVar("synthetic_user", default="wrong")
    token = identity.set("owner")
    observed = []
    def slow_call():
        observed.append(identity.get())
        started.set()
        release.wait(2)
        return "finished"
    try:
        before = time.monotonic()
        with pytest.raises(RuntimeLimit) as first:
            runtime.execute(slow_call, timeout_seconds=0.02)
        assert first.value.code == "TOOL_TIMEOUT" and first.value.may_still_run
        assert time.monotonic() - before < 0.5 and started.is_set()
        with pytest.raises(RuntimeLimit) as second:
            runtime.execute(lambda: "must not start", timeout_seconds=0.1)
        assert second.value.code == "TOOL_CAPACITY"
        assert observed == ["owner"]
    finally:
        release.set()
        runtime.shutdown()
        identity.reset(token)


def test_dispatch_timeout_includes_uncertain_execution_state(boundary):
    tool, release = ProbeTool(), threading.Event()
    def slow(**kwargs):
        release.wait(2)
        return ToolResult(True)
    tool.execute = slow
    boundary.register(tool)
    try:
        result = dispatcher.dispatch_tool_call("probe", '{"amount":1}', timeout_seconds=0.01)
        assert result["code"] == "TOOL_TIMEOUT" and result["may_still_run"]
    finally:
        release.set()


def response(content="", calls=None):
    return SimpleNamespace(content=content, tool_calls=calls or [], error=None)


def call(name="probe", tid="t1"):
    return {"id": tid, "name": name, "arguments": '{"amount":1}'}


@pytest.fixture
def loop_setup(monkeypatch):
    monkeypatch.setattr(dispatcher, "registry_tools_to_openai_format", lambda *_: [
        {"type": "function", "function": {"name": "probe"}}])
    executions = []
    def dispatch(name, args, **kwargs):
        executions.append((name, args, kwargs))
        return {"success": True, "output": {"amount": 1}}
    monkeypatch.setattr(dispatcher, "dispatch_tool_call", dispatch)
    return executions


class FakeLLM:
    def __init__(self, answers):
        self.answers = iter(answers)
        self.calls = 0

    def chat(self, *args, **kwargs):
        self.calls += 1
        return next(self.answers)


def test_react_tool_count_budget_stops_unstarted_operations(loop_setup):
    llm = FakeLLM([response(calls=[call(tid="one"), call(tid="two")]), response("done")])
    result = dispatcher.run_react_loop([{"role": "user", "content": "synthetic"}], llm, max_tool_calls=1)
    assert len(loop_setup) == 1
    assert result["tool_calls"][1]["code"] == "TOOL_CALL_BUDGET"
    assert result["budget"]["tool_calls"] == 1


def test_react_refuses_tool_not_exposed_this_turn(loop_setup):
    llm = FakeLLM([response(calls=[call("hidden")]), response("cannot execute")])
    result = dispatcher.run_react_loop([{"role": "user", "content": "test"}], llm)
    assert not loop_setup and result["tool_calls"][0]["code"] == "TOOL_NOT_EXPOSED"


def test_late_model_response_does_not_start_tools_after_deadline(loop_setup):
    clock = [0.0]
    budget = RunBudget(timeout_seconds=2, clock=lambda: clock[0])
    def chat(*args, **kwargs):
        clock[0] += 3
        return response(calls=[call()])
    result = dispatcher.run_react_loop([{"role": "user", "content": "test"}], SimpleNamespace(chat=chat), budget=budget)
    assert not loop_setup and result["error_code"] == "RUN_DEADLINE"
    assert result["budget"]["model_calls"] == 1


def test_max_steps_finalization_obeys_same_model_budget(loop_setup):
    llm = FakeLLM([response(calls=[call()])])
    result = dispatcher.run_react_loop([{"role": "user", "content": "test"}], llm, max_steps=1, max_model_calls=1)
    assert llm.calls == 1 and result["error_code"] == "MODEL_CALL_BUDGET"


def test_reflection_is_skipped_truthfully_when_no_model_budget_remains(loop_setup):
    llm = FakeLLM([response(calls=[call()]), response("draft")])
    result = dispatcher.run_react_loop([{"role": "user", "content": "test"}], llm, reflect=True, max_model_calls=2)
    assert llm.calls == 2 and result["content"] == "draft"
    assert result["reflection"] == {"verdict": "not_run", "revised": False, "reason": "run_budget_exhausted"}


def test_reflection_revision_cannot_bypass_call_budget(loop_setup):
    llm = FakeLLM([response(calls=[call()]), response("draft"), response('{"verdict":"wrong","critique":"synthetic"}')])
    result = dispatcher.run_react_loop([{"role": "user", "content": "test"}], llm, reflect=True, max_model_calls=3)
    assert llm.calls == 3 and result["content"] == "draft"
    assert result["reflection"]["revised"] is False
    assert result["reflection"]["budget_stop"] == "MODEL_CALL_BUDGET"


def test_same_tool_not_restarted_while_timeout_outcome_uncertain(loop_setup, monkeypatch):
    calls = []
    def timed_out(*args, **kwargs):
        calls.append(1)
        return {"success": False, "error": "synthetic timeout", "code": "TOOL_TIMEOUT", "may_still_run": True}
    monkeypatch.setattr(dispatcher, "dispatch_tool_call", timed_out)
    llm = FakeLLM([response(calls=[call(tid="one"), call(tid="two")]), response("not repeated")])
    result = dispatcher.run_react_loop([{"role": "user", "content": "test"}], llm)
    assert len(calls) == 1 and result["tool_calls"][1]["code"] == "TOOL_STILL_RUNNING"


def test_oversize_tool_batch_starts_nothing(loop_setup):
    llm = FakeLLM([response(calls=[call(tid=str(i)) for i in range(65)])])
    result = dispatcher.run_react_loop([{"role": "user", "content": "test"}], llm)
    assert not loop_setup and result["error_code"] == "TOOL_CALL_BUDGET"


@pytest.mark.parametrize("stored,expected", [(0, 0), (1, 1), (2, 2), (3, 3), (None, 1)])
def test_strict_delegation_reads_valid_config_and_preserves_zero(tmp_path, monkeypatch, stored, expected):
    from agent.energy import delegation
    with sqlite3.connect(tmp_path / "delegation.db") as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE household_profiles(user_id TEXT PRIMARY KEY, delegation_level)")
        connection.execute("INSERT INTO household_profiles VALUES (?,?)", ("owner", stored))
        monkeypatch.setattr(delegation, "_get_conn", lambda: connection)
        assert delegation.get_delegation_level("owner", strict=True) == expected
        assert delegation.get_delegation_level("new-user", strict=True) == 1


@pytest.mark.parametrize("stored", ["unknown", 4, -1, 0.5, b"1"])
def test_strict_delegation_rejects_invalid_stored_permissions(tmp_path, monkeypatch, stored):
    from agent.energy import delegation
    with sqlite3.connect(tmp_path / "invalid-delegation.db") as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE household_profiles(user_id TEXT PRIMARY KEY, delegation_level)")
        connection.execute("INSERT INTO household_profiles VALUES (?,?)", ("owner", stored))
        monkeypatch.setattr(delegation, "_get_conn", lambda: connection)
        with pytest.raises(delegation.DelegationReadError):
            delegation.get_delegation_level("owner", strict=True)


def test_strict_delegation_database_failure_does_not_become_permission_one(tmp_path, monkeypatch):
    from agent.energy import delegation
    with sqlite3.connect(tmp_path / "missing-table.db") as connection:
        monkeypatch.setattr(delegation, "_get_conn", lambda: connection)
        assert delegation.get_delegation_level("owner") == 1  # Legacy API remains compatible.
        with pytest.raises(delegation.DelegationReadError):
            delegation.get_delegation_level("owner", strict=True)


@pytest.mark.parametrize("level", [0, 1, 2, 3])
@pytest.mark.parametrize("blocked", [False, True])
def test_real_energy_tool_obeys_permission_for_blocked_and_normal_plans(boundary, tmp_path, monkeypatch, level, blocked):
    """Real tool + real deterministic planner + isolated SQLite, no FakePlanner."""
    from agent.energy import planner
    from agent.skills.energy_planning_skill import EnergyPlannerTool
    energy_db = tmp_path / "energy-actions.db"
    monkeypatch.setattr(planner, "ENERGY_ACTIONS_DB", energy_db)
    monkeypatch.setenv("LLM_MOCK", "true")
    monkeypatch.setenv("JEV_ENERGY_RANKING", "off")
    if level in (0, 1):
        with sqlite3.connect(energy_db) as connection:
            connection.execute("""CREATE TABLE energy_plans (
                plan_id TEXT PRIMARY KEY, user_id TEXT, profile_snapshot TEXT, actions TEXT,
                total_saving_cny REAL, total_saving_co2_kg REAL, status TEXT, created_at TEXT)""")
    boundary.register(EnergyPlannerTool())
    result = dispatcher.dispatch_tool_call("energy_planner", json.dumps({
        "profile": {"user_id": "other", "city": "北京", "family_size": 3, "home_size_sqm": 90,
                    "monthly_electricity_bill": 200, "appliances": [] if blocked else ["冰箱"]},
        "save_plan": True, "delegation_level": 0,
    }), ctx={"user_id": "owner", "delegation_level": level})
    assert result["success"]
    output = result["output"]
    assert output["plan"]["blocked"] is blocked
    expected_status = "blocked" if blocked else "active"
    assert output["plan"]["status"] == expected_status
    assert output["delegation_level"] == level
    assert output["persisted"] is (level in (0, 1))
    if level in (2, 3):
        assert not energy_db.exists(), "Preview/confirmation must not even open the plan DB for writing."
    else:
        with sqlite3.connect(energy_db) as connection:
            rows = connection.execute("SELECT user_id, status FROM energy_plans").fetchall()
        assert rows == [("owner", expected_status)]
