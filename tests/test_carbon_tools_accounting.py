"""Exercise the calculation/query/export tool boundary without a live model."""
import importlib.util
import json
from pathlib import Path

import pytest

from agent.tools.extended import (
    CarbonBehaviorQuantificationTool, CarbonFootprintTool,
    KnowledgeRetrievalTool, ReportExportTool,
)
from carbon.accounting import quantify_behavior
from db.connection import close_all
from user_profile.persistence import BehaviorPersistence


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    instance = BehaviorPersistence(str(tmp_path / "ledger.db"))
    monkeypatch.setattr("user_profile.persistence._persistence", instance)
    monkeypatch.setattr("paths.REPORTS_DIR", tmp_path / "reports")
    yield instance
    close_all()


def record(ledger, user, event, amount=100, details=None, category="electricity_consumption"):
    result = quantify_behavior(category, amount, details)
    return ledger.record_carbon_quantification(user, event, category, amount, "kWh", result)


def test_quantification_is_readonly_and_uses_official_factor(ledger):
    result = CarbonBehaviorQuantificationTool().execute(
        behavior_type="electricity_consumption", amount=100)
    assert result.success
    assert result.data["actual_emission_kg"] == pytest.approx(53.06)
    assert result.data["gas"] == "CO2"
    assert result.data["factor"]["reporting_year"] == 2023
    assert result.data["factor"]["source_url"].startswith("https://www.mee.gov.cn/")
    assert ledger.get_user_events("alice") == []


def test_quantification_requests_missing_baseline_and_rejects_invalid_input():
    tool = CarbonBehaviorQuantificationTool()
    missing = tool.execute(behavior_type="electricity", amount=5)
    assert missing.success and missing.data["avoided_emission_kg"] is None
    assert "baseline_description" in missing.data["missing_fields"]
    assert not tool.execute(behavior_type="electricity_consumption", amount=float("nan")).success
    assert not tool.execute(behavior_type="electricity_consumption", amount=10, details=[]).success


def test_query_uses_real_user_ledger_and_gas_categories(ledger):
    record(ledger, "alice", "a")
    record(ledger, "alice", "lifecycle", details={"boundary": "electricity_lifecycle"})
    record(ledger, "bob", "b", amount=999)
    ledger.record_carbon("alice", "electricity_consumption", -99)
    result = CarbonFootprintTool().execute(user_id="alice", period="month")
    assert result.success
    assert result.data["actual_emission_kg"] == {"CO2": 53.06, "CO2e": 57.77}
    assert result.data["avoided_emission_kg"] == {"CO2": None, "CO2e": None}
    assert result.data["legacy_count"] == 1
    assert result.data["grade"] is None and result.data["comparison"] is None
    assert result.data["net_emission_kg"] is None
    filtered = CarbonFootprintTool().execute(user_id="alice", category="bus")
    assert filtered.success and filtered.data["entries"] == []
    assert filtered.data["legacy_count"] == 0


def test_empty_ledger_does_not_invent_zero_footprint(ledger):
    data = CarbonFootprintTool().execute(user_id="new_user").data
    assert data["total_emission_kg"] is None
    assert data["status"] == "unquantified"


def test_planned_records_do_not_count_as_completed(ledger):
    record(ledger, "alice", "plan", details={"evidence_level": "planned"})
    data = CarbonFootprintTool().execute(user_id="alice").data
    assert data["total_emission_kg"] is None
    assert data["planned_emission_kg"]["actual_emission"]["CO2"] == 53.06


def test_export_uses_recorded_values_provenance_and_safe_path(ledger, tmp_path):
    user = "../alice/unsafe"
    record(ledger, user, "a")
    ledger.record_carbon(user, "old", -100)
    result = ReportExportTool().execute(user_id=user)
    assert result.success
    output = Path(result.data["filepath"])
    assert output.parent == tmp_path / "reports"
    assert "/" not in result.data["filename"]
    text = output.read_text(encoding="utf-8")
    assert "53.060 kgCO2" in text
    assert "因子依据：https://www.mee.gov.cn/" in text
    assert "数据年：2023" in text
    assert "历史口径不明：1" in text
    assert "全国排名" not in text and "等效树木" not in text
    assert "不抵扣实际排放" in text


def test_mixed_boundaries_are_rendered_separately(ledger):
    record(ledger, "alice", "electricity")
    record(ledger, "alice", "walk", amount=2, category="walk")
    data = CarbonFootprintTool().execute(user_id="alice").data
    assert data["actual_emission_kg"]["CO2"] is None
    assert data["boundary_breakdown"]["electricity_generation_co2"]["actual_emission"]["CO2"] == 53.06
    assert data["boundary_breakdown"]["direct_vehicle_operation_only"]["actual_emission"]["CO2"] == 0
    text = ReportExportTool._build_markdown("alice", "近30天", data)
    assert "核算边界：electricity_generation_co2" in text
    assert "核算边界：direct_vehicle_operation_only" in text


def test_dispatch_binds_authenticated_user_instead_of_model_argument(ledger, monkeypatch):
    from agent.tool_dispatcher import dispatch_tool_call
    from agent.tools.registry import ToolRegistry

    record(ledger, "alice", "a")
    record(ledger, "bob", "b", amount=999)
    registry = ToolRegistry()
    registry.register(CarbonFootprintTool())
    monkeypatch.setattr("agent.tools.get_registry", lambda: registry)
    result = dispatch_tool_call("carbon_footprint_query", json.dumps({"user_id": "bob"}),
                                ctx={"user_id": "alice"})
    assert result["success"]
    assert result["output"]["user_id"] == "alice"
    assert result["output"]["actual_emission_kg"]["CO2"] == 53.06
    assert not dispatch_tool_call("carbon_footprint_query", "[]")["success"]


def test_plugin_registers_quantification_tool():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("carbon_test_core_tools", root / "plugins/core_tools.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    names = []
    class API:
        def register_tool(self, tool, **kwargs):
            names.append(tool.name)
    module.register(API())
    assert "carbon_behavior_quantification" in names
    assert "carbon_footprint_query" in names


def test_knowledge_tool_reuses_production_engine_and_correct_directory(monkeypatch):
    from paths import KNOWLEDGE_BASE_DIR
    calls = []
    class Engine:
        def initialize(self, path):
            calls.append(path)
            return True
        def retrieve(self, query, top_k):
            return []
    engine = Engine()
    monkeypatch.setattr("rag.rag_engine.get_rag_engine", lambda: engine)
    result = KnowledgeRetrievalTool().execute(query="节电方法学")
    assert result.success
    assert calls == [str(KNOWLEDGE_BASE_DIR)]


def test_knowledge_tool_reports_initialization_failure(monkeypatch):
    class Engine:
        def initialize(self, path):
            return False
    monkeypatch.setattr("rag.rag_engine.get_rag_engine", lambda: Engine())
    result = KnowledgeRetrievalTool().execute(query="节电方法学")
    assert not result.success


def test_shared_prompt_requires_calculation_and_discloses_unknown():
    from agent.system_prompt import GUARDRAILS, build_react_system_prompt
    assert "CO2或CO2e" in GUARDRAILS
    assert "未知写成零" in GUARDRAILS
    assert "carbon_behavior_quantification" in build_react_system_prompt([])


def test_carbon_dispatch_uses_authenticated_chat_and_blocks_standalone(monkeypatch):
    from types import SimpleNamespace
    from agent.core import EnhancedAgentResponse
    from server.errors import APIError
    from server.routers.chat import register_chat_routes

    routes, calls = {}, []

    class Registry:
        def add_route(self, method, path, handler, **kwargs):
            routes[path] = handler

    def enhanced(user, message, conversation_id, **kwargs):
        calls.append((user, kwargs))
        return EnhancedAgentResponse(message="合成结果", conversation_id="test", intent="knowledge_query")

    monkeypatch.setattr("llm.user_keys.has_key", lambda user: user == "alice")
    monkeypatch.setattr("utils.geolocate.best_location",
                        lambda **kw: SimpleNamespace(to_dict=lambda: {"source": "test"}))
    monkeypatch.setattr("agent.tool_dispatcher.run_react_loop",
                        lambda *a, **kw: pytest.fail("standalone dispatch bypassed the run guard"))
    register_chat_routes(Registry())
    handler = SimpleNamespace(current_user={"user_id": "alice"}, send_json=lambda result: None,
                              agent=SimpleNamespace(chat_enhanced=enhanced))
    request = {"message": "查我的碳足迹", "user_id": "bob", "delegation_level": 0,
               "location": {"source": "forged"}, "tool_names": ["carbon_footprint_query"]}
    with pytest.raises(APIError) as denied:
        routes["/api/agent/react"](handler, request.copy())
    assert denied.value.status == 503 and denied.value.extra["reason_code"] == "EXECUTION_PROTOCOL_NOT_READY"
    assert not calls
    routes["/api/chat/enhanced"](handler, request.copy())
    assert len(calls) == 1 and calls[0][0] == "alice"
    options = calls[0][1]
    assert options["user_location"] == {"source": "test"}
    assert not {"tool_names", "delegation_level", "user_id"} & options.keys()


def test_pet_route_keeps_identity_and_returns_input_error(monkeypatch):
    from types import SimpleNamespace
    from server.routers.pet import register_pet_routes
    seen = {}
    routes = {}
    class Registry:
        def add_route(self, method, path, handler, **kwargs):
            routes[path] = handler
    class Engine:
        def apply_behavior_rewards(self, user, behavior, amount, **kwargs):
            seen["user"] = user
            seen["kwargs"] = kwargs
            raise ValueError("行为数量必须是有限正数")
    monkeypatch.setattr("pet.get_pet_engine", lambda: Engine())
    register_pet_routes(Registry())
    def send_json(result, status=200):
        seen["status"] = status
        seen["result"] = result
    handler = SimpleNamespace(current_user={"user_id": "alice"}, send_json=send_json)
    routes["/api/pet/apply"](handler, {"user_id": "bob", "amount": -1, "event_id": "stable"})
    assert seen["user"] == "alice"
    assert seen["kwargs"]["event_id"] == "stable"
    assert seen["status"] == 400 and seen["result"]["code"] == "INVALID_BEHAVIOR"
