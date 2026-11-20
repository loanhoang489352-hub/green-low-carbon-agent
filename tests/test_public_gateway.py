"""Public-entry boundaries tested with fake identities and temporary reports."""
from copy import deepcopy
from io import BytesIO
from types import SimpleNamespace

import pytest

from server import app
from server.router import RouterRegistry


class FakeHandler(app.RoutedRequestHandler):
    def send_json(self, data, status=200):
        self.response_json, self.response_status = data, status

    def send_response_only(self, status, message=None):
        self.response_status = status

    def send_header(self, name, value):
        self.response_headers[name] = value

    def end_headers(self):
        pass


def make_handler(path, *, token=None, body=b"{}"):
    handler = FakeHandler.__new__(FakeHandler)
    handler.path = path
    handler.headers = {"Content-Length": str(len(body))}
    if token:
        handler.headers["Authorization"] = "Bearer " + token
    handler.client_address = ("127.0.0.1", 12345)
    handler.rfile, handler.wfile = BytesIO(body), BytesIO()
    handler.response_status, handler.response_json = None, None
    handler.response_headers = {}
    return handler


@pytest.fixture
def isolated_gateway(monkeypatch):
    registry = RouterRegistry()
    monkeypatch.setattr(app, "get_registry", lambda: registry)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    monkeypatch.setenv("PUBLIC_GATEWAY", "true")
    monkeypatch.setenv("PUBLIC_CHAT_TRANSPORT", "sse")
    monkeypatch.setattr(app, "_is_audit_endpoint", lambda *args: False)
    from server.middleware import audit
    monkeypatch.setattr(audit, "record_audit", lambda **kwargs: None)
    from observability import metrics
    monkeypatch.setattr(metrics, "get_metrics_collector", lambda: SimpleNamespace(
        record_endpoint_latency=lambda *args: None))

    def verify(headers, body=None):
        token = headers.get("Authorization", "").removeprefix("Bearer ")
        if token in {"alice", "bob"}:
            return {"user_id": token, "account_id": "account-" + token}
        return None

    monkeypatch.setattr(FakeHandler, "_auth_account_mgr", SimpleNamespace(verify_token=verify), raising=False)
    return registry


INTERNAL_ENDPOINTS = [
    ("GET", "/api/metrics"), ("GET", "/api/mcp/status"),
    ("GET", "/api/tools-skills"), ("GET", "/api/jev/status"),
    ("POST", "/api/agent/react"), ("POST", "/api/knowledge/reload"),
    ("POST", "/api/feedback/negative"), ("POST", "/api/feedback/stats"),
    ("POST", "/api/feedback/message"), ("POST", "/api/policy/check-updates"),
    ("POST", "/api/plugins/reload"), ("POST", "/api/tools/register"),
    ("GET", "/api/debug/state"),
]


@pytest.mark.parametrize("method,path", INTERNAL_ENDPOINTS)
def test_internal_endpoints_closed_even_with_valid_login(isolated_gateway, method, path):
    def should_not_run(handler, data):
        raise AssertionError("public request reached an internal handler")
    isolated_gateway.add_route(method, path, should_not_run, auth_required=False)
    handler = make_handler(path + "?ignored=1", token="alice")
    handler._dispatch(method)
    assert handler.response_status == 404
    assert handler.response_json["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize("method,path", INTERNAL_ENDPOINTS)
def test_development_endpoints_keep_existing_contract(monkeypatch, isolated_gateway, method, path):
    monkeypatch.delenv("PUBLIC_GATEWAY")
    isolated_gateway.add_route(method, path, lambda handler: handler.send_json({"ok": True}), auth_required=False)
    handler = make_handler(path)
    handler._dispatch(method)
    assert handler.response_status == 200


@pytest.mark.parametrize("path", ["/", "/api/health", "/api/ready", "/api/capabilities",
    "/api/knowledge/stats", "/api/rag/stats", "/api/policy/latest", "/api/policy/summary"])
def test_ordinary_public_reads_remain_available(isolated_gateway, path):
    isolated_gateway.add_route("GET", path, lambda handler: handler.send_json({"ok": True}), auth_required=False)
    handler = make_handler(path)
    handler._dispatch("GET")
    assert handler.response_status == 200


def test_public_instance_cannot_disable_auth(monkeypatch, isolated_gateway):
    monkeypatch.setattr(app, "is_auth_enabled", lambda: False)
    isolated_gateway.add_route("POST", "/api/chat/jobs", lambda handler, data: handler.send_json({"ok": True}))
    missing = make_handler("/api/chat/jobs")
    missing._dispatch("POST")
    assert missing.response_status == 401
    valid = make_handler("/api/chat/jobs", token="alice")
    valid._dispatch("POST")
    assert valid.response_status == 200


@pytest.mark.parametrize("token,expected", [(None, "anonymous"), ("invalid", "anonymous"), ("alice", "alice")])
def test_geolocate_ignores_query_user_id(monkeypatch, isolated_gateway, token, expected):
    from server.routers.system import register_system_routes
    from utils import geolocate
    calls = []
    def best_location(handler=None, user_id=None):
        calls.append(user_id)
        return SimpleNamespace(to_dict=lambda: {"source": "fixture"})
    monkeypatch.setattr(geolocate, "best_location", best_location)
    register_system_routes(isolated_gateway)
    handler = make_handler("/api/geolocate?user_id=victim", token=token)
    # A keep-alive request must not reuse a prior request's identity.
    handler.current_user = {"user_id": "stale-other-user"}
    handler._dispatch("GET")
    assert handler.response_status == 200
    assert calls == [expected]


@pytest.mark.parametrize("token,status", [(None, 200), ("invalid", 200), ("alice", 200), ("bob", 403)])
def test_report_capability_and_authenticated_ownership(monkeypatch, isolated_gateway, tmp_path, token, status):
    from server.routers import reports
    monkeypatch.setattr(reports, "_REPORTS_ROOT", tmp_path / "reports")
    relative = "by-user/alice/2026/10/energy_plan_synthetic_secret.html"
    target = reports._REPORTS_ROOT / relative
    target.parent.mkdir(parents=True)
    target.write_text("<html>synthetic fixture</html>", encoding="utf-8")
    reports.register_report_routes(isolated_gateway)
    handler = make_handler("/api/reports/" + relative + "?test=1", token=token)
    handler._dispatch("GET")
    assert handler.response_status == status
    if status == 200:
        assert handler.wfile.getvalue() == b"<html>synthetic fixture</html>"
        assert handler.response_headers["Referrer-Policy"] == "no-referrer"
        assert handler.response_headers["Cache-Control"] == "no-store"


def test_report_owner_check_uses_directory_segment(monkeypatch, isolated_gateway, tmp_path):
    from server.routers import reports
    monkeypatch.setattr(reports, "_REPORTS_ROOT", tmp_path)
    relative = "by-user/bob/2026/10/alice/fixture.html"
    target = tmp_path / relative
    target.parent.mkdir(parents=True)
    target.write_text("synthetic", encoding="utf-8")
    reports.register_report_routes(isolated_gateway)
    handler = make_handler("/api/reports/" + relative, token="alice")
    handler._dispatch("GET")
    assert handler.response_status == 403


def test_report_cannot_escape_to_same_prefix_sibling(monkeypatch, tmp_path):
    from server.routers import reports
    root = tmp_path / "reports"
    monkeypatch.setattr(reports, "_REPORTS_ROOT", root)
    with pytest.raises(ValueError):
        reports._safe_resolve("..\\reports-other\\fixture.html")


@pytest.mark.parametrize("public_base", [None, "https://synthetic.example/"])
def test_energy_report_links_use_same_origin(monkeypatch, tmp_path, public_base):
    from agent.core import GreenAgent
    from agent.energy import household_store, delegation, weekly
    import paths
    monkeypatch.setenv("JEV_ENERGY_RANKING_MODE", "off")
    if public_base:
        monkeypatch.setenv("PUBLIC_BASE_URL", public_base)
    else:
        monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.setattr(paths, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(household_store, "load_profile", lambda uid: None)
    monkeypatch.setattr(delegation, "get_delegation_level", lambda uid, **kw: 3)
    monkeypatch.setattr(weekly, "WeeklyEnergy", lambda: SimpleNamespace(exclusions=lambda uid: []))
    profile = {"basic_info": {"family_type": "2", "region": "上海"},
        "behavior_profile": {"home_energy_usage": {"appliances": ["冰箱"],
        "uses_gas": False, "monthly_electricity_bill": 150}}}
    agent = GreenAgent.__new__(GreenAgent)
    agent.profile_manager = SimpleNamespace(get_profile=lambda *args, **kwargs: deepcopy(profile))
    response = agent._handle_energy_planning("synthetic", "帮我家庭节能", "synthetic-conversation", None)
    url = response.personalization_info["html_report_url"]
    assert url and url.startswith("/api/reports/by-user/synthetic/")
    assert "localhost" not in response.message
    expected = (public_base or "").rstrip("/") + url
    assert f"]({expected})" in response.message
    assert list((tmp_path / "reports").rglob("*.html"))


@pytest.mark.parametrize("peer,trusted,headers,expected", [
    ("203.0.113.10", "127.0.0.1", {"CF-Connecting-IP": "198.51.100.5"}, "203.0.113.10"),
    ("127.0.0.1", "", {"CF-Connecting-IP": "198.51.100.5"}, "127.0.0.1"),
    ("127.0.0.1", "127.0.0.1", {"CF-Connecting-IP": "198.51.100.5", "X-Forwarded-For": "192.0.2.5"}, "198.51.100.5"),
    ("127.0.0.1", "127.0.0.1", {"CF-Connecting-IP": "2001:db8::5"}, "2001:db8::5"),
    ("127.0.0.1", "127.0.0.1", {"CF-Connecting-IP": "garbage"}, "127.0.0.1"),
    ("127.0.0.1", "127.0.0.1", {"X-Forwarded-For": "198.51.100.5"}, "198.51.100.5"),
    ("127.0.0.1", "127.0.0.1", {"X-Forwarded-For": "192.0.2.99, 198.51.100.5"}, "198.51.100.5"),
    ("127.0.0.1", "127.0.0.1,10.0.0.2", {"X-Forwarded-For": "192.0.2.99, 198.51.100.5, 10.0.0.2"}, "198.51.100.5"),
    ("127.0.0.1", "127.0.0.1", {"X-Forwarded-For": "garbage, 198.51.100.5"}, "127.0.0.1"),
    ("127.0.0.1", "127.0.0.1", {"X-Forwarded-For": "127.0.0.1"}, "127.0.0.1"),
])
def test_trusted_proxy_ip_validation(monkeypatch, peer, trusted, headers, expected):
    from server.middleware.rate_limit import resolve_client_ip, RateLimiter
    monkeypatch.setenv("TRUSTED_PROXY_IPS", trusted)
    handler = SimpleNamespace(client_address=(peer, 1234), headers=headers)
    assert resolve_client_ip(handler) == expected
    assert RateLimiter()._client_ip(handler) == expected


def test_cloudflare_visitors_have_separate_buckets(monkeypatch):
    from server.middleware.rate_limit import RateLimiter
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1")
    limiter = RateLimiter(max_requests=1)
    alice = SimpleNamespace(client_address=("127.0.0.1", 1), headers={"CF-Connecting-IP": "198.51.100.5"})
    bob = SimpleNamespace(client_address=("127.0.0.1", 2), headers={"CF-Connecting-IP": "198.51.100.6"})
    assert limiter.check(alice)[0]
    assert not limiter.check(alice)[0]
    assert limiter.check(bob)[0]


def test_dispatch_audit_uses_same_cloudflare_ip(monkeypatch, isolated_gateway):
    from server.middleware import audit
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1")
    monkeypatch.setattr(app, "_is_audit_endpoint", lambda *args: True)
    records = []
    monkeypatch.setattr(audit, "record_audit", lambda **kwargs: records.append(kwargs))
    isolated_gateway.add_route("POST", "/api/feedback", lambda handler, data: handler.send_json({"ok": True}))
    handler = make_handler("/api/feedback", token="alice")
    handler.headers["CF-Connecting-IP"] = "198.51.100.5"
    handler._dispatch("POST")
    assert handler.response_status == 200
    assert len(records) == 1
    assert records[0]["ip"] == "198.51.100.5"


@pytest.mark.parametrize("path", ["/api/chat", "/api/chat/enhanced", "/api/chat/stream", "/api/chat/stream-trace"])
@pytest.mark.parametrize("public,transport,status", [("true", "polling", 404), ("true", "sse", 200), ("false", "polling", 200)])
def test_polling_public_instance_closes_legacy_execution(monkeypatch, isolated_gateway, path, public, transport, status):
    monkeypatch.setenv("PUBLIC_GATEWAY", public)
    monkeypatch.setenv("PUBLIC_CHAT_TRANSPORT", transport)
    isolated_gateway.add_route("POST", path, lambda handler, data: handler.send_json({"ok": True}))
    handler = make_handler(path, token="alice")
    handler._dispatch("POST")
    assert handler.response_status == status


def test_polling_instance_preserves_jobs_and_capabilities(monkeypatch, isolated_gateway):
    monkeypatch.setenv("PUBLIC_CHAT_TRANSPORT", "polling")
    for method, path, auth_required in [
        ("GET", "/api/chat/capabilities", False),
        ("POST", "/api/chat/jobs", True),
        ("GET", "/api/chat/jobs/synthetic-job", True),
    ]:
        isolated_gateway.add_route(method, path, lambda handler: handler.send_json({"ok": True}), auth_required=auth_required)
        handler = make_handler(path, token="alice")
        handler._dispatch(method)
        assert handler.response_status == 200


@pytest.mark.parametrize("method,path,expected", [
    ("POST", "/api/chat/jobs", True), ("GET", "/api/chat/jobs/job", False),
    ("POST", "/api/chat/jobs/job", False), ("GET", "/api/chat/capabilities", False),
    ("POST", "/api/chat/capabilities", False),
])
def test_job_and_capability_audit_policy(method, path, expected):
    assert app._is_audit_endpoint(path, method) == expected


def test_failed_job_poll_does_not_write_chat_audit(monkeypatch, isolated_gateway):
    from server.errors import APIError
    from server.middleware import audit
    records = []
    monkeypatch.setattr(audit, "record_audit", lambda **kwargs: records.append(kwargs))
    def expired(handler):
        raise APIError("NOT_FOUND", "Synthetic expired job")
    isolated_gateway.add_route("GET", "/api/chat/jobs/expired", expired)
    handler = make_handler("/api/chat/jobs/expired", token="alice")
    handler._dispatch("GET")
    assert handler.response_status == 404
    assert not records
