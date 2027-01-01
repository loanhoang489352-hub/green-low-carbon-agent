"""Regression & ablation tests for Wave 3 Three-Level Bounded Auditable RSI (2026-12-26)."""
from __future__ import annotations

from pathlib import Path


def test_wave3_level1_plackett_luce_bounded_and_ablatable(tmp_path: Path):
    """Level 1 RSI: Projected Plackett-Luce updates weights within trust region & supports RQ2 ablation flag."""
    from agent.decision.exposure_ledger import ExposureChoiceLedger
    from agent.decision.scorer import learn_online_preference_weights

    ledger = ExposureChoiceLedger(db_path=tmp_path / "exp.db")
    base_w = {"cost": 0.25, "carbon": 0.25, "comfort": 0.25, "effort": 0.25}
    for i in range(6):
        rec = ledger.log_exposure(
            user_id="u_rsi",
            domain="energy",
            strategy="scoped_belief",
            ranking_mode="utility_v2",
            priority="balanced",
            weights=base_w,
            full_candidates=["fridge_temp_setting", "ac_temp_up_1c"],
            excluded=[],
            feasible=["fridge_temp_setting", "ac_temp_up_1c"],
            ranked=["ac_temp_up_1c", "fridge_temp_setting"],
            shown_top_k=["ac_temp_up_1c", "fridge_temp_setting"],
            turn_id=f"t{i}",
        )
        ledger.record_choice(
            user_id="u_rsi",
            decision_id=rec.decision_id,
            choice_status="chosen",
            selected_ids=["fridge_temp_setting"],
        )

    learned, audit = learn_online_preference_weights("u_rsi", "energy", base_w, ledger=ledger, enabled=True)
    assert audit["applied"] is True
    assert audit["sample_count"] == 6
    assert abs(sum(learned.values()) - 1.0) < 1e-3
    # Trust region bound |w_i - w0_i| <= 0.15 + rounding tolerance
    for ax in ("cost", "carbon", "comfort", "effort"):
        assert abs(learned[ax] - base_w[ax]) <= 0.151
        assert 0.05 <= learned[ax] <= 0.70
    # User repeatedly picked high-comfort/high-effort-ease fridge_temp_setting over ac_temp_up_1c
    assert learned["effort"] > base_w["effort"]

    # RQ2 ablation: enabled=False returns exact anchor weights
    ablated, ab_audit = learn_online_preference_weights("u_rsi", "energy", base_w, ledger=ledger, enabled=False)
    assert ab_audit["applied"] is False
    assert ablated == base_w


def test_wave3_level2_causal_credit_decay_and_replay_gate(tmp_path: Path):
    """Level 2 RSI: Failing lessons decay below recall threshold; replay gate blocks unverified promotion."""
    from agent.reflexion_store import ReflexionMemoryStore

    store = ReflexionMemoryStore(path=tmp_path / "reflex.db")
    blocked = store.promote_with_replay_gate(
        user_id="u_r2",
        domain="travel",
        query="南京一日游",
        lesson_text="未通过回放测试的规则",
        replay_fn=lambda: False,
    )
    assert blocked is None

    promoted = store.promote_with_replay_gate(
        user_id="u_r2",
        domain="travel",
        query="南京一日游",
        lesson_text="跨城一日游优先检查高铁时长与往返可行性",
        replay_fn=lambda: True,
        tool_pattern=["travel_planning"],
    )
    assert promoted is not None
    assert promoted.verdict.startswith("verified_replay:")

    # Causal credit decay: 4 negative feedback signals push confidence below 0.25 suppression cutoff
    conf = promoted.confidence
    for _ in range(4):
        conf = store.record_feedback("u_r2", promoted.lesson_id, helped=False)
    assert conf is not None and conf < 0.25
    recalled = store.recall(user_id="u_r2", domain="travel", query="南京一日游")
    assert all(l.lesson_id != promoted.lesson_id for l in recalled)


def test_wave3_level3_upstream_adaptive_difficulty_gates_hard_actions():
    """Level 3 RSI: max_difficulty=1 softly penalizes difficulty=3 actions so easy wins rank first."""
    from agent.decision.scorer import score_energy_actions

    actions = [
        {
            "id": "ac_clean_filter",
            "title": "清洗空调滤网",
            "difficulty": 3,
            "estimated_saving_cny": 120.0,
            "estimated_saving_co2_kg": 90.0,
            "quantified_fields": ["estimated_saving_cny", "estimated_saving_co2_kg"],
        },
        {
            "id": "fridge_temp_setting",
            "title": "冰箱冷藏室设4-5°C",
            "difficulty": 1,
            "estimated_saving_cny": 60.0,
            "estimated_saving_co2_kg": 45.0,
            "quantified_fields": ["estimated_saving_cny", "estimated_saving_co2_kg"],
        },
    ]
    ranked, res = score_energy_actions(actions, priority="balanced", max_difficulty=1)
    assert ranked[0]["id"] == "fridge_temp_setting"
    hard_row = [s for s in res.scored if s.action_id == "ac_clean_filter"][0]
    assert "超出当前适应难度阶梯" in hard_row.rationale
