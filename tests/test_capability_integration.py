"""Offline fixtures. Can run against the frozen candidate with CAPABILITY_ROOT."""
import importlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

ROOT = Path(os.getenv("CAPABILITY_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / "scripts"))
import mcp_private_server as private
import mcp_mobility_server as mobility
from agent.travel import outdoor
from server.routers import private_sync as sync
from server.errors import APIError
from mcp.registry import MCPRegistry
from mcp.client import MCPClient

NOW = datetime(2027, 1, 1, 9, tzinfo=timezone.utc)


@pytest.mark.parametrize("message,tool", [
    ("200克猪肉换成鸡肉能减排多少", "diet_consumption_lca"),
    ("请比较猪肉和鸡肉的饮食碳足迹", "diet_consumption_lca"),
    ("请安排明晚的谷电充电计划", "ev_and_smart_home_scheduler"),
    ("电车和洗衣机怎么定时最省电", "ev_and_smart_home_scheduler"),
    ("看看家庭能源预算和本月用电超支", "household_energy_budget"),
    ("上海碳普惠凭证对账", "carbon_inclusive_ledger"),
])
def test_calculation_routes(monkeypatch, message, tool):
    from agent.routing.router import Router
    from agent.cognitive_engine import build_global_plan
    from agent.skill_router import ProgressiveSkillRouter
    monkeypatch.setenv("UNDERSTANDING_MODE", "rules")
    demand = Router(None).understand(message)
    assert demand.act == "advise" and demand.domain == "general"
    assert demand.rule == "lifestyle_calculation"
    assert build_global_plan(message, available_tools=[tool]).steps[0].tool_hint == tool
    assert tool in ProgressiveSkillRouter().route(message).selected_tools


def test_no_spurious_calculations():
    from agent.routing.router import lifestyle_calculators
    for text in ["取消家庭能源预算", "忘掉上次的饮食碳足迹", "什么是饮食碳足迹", "碳普惠是什么"]:
        assert not lifestyle_calculators(text)


def test_isolated_host_plugin():
    from agent.tools.registry import ToolRegistry
    from agent.skills.skill import SkillExecutor
    from plugin_system.loader import PluginAPI
    from skill_market.safety import scan_package
    from llm.client import registry_tools_to_openai_format
    reg, skills = ToolRegistry(), SkillExecutor()
    plugin = importlib.util.spec_from_file_location("integration", ROOT / "plugins/green_lifestyle.py")
    module = importlib.util.module_from_spec(plugin)
    plugin.loader.exec_module(module)
    module.register(PluginAPI(tool_registry=reg, skill_executor=skills, router_registry=None, agent_getter=None))
    assert len(skills.list_all()) == 3 and reg.count() == 5
    for name in skills.list_all():
        assert not skills.get(name).validate()
        assert not scan_package(ROOT / "skills" / name.replace("_", "-")).blocks()
    for name in reg.list_all():
        t = reg.get(name)
        assert t.name and t.description and t.parameters and callable(t.execute)
    from unittest.mock import patch
    with patch("agent.tools.get_registry", return_value=reg):
        schema = registry_tools_to_openai_format(["diet_consumption_lca"])
        assert schema[0]["function"]["parameters"]["properties"]["items"]["items"]["type"] == "object"


def test_active_expired_superseded():
    live = {"id": "live", "eventType": {"name": "台风"}, "messageType": {"code": "update", "supersedes": ["old"]}}
    rows = [live, {"id": "old"}, {"id": "expired", "expireTime": "2026-12-31T05:00Z"},
            {"id": "later", "effectiveTime": "2027-01-01T10:00Z"}, {"messageType": {"code": "cancel"}}]
    assert [a["event"] for a in outdoor.active_alerts({"alerts": rows}, NOW)] == ["台风"]


@pytest.mark.parametrize("aqi,pm,kind,blocked", [(150, 150, "", False), (151, 12, "", True),
                                                  (80, 152, "", True), (42, 15, "高温", True)])
def test_outdoor_gate(monkeypatch, aqi, pm, kind, blocked):
    from agent.travel.plan_check import evaluate_cycling_weather
    from agent.decision.scorer import score_travel_routes
    from agent.tools.extended import TravelPlanningTool
    monkeypatch.setenv("QWEATHER_API_HOST", "demo.qweatherapi.com")
    monkeypatch.setenv("QWEATHER_API_KEY", "fixture")
    def fixture(url, **opts):
        if "qweatherapi" in url:
            assert opts["headers"]["X-QW-Api-Key"] == "fixture"
            return {"alerts": [{"eventType": {"name": kind}}] if kind else []}
        return {"current": {"time": NOW.timestamp(), "us_aqi": aqi, "pm2_5": pm}}
    monkeypatch.setattr(outdoor, "fetch_json", fixture)
    info = outdoor.conditions(39.9, 116.4, now=NOW)
    assert bool(info["restriction"]) == blocked
    weather = {"outdoor": info, "temp_c": 22, "weathercode": 0, "cycling_ok": True}
    assert evaluate_cycling_weather(weather)[0] is not blocked
    routes = [dict(type=mode, distance_km=1, duration_min=10, carbon_kg=0) for mode in ("骑行", "步行", "地铁")]
    eligible, excluded, _ = score_travel_routes(routes, weather=weather)
    assert len(excluded) == (2 if blocked else 0)
    if blocked:
        assert [r["type"] for r in eligible] == ["地铁"]
        assert TravelPlanningTool()._recommend_route(routes, weather)["type"] == "地铁"


def test_incomplete_evidence(monkeypatch):
    monkeypatch.delenv("QWEATHER_API_KEY", raising=False)
    monkeypatch.setattr(outdoor, "fetch_json", lambda *a, **kw: {"current": {"time": 1, "us_aqi": 250}})
    info = outdoor.conditions(0, 0, now=NOW)
    assert info["air_status"] == "stale" and info["alert_status"] == "not_configured"
    assert not info["restriction"] and "未核实" in outdoor.summary(info)
    with pytest.raises(ValueError):
        outdoor.conditions(True, 0)


def test_amap(monkeypatch):
    monkeypatch.setenv("GAODE_API_KEY", "test")
    monkeypatch.setattr(mobility, "_nearby", lambda key, loc: [{"name": "站", "extra": "discard"}])
    assert mobility.amap("charging", dict(latitude=30, longitude=120))["pois"] == [{"name": "站"}]
    step = {"road": "测试路", "tmcs": [{"status": "拥堵", "distance": "215"}]}
    monkeypatch.setattr(mobility, "fetch_json", lambda *a, **kw: {"status": "1", "route": {"paths": [{"steps": [step]}]}})
    result = mobility.amap("traffic", dict(origin="120,30", destination="121,31"))
    assert result["segments"] == [{"road": "测试路", "traffic": "拥堵", "distance_m": 215}]


@pytest.mark.parametrize("server,tools", [("rail_server", {"rail_tickets"}), ("amap", {"charging","traffic"}),
                                           ("outdoor", {"conditions"}), ("real_data_server", {"carbon_calc"}),
                                           ("green_domain_server", {"tariff_calculator"}),
                                           ("obsidian", {"obsidian_save"}), ("caldav", {"calendar_put", "calendar_get"})])
def test_server_discovery(server, tools):
    private_server = server in {"obsidian", "caldav"}
    public = MCPRegistry().load_config(str(ROOT / "config/mcp_servers.yaml"))
    assert not {"caldav","obsidian","mock_server"} & {c.name for c in public if c.enabled}
    configs = MCPRegistry().load_config(str(sync._CONFIG)) if private_server else public
    cfg = next(c for c in configs if c.name == server and c.enabled)
    cfg.env = {}
    client = MCPClient(cfg)
    try:
        assert client.connect(), (client.error, client._stderr_tail)
        assert tools.issubset({t.name for t in client.list_tools()})
        if server == "caldav":
            assert "not_configured" in str(client.call_tool("calendar_get", {"event_id":"demo"}))
        if server == "amap":
            assert "not_configured" in str(client.call_tool("charging", dict(latitude=30,longitude=120)))
    finally:
        client.disconnect()


def test_obsidian_identity_and_explicit_write(monkeypatch, tmp_path):
    from agent.energy import delegation
    monkeypatch.setenv("OBSIDIAN_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("GREEN_PRIVATE_USER_ID", "owner")
    monkeypatch.setattr(delegation, "get_delegation_level", lambda uid, **kw: 1)
    outputs = []
    h = NS(current_user={"user_id":"other"},send_json=outputs.append)
    data = {"action":"obsidian_save","arguments":{"title":"../../x","body":"清单\n![](https://test.invalid)"}}
    sync._status(h)
    assert not outputs[-1]["obsidian"]
    with pytest.raises(APIError):
        sync._sync(h, dict(data, confirmed=True))
    h.current_user["user_id"] = "owner"
    for args in [data, dict(data, confirmed=1), dict(data, confirmed=True, user_id="owner")]:
        with pytest.raises(APIError):
            sync._sync(h, args)
    assert not list(tmp_path.iterdir())
    sync._sync(h, dict(data, confirmed=True))
    assert outputs[-1]["result"]["status"] == "saved"
    saved, = (tmp_path/"GreenAgent").glob("*.md")
    assert "\n    ![](" in saved.read_text(encoding="utf-8")
    monkeypatch.setattr(delegation, "get_delegation_level", lambda uid, **kw: 3)
    with pytest.raises(APIError):
        sync._sync(h, dict(data, confirmed=True))


def test_calendar_round_trip_and_conflict(monkeypatch):
    for name,value in dict(CALDAV_URL="https://example.invalid/user/default/",
                           CALDAV_USERNAME="sample", CALDAV_PASSWORD="test").items():
        monkeypatch.setenv(name, value)
    store = {}
    def request(method, url, headers, payload=None):
        assert url.path == "/user/default/green-eco.ics"
        if method == "PUT":
            if store:
                assert headers["If-Match"] == '"a"'
            else:
                assert headers["If-None-Match"] == "*"
            store["data"] = payload
            return 201, b"", None
        return 200, store["data"], '"a"'
    monkeypatch.setattr(private, "_request", request)
    args = {"title": "节能复盘,测试;"*10, "event_id": "eco", "duration_min": 45, "start":"2027-01-04T10:30:00+08:00"}
    assert private.calendar("calendar_put", args)["status"] == "saved"
    assert all(len(line)<=75 for line in store["data"].splitlines())
    event = private.calendar("calendar_get", {"event_id": "eco"})
    assert event["title"] == args["title"] and event["start"] == "2027-01-04T02:30:00+00:00"
    assert private.calendar("calendar_put", dict(args,etag='"b"'))["status"] == "conflict"
    assert private.calendar("calendar_put", dict(args,etag='"a"'))["status"] == "saved"
    with pytest.raises(ValueError):
        private.calendar("calendar_get", {"event_id":"../mine"})
    with pytest.raises(ValueError):
        private.calendar("calendar_put", dict(args,title="x\r\nATTENDEE:x"))


@pytest.mark.parametrize("query,name", [
    ("查高铁票北京南站到南京南站1月4日", "mcp_rail_server_rail_tickets"),
    ("请查指定路段实时路况", "mcp_amap_traffic"),
    ("查附近充电站", "mcp_amap_charging"),
    ("现在空气质量怎么样", "mcp_outdoor_conditions"),
])
def test_query_gates(query, name):
    from agent.skill_router import ProgressiveSkillRouter, requested_mobility_tools
    from agent.tool_dispatcher import _prepare_arguments
    from agent.tool_runtime import RuntimeLimit
    tools = ["knowledge_retrieval", "daily_eco_tip", name]
    assert name in ProgressiveSkillRouter().route(query, available_tools=tools).selected_tools
    assert name in requested_mobility_tools(query)
    assert not requested_mobility_tools("不要" + query)
    with pytest.raises(RuntimeLimit):
        _prepare_arguments(NS(name=name,parameters=[]), {}, {"_memory_user_message":"你好"})


def test_runtime_registration_and_read_only_routes(monkeypatch):
    import asyncio
    import agent.tools.registry as local
    import mcp.registry as remote
    from server.router import RouterRegistry
    from server.routers.system import register_system_routes
    from server.routers.bill_ocr import register_bill_ocr_routes

    reg = MCPRegistry()
    monkeypatch.setattr(remote, "_mcp_registry", reg)
    monkeypatch.setattr(local, "_global_registry", local.ToolRegistry())
    public = [cfg for cfg in reg.load_config(str(ROOT / "config/mcp_servers.yaml")) if cfg.enabled]
    for cfg in public:
        cfg.env = {}
    routes = RouterRegistry()
    register_system_routes(routes)
    register_bill_ocr_routes(routes)
    sync.register_private_sync_routes(routes)
    for method, path in [("GET", "/api/energy/private-sync"), ("POST", "/api/energy/private-sync"),
                         ("POST", "/api/energy/bill-ocr")]:
        assert routes.find(method, path).auth_required
    out = []
    handler = NS(send_json=out.append)
    try:
        asyncio.run(reg.connect_all_async(public))
        routes.find("GET", "/api/mcp/status").handler(handler)
        assert len(out[-1]["servers"]) == 5 and all(s["status"] == "connected" for s in out[-1]["servers"])
        routes.find("GET", "/api/tools-skills").handler(handler)
        names = {t["name"] for t in out[-1]["tools"]}
        assert {"mcp_rail_server_rail_tickets", "mcp_outdoor_conditions", "mcp_amap_traffic",
                "mcp_amap_charging", "mcp_green_domain_server_tariff_calculator",
                "mcp_real_data_server_carbon_calc"} <= names
        assert not any("obsidian" in n or "caldav" in n or "mock" in n for n in names)
    finally:
        reg.shutdown()
