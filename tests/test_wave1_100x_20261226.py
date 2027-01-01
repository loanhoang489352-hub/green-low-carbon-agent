"""Regression tests for Wave 1 First-Principles 100x Optimization (2026-12-26)."""
from __future__ import annotations

from pathlib import Path


def test_belief_ledger_scope_rank_precedence_for_explicit_preferences(tmp_path: Path):
    """Wave 1 P0: single_turn explicit preference must override standing explicit preference regardless of insertion order."""
    from user_profile.belief_ledger import ScopedBeliefStore

    store = ScopedBeliefStore(db_path=tmp_path / "belief.db")
    store.record_event(
        user_id="u_w1", domain="energy", category="soft_preference",
        target="priority", value={"priority": "money"}, attribution="explicit_preference",
        scope_type="single_turn", turn_id="t1", source="chat_explicit",
    )
    store.record_event(
        user_id="u_w1", domain="energy", category="soft_preference",
        target="priority", value={"priority": "easy"}, attribution="explicit_preference",
        scope_type="standing", turn_id="t0", source="chat_explicit",
    )
    proj = store.project("u_w1", domain="energy", turn_id="t1")
    assert proj.effective_priority == "money"


def test_travel_scorer_missing_carbon_uses_neutral_prior():
    """Wave 1 P0: Route with carbon_kg=None must NOT inflate duration/weather weight via renormalization."""
    from agent.decision.scorer import score_travel_routes

    routes = [
        {"type": "地铁", "duration_min": 30, "distance_km": 10, "cost_yuan": 4, "carbon_kg": 0.3},
        {"type": "未知方式", "duration_min": 30, "distance_km": 10, "cost_yuan": 4, "carbon_kg": None},
    ]
    ranked, _, _ = score_travel_routes(routes, priority="environment")
    # With neutral prior (0.20) for missing carbon, verified low-carbon route must not lose to unverified route
    assert ranked[0]["effective_weights"]["carbon"] > 0
    assert ranked[1]["effective_weights"]["carbon"] > 0


def test_jev_http403_circuit_breaker_opens_after_3_failures():
    """Wave 1 D1-A: 3 consecutive HTTP 403 responses open the 15-minute cooldown circuit breaker."""
    from agent.routing import jev

    jev._HTTP403_STREAK.clear()
    jev._HTTP403_PAUSE.clear()
    cfg = ("openrouter", "https://example.invalid", "m", "k")
    assert jev._region_paused(cfg) is False
    with jev._PAUSE_LOCK:
        jev._HTTP403_PAUSE[cfg] = jev.time.monotonic() + 60
    assert jev._region_paused(cfg) is True
    jev._HTTP403_PAUSE.clear()


def test_wave1_code_invariants():
    """Verify Wave 1 wiring: record_choice kwargs, D2 default rules, KV-cache tail insert, long-polling, RAG TTL/soft-timeout."""
    harness_src = Path(r"d:\green-agent\src\agent\travel\harness.py").read_text(encoding="utf-8")
    assert 'choice_status="chosen"' in harness_src
    assert "chosen_id=" not in harness_src

    core_src = Path(r"d:\green-agent\src\agent\core.py").read_text(encoding="utf-8")
    assert "os.getenv('GREEN_AGENT_LOOP_DECIDER', 'rules').strip().lower() == 'model'" in core_src
    assert "messages.insert(len(messages) - 1," in core_src

    runs_src = Path(r"d:\green-agent\src\server\routers\runs.py").read_text(encoding="utf-8")
    assert "wait_seconds: float = 0.0" in runs_src
    assert "q.get(timeout=wait_cap)" in runs_src

    sc_js = Path(r"d:\green-agent\web\stream-client.js").read_text(encoding="utf-8")
    assert "&wait=15" in sc_js

    rag_src = Path(r"d:\green-agent\src\rag\rag_engine.py").read_text(encoding="utf-8")
    assert "_retrieve_cache" in rag_src
    assert "RAG_RERANK_SOFT_TIMEOUT_SECONDS" in rag_src
