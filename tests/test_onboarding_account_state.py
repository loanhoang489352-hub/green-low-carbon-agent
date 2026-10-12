"""Account onboarding regressions using isolated SQLite data and a local HTTP server."""
import json
import threading
from http.server import HTTPServer
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from agent.core import GreenAgent
from db.connection import close_all
from server.app import RoutedRequestHandler
from server.router import RouterRegistry
from server.routers.onboarding import register_onboarding_routes
from server.routers.auth import register_auth_routes
from user_profile.user_profile import UserProfileManager


@pytest.fixture
def agent(tmp_path):
    obj = GreenAgent.__new__(GreenAgent)
    obj.profile_manager = UserProfileManager(db_path=tmp_path / "profiles.db")
    yield obj
    close_all()


def test_skip_survives_manager_reload_without_completing_or_erasing_profile(agent):
    agent.profile_manager.update_basic_info("alice", {"region": "北京"})
    assert agent.get_onboarding_status("alice")["dismissed"] is False
    status = agent.skip_onboarding("alice")
    assert status["dismissed"] is True
    assert status["completed"] is False
    reloaded = GreenAgent.__new__(GreenAgent)
    reloaded.profile_manager = UserProfileManager(db_path=agent.profile_manager.db_path)
    assert reloaded.get_onboarding_status("alice")["dismissed"] is True
    assert reloaded.profile_manager.get_profile("alice")["basic_info"]["region"] == "北京"
    assert reloaded.get_onboarding_status("bob")["dismissed"] is False


def test_skip_preserves_completed_state_and_restart_clears_dismissal(agent):
    agent.profile_manager.update_profile("alice", {"onboarding_completed": True})
    assert agent.skip_onboarding("alice")["completed"] is True
    agent.start_onboarding("alice")
    assert agent.get_onboarding_status("alice")["dismissed"] is False


def test_only_eighth_answer_completes_and_preserves_eco_answers(agent):
    answers = ["26-35", "other", "北京", "中等收入", "3-4",
               ["energy_saving"], "high", "行动"]
    agent.skip_onboarding("alice")
    agent.start_onboarding("alice")
    for step, answer in enumerate(answers, 1):
        result = agent.process_onboarding_answer("alice", step, answer)
        assert result["success"] is True
        assert result["completed"] is (step == 8)
    status = agent.get_onboarding_status("alice")
    assert (status["completed"], status["dismissed"], status["current_step"]) == (True, False, 8)
    eco = agent.profile_manager.get_profile("alice")["eco_profile"]
    assert eco["primary_interests"] == ["energy_saving"]
    assert eco["knowledge_level"] == "advanced"
    assert eco["behavior_stage"] == "行动"


def test_status_reads_latest_persisted_state_from_other_manager(agent):
    assert agent.get_onboarding_status("alice")["completed"] is False
    other = UserProfileManager(db_path=agent.profile_manager.db_path)
    other.update_profile("alice", {"onboarding_completed": True})
    assert agent.get_onboarding_status("alice")["completed"] is True


def test_first_login_only_true_after_first_success_and_persists_across_managers(tmp_path, monkeypatch):
    from auth import account_manager as accounts

    monkeypatch.setattr(accounts, "DB_PATH", str(tmp_path / "accounts.db"))
    monkeypatch.setattr(accounts.AccountManager, "_initialized", False)
    monkeypatch.setenv("REGISTRATION_OPEN", "true")
    monkeypatch.delenv("INVITE_CODE", raising=False)
    try:
        manager = accounts.AccountManager()
        assert manager.register("synthetic_user", "synthetic_password")["success"] is True
        assert manager.login("synthetic_user", "wrong_password")["success"] is False
        first = manager.login("synthetic_user", "synthetic_password")
        assert first["success"] is True
        assert first["first_login"] is True
        later = accounts.AccountManager().login("synthetic_user", "synthetic_password")
        assert later["success"] is True
        assert later["first_login"] is False
    finally:
        close_all()


@pytest.mark.parametrize("first_login", [True, False, None])
def test_login_route_reports_first_login_without_replacing_existing_profile(first_login):
    registry = RouterRegistry()
    register_auth_routes(registry)
    sent = []
    manager = SimpleNamespace(
        login=lambda *args: {"success": True, "account_id": "account-a", "first_login": first_login},
        get_user_id_by_account=lambda *args: "profile-a",
    )
    handler = SimpleNamespace(account_manager=manager, send_json=sent.append)
    registry.find("POST", "/api/auth/login").handler(
        handler, {"username": "synthetic_user", "password": "synthetic_password"}
    )
    assert sent[0]["first_login"] is bool(first_login)
    assert sent[0]["user_id"] == "profile-a"


@pytest.mark.parametrize("step,answer,method", [
    (1, "26-35", "update_basic_info"),
    (3, "北京", "update_basic_info"),
    (6, ["energy_saving"], "update_eco_profile"),
    (7, "high", "update_eco_profile"),
    (8, "行动", "update_eco_profile"),
])
def test_failed_answer_write_does_not_advance_or_complete(agent, monkeypatch, step, answer, method):
    agent.get_onboarding_status("alice")
    monkeypatch.setattr(agent.profile_manager, method, lambda *args: False)
    assert agent.process_onboarding_answer("alice", step, answer)["success"] is False
    status = agent.get_onboarding_status("alice")
    assert status["current_step"] == 0
    assert status["completed"] is False


@pytest.mark.parametrize("fail_completion", [False, True])
def test_failed_progress_or_completion_write_does_not_claim_success(agent, monkeypatch, fail_completion):
    original = agent.profile_manager.update_profile

    def update(user_id, data):
        if ("onboarding_completed" in data) == fail_completion:
            return False
        return original(user_id, data)

    monkeypatch.setattr(agent.profile_manager, "update_profile", update)
    assert agent.process_onboarding_answer("alice", 8, "行动")["success"] is False
    assert agent.get_onboarding_status("alice")["completed"] is False


def test_failed_start_or_skip_write_is_not_reported_as_saved(agent, monkeypatch):
    monkeypatch.setattr(agent.profile_manager, "update_profile", lambda *args: False)
    with pytest.raises(RuntimeError):
        agent.start_onboarding("alice")
    with pytest.raises(RuntimeError):
        agent.skip_onboarding("alice")


def test_status_and_skip_http_require_auth_and_ignore_other_user_id(agent, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    monkeypatch.setattr("server.middleware.audit.record_audit", lambda **kwargs: None)
    registry = RouterRegistry()
    register_onboarding_routes(registry)
    monkeypatch.setattr("server.app.get_registry", lambda: registry)
    for path in ("/api/onboarding/status", "/api/onboarding/skip"):
        assert registry.find("POST", path).auth_required is True

    def verify_token(headers, data):
        token = headers.get("Authorization", "")
        user = {"Bearer alice": "alice", "Bearer bob": "bob"}.get(token)
        return {"user_id": user, "account_id": user} if user else None

    class Handler(RoutedRequestHandler):
        _auth_account_mgr = SimpleNamespace(verify_token=verify_token)

        def log_message(self, *args):
            pass

    Handler.agent = agent
    server = HTTPServer(("127.0.0.1", 0), Handler)

    def serve():
        try:
            server.serve_forever(poll_interval=0.05)
        finally:
            close_all()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()

    def post(path, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = token
        request = Request(f"http://127.0.0.1:{server.server_port}{path}",
                          data=json.dumps({"user_id": "bob"}).encode(), headers=headers)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            return error.code, json.load(error)

    try:
        for path in ("/api/onboarding/status", "/api/onboarding/skip"):
            assert post(path)[0] == 401
            assert post(path, "Bearer invalid")[0] == 401
        assert post("/api/onboarding/skip", "Bearer alice")[1]["dismissed"] is True
        assert post("/api/onboarding/status", "Bearer alice")[1]["dismissed"] is True
        assert post("/api/onboarding/status", "Bearer bob")[1]["dismissed"] is False
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
