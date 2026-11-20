"""Actual startup function bodies and local schema/route probes; no providers/users."""
import ast
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
from types import SimpleNamespace

import pytest

from server.capability_probe import _SCHEMAS, local_capability_probe, schema_observation
from server.capabilities import build_capability_report
from server.startup_observations import StartupObservations


@pytest.fixture
def observed(monkeypatch):
    from server import startup_observations
    value = StartupObservations()
    monkeypatch.setattr(startup_observations, "_observations", value)
    return value


@pytest.fixture
def local_schemas(tmp_path, monkeypatch):
    import paths
    from db_schema import SCHEMAS
    names = {"accounts": "ACCOUNTS_DB", "profiles": "USER_PROFILES_DB",
             "short_term": "SHORT_TERM_DB", "households": "HOUSEHOLDS_DB"}
    categories = {"profiles": "user_profiles"}
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    result = {}
    for name, schema in _SCHEMAS.items():
        target = tmp_path / (name + ".db")
        # Use the independent real startup schema, not a clone of probe expectations.
        tables = next(tables for _, category, tables in SCHEMAS
                      if category == categories.get(name, name))
        with sqlite3.connect(target) as conn:
            if name == "accounts":
                runtime_ddl(conn, "src/auth/account_manager.py", "_init_database")
            else:
                for _, sql in tables:
                    conn.execute(sql)
            if name == "profiles":
                runtime_ddl(conn, "src/user_profile/user_profile.py", "_init_database")
        monkeypatch.setattr(paths, names[name], target)
        result[name] = target
    return result


def runtime_ddl(conn, filename, function_name):
    """Actual runtime CREATE statements without importing side-effectful modules."""
    source = Path(__file__).resolve().parents[1] / filename
    tree = ast.parse(source.read_text(encoding="utf-8"))
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                 and node.name == function_name]
    assert len(functions) == 1
    for node in ast.walk(functions[0]):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "execute" and node.args
                and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            sql = node.args[0].value
            if sql.lstrip().startswith("CREATE "):
                conn.execute(sql)


@pytest.mark.parametrize(("category", "name"), [("accounts", "accounts"), ("user_profiles", "profiles")])
def test_legacy_registry_table_presence_does_not_prove_runtime_ready(tmp_path, category, name):
    from db_schema import SCHEMAS
    target = tmp_path / (name + ".db")
    tables = next(tables for _, current, tables in SCHEMAS if current == category)
    with sqlite3.connect(target) as conn:
        for _, sql in tables:
            conn.execute(sql)
    assert schema_observation(target, _SCHEMAS[name])["state"] == "failed"


def test_probe_does_not_create_a_missing_database_or_directory(tmp_path):
    target = tmp_path / "absent" / "sensitive-home-path.db"
    assert schema_observation(target, _SCHEMAS["accounts"]) == {
        "state": "failed", "reason": "schema_unavailable"}
    assert not target.parent.exists()


def test_old_household_fixture_missing_plan_columns_is_not_ready(local_schemas):
    path = local_schemas["households"]
    with sqlite3.connect(path) as conn:
        conn.execute("ALTER TABLE household_plans DROP COLUMN variant_id")
    result = schema_observation(path, _SCHEMAS["households"])
    assert result == {"state": "failed", "reason": "required_schema_missing"}


def test_corrupt_database_does_not_leak_filename_or_exception(tmp_path):
    target = tmp_path / "synthetic-secret.db"
    target.write_bytes(b"not a database")
    result = schema_observation(target, _SCHEMAS["accounts"])
    assert result["state"] == "failed"
    assert "synthetic-secret" not in json.dumps(result)
    assert target.read_bytes() == b"not a database"


def test_probe_reads_only_schema_without_mutating_files(local_schemas, monkeypatch):
    before = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in local_schemas.items()}
    statements = []
    connect = sqlite3.connect

    def read_only(*args, **kwargs):
        assert "mode=ro" in args[0] and kwargs["uri"] is True
        conn = connect(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(sqlite3, "connect", read_only)
    result = local_capability_probe()
    assert all(check["state"] == "ready" for check in result["schema_checks"].values())
    assert statements and all(statement.startswith("PRAGMA ") for statement in statements)
    assert before == {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in local_schemas.items()}


def test_db_liveness_does_not_trigger_agent_or_provider_initialization(local_schemas, observed, monkeypatch):
    def forbidden():
        raise AssertionError("agent getter must not be invoked")

    monkeypatch.setitem(sys.modules, "main", SimpleNamespace(get_agent=forbidden))
    result = local_capability_probe()
    assert result["dependencies"]["agent"] == "unknown"
    assert not result["capabilities"]["chat"]["ready"]
    assert result["external_provider_checks"] == "not_performed"
    assert result["dependencies"]["travel_tools"] == "unknown"


def test_partial_domain_failure_is_independent(local_schemas, observed, monkeypatch):
    generation = observed.begin()
    observed.ready(generation, retrieval_state="failed")
    monkeypatch.setitem(sys.modules, "agent.energy.planner", SimpleNamespace(
        EnergyPlanner=lambda: None, APPLIANCE_SAVINGS={"public-template": {}}))
    with sqlite3.connect(local_schemas["households"]) as conn:
        conn.execute("DROP TABLE household_plans")
    value = local_capability_probe()
    assert value["capabilities"]["chat"] == {
        "ready": True, "degraded": True, "reason": "retrieval_failed"}
    assert not value["capabilities"]["energy"]["ready"]
    assert value["capabilities"]["energy"]["reason"] == "energy_storage_failed"


def test_energy_local_rules_loaded_is_not_external_provider_readiness(local_schemas, observed, monkeypatch):
    generation = observed.begin()
    observed.ready(generation, retrieval_state="ready")
    monkeypatch.setitem(sys.modules, "agent.energy.planner", SimpleNamespace(
        EnergyPlanner=lambda: None, APPLIANCE_SAVINGS={"public-template": {}}))
    value = local_capability_probe()
    assert value["capabilities"]["energy"]["ready"]
    assert not value["capabilities"]["travel"]["ready"]
    assert value["observation_scope"] == "local_initialization_schema_and_loaded_rules"


def test_startup_generation_rejects_old_and_duplicate_completion():
    observed = StartupObservations()
    first = observed.begin()
    assert observed.failed(first)
    second = observed.begin()
    assert not observed.ready(first, retrieval_state="ready")
    assert observed.snapshot()["agent"] == "starting"
    assert observed.ready(second, retrieval_state="disabled")
    assert not observed.failed(second)
    snapshot = observed.snapshot()
    snapshot["agent"] = "failed"
    assert observed.snapshot()["agent"] == "ready"


def main_functions():
    source = Path(__file__).resolve().parents[1] / "src/main.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name in {"get_agent", "_initialize_agent"}]
    namespace = {"agent_instance": None, "_agent_init_lock": threading.Lock(), "os": os}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(source), "exec"), namespace)
    return namespace


def test_real_startup_snapshot_does_not_wait_on_initialization_lock(observed, monkeypatch):
    namespace = main_functions()
    entered, release = threading.Event(), threading.Event()
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        entered.set()
        assert release.wait(3)
        return SimpleNamespace(langgraph_agent=None, rag_enabled=True)

    monkeypatch.setitem(sys.modules, "agent.core", SimpleNamespace(GreenAgent=create))
    monkeypatch.setenv("USE_LANGGRAPH", "false")
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(namespace["get_agent"]) for _ in range(5)]
        try:
            assert entered.wait(2)
            # The constructor is still blocked. Snapshot must return immediately.
            assert observed.snapshot()["agent"] == "starting"
            assert namespace["agent_instance"] is None
        finally:
            release.set()
        instances = [future.result(timeout=3) for future in futures]
    assert len(calls) == 1 and all(value is instances[0] for value in instances)
    assert observed.snapshot() == {"generation": 1, "agent": "ready", "retrieval": "ready"}


def test_actual_failed_initialization_is_observable_and_retryable(observed, monkeypatch):
    namespace = main_functions()
    monkeypatch.setenv("USE_LANGGRAPH", "false")

    def fail(**kwargs):
        raise RuntimeError("synthetic-secret exception must not enter report")

    monkeypatch.setitem(sys.modules, "agent.core", SimpleNamespace(GreenAgent=fail))
    with pytest.raises(RuntimeError):
        namespace["get_agent"]()
    assert observed.snapshot()["agent"] == "failed"
    assert "secret" not in json.dumps(observed.snapshot())
    assert namespace["agent_instance"] is None
    monkeypatch.setitem(sys.modules, "agent.core", SimpleNamespace(
        GreenAgent=lambda **kw: SimpleNamespace(langgraph_agent=None, rag_enabled=False)))
    namespace["get_agent"]()
    assert observed.snapshot() == {"generation": 2, "agent": "ready", "retrieval": "failed"}


def test_actual_capability_route_never_accesses_agent_property(local_schemas, observed):
    from server.router import RouterRegistry
    from server.routers.system import register_system_routes

    class Handler:
        @property
        def agent(self):
            raise AssertionError("new capability route must not initialize")

        def send_json(self, payload, **kwargs):
            self.payload = payload
            self.status = kwargs.get("status", 200)

    registry = RouterRegistry()
    register_system_routes(registry)
    route = registry.find("GET", "/api/agent/capabilities")
    assert route is not None and route.auth_required is False
    handler = Handler()
    route.handler(handler)
    assert handler.status == 200
    assert handler.payload["dependencies"]["agent"] == "unknown"
    assert not handler.payload["capabilities"]["chat"]["ready"]


def test_old_ready_keeps_db_scope_and_does_not_run_capability_probe(monkeypatch):
    from server.router import RouterRegistry
    from server.routers.system import register_system_routes
    from server import health, capability_probe

    monkeypatch.setattr(health, "readiness_probe", lambda: {"ready": True, "detail": "fixture db reachable"})
    monkeypatch.setattr(capability_probe, "local_capability_probe", lambda: pytest.fail("old ready changed scope"))
    registry = RouterRegistry()
    register_system_routes(registry)
    values = []
    registry.find("GET", "/api/ready").handler(SimpleNamespace(send_json=lambda payload, **kw: values.append((payload, kw))))
    payload, options = values[0]
    assert options["status"] == 200 and payload["ready"]
    assert payload["scope"] == "accounts_database_reachable"
    assert payload["capabilities_url"] == "/api/agent/capabilities"


def test_real_http_capabilities_and_old_ready_while_agent_is_starting(local_schemas, observed, monkeypatch):
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from server import app
    from server.router import RouterRegistry
    from server.routers.system import register_system_routes

    observed.begin()
    registry = RouterRegistry()
    register_system_routes(registry)
    monkeypatch.setattr(app, "get_registry", lambda: registry)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")

    class Handler(app.create_handler()):
        @property
        def agent(self):
            raise AssertionError("HTTP capability poll triggered initialization")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def get(path):
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    try:
        status, value = get("/api/agent/capabilities")
        assert status == 200 and value["dependencies"]["agent"] == "starting"
        assert not value["capabilities"]["chat"]["ready"]
        status, value = get("/api/ready")
        assert status == 200 and value["ready"] is True
        assert value["scope"] == "accounts_database_reachable"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
