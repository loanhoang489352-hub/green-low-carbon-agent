"""Regression & ablation tests for Wave 10 Cross-Session Behavioral Policy RSI (RQ1-RQ3)."""
from __future__ import annotations

from pathlib import Path


def test_wave10a_contextual_thompson_sampling_framing_bandit_and_ablation(tmp_path: Path):
    """RQ3: Contextual Framing Bandit learns preferred framing arm, ignores no_opportunity, supports ablation."""
    from agent.behavior_closure import ContextualFramingBandit

    bandit = ContextualFramingBandit(db_path=tmp_path / "bandit.db")
    # Static ablation arm returns deterministic stage default without learning
    ab = bandit.select_arm("u_b1", "准备", enabled=False)
    assert ab["enabled"] is False
    assert ab["arm_id"] == "if_then_habit_anchor"

    # no_opportunity / no_reply must NEVER corrupt posteriors
    assert bandit.record_outcome("u_b1", "准备", "economic_frame", outcome="no_opportunity") is False
    assert bandit.record_outcome("u_b1", "准备", "economic_frame", outcome="no_reply") is False

    # Train economic_frame with 10 completions vs 6 lapses on carbon_frame
    for _ in range(10):
        assert bandit.record_outcome("u_b1", "准备", "economic_frame", outcome="completed") is True
    for _ in range(6):
        assert bandit.record_outcome("u_b1", "准备", "carbon_frame", outcome="lapse") is True

    picks = [bandit.select_arm("u_b1", "准备", seed=s, enabled=True)["arm_id"] for s in range(20)]
    assert picks.count("economic_frame") >= 12
    assert picks.count("carbon_frame") <= 2


def test_wave10b_travel_plackett_luce_online_preference_learning(tmp_path: Path):
    """RQ2: Cross-domain Travel Plackett-Luce updates [carbon, cost, duration, weather] within trust region."""
    from agent.decision.exposure_ledger import ExposureChoiceLedger
    from agent.decision.scorer import learn_online_preference_weights

    ledger = ExposureChoiceLedger(db_path=tmp_path / "travel_exp.db")
    base_w = {"carbon": 0.40, "cost": 0.20, "duration": 0.25, "weather": 0.15}
    for i in range(6):
        rec = ledger.log_exposure(
            user_id="u_t1",
            domain="travel",
            strategy="scoped_belief",
            ranking_mode="utility_v2",
            priority="balanced",
            weights=base_w,
            full_candidates=["地铁", "驾车"],
            excluded=[],
            feasible=["地铁", "驾车"],
            ranked=["地铁", "驾车"],
            shown_top_k=["地铁", "驾车"],
            turn_id=f"t{i}",
        )
        ledger.record_choice(user_id="u_t1", decision_id=rec.decision_id, choice_status="chosen", selected_ids=["地铁"])

    learned, audit = learn_online_preference_weights("u_t1", "travel", base_w, ledger=ledger, enabled=True)
    assert audit["applied"] is True
    assert abs(sum(learned.values()) - 1.0) < 1e-3
    assert learned["carbon"] > base_w["carbon"]
    for ax in base_w:
        assert abs(learned[ax] - base_w[ax]) <= 0.151


def test_wave10c_failure_clusterer_and_counterfactual_replay_gate():
    """RQ1: Failure trajectory clusterer aggregates root causes; counterfactual gate blocks unsafe promotion."""
    from agent.reflexion_store import cluster_failure_trajectories, promote_rule_with_counterfactual_gate

    clusters = cluster_failure_trajectories([
        {"domain": "travel", "violation_code": "G2_DURATION", "pattern": "1日跨城慢车"},
        {"domain": "travel", "violation_code": "G2_DURATION", "pattern": "1日跨城慢车"},
        {"domain": "energy", "violation_code": "HALLU_NUM", "pattern": "编造节电量"},
    ])
    assert clusters[0]["violation_code"] == "G2_DURATION"
    assert clusters[0]["count"] == 2

    rej = promote_rule_with_counterfactual_gate(
        rule_id="r1", domain="travel", candidate_rule="规则A",
        golden_replay_fn=lambda: True, counterfactual_replay_fn=lambda: False,
    )
    assert rej["promoted"] is False and rej["replay_receipt"] is None

    ok = promote_rule_with_counterfactual_gate(
        rule_id="r2", domain="travel", candidate_rule="跨城一日游检查高铁往返时效",
        golden_replay_fn=lambda: True, counterfactual_replay_fn=lambda: True,
    )
    assert ok["promoted"] is True and ok["replay_receipt"].startswith("cf_receipt:")
