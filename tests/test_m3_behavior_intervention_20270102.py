"""Tests for Track 2 (M3): E02 Adaptive Behavior Intervention, Anti-Harassment Cooldown, CE-10.2, & H02 RCT Grouping."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import pytest

from agent.energy.baseline_contracts import ADHERENCE_FORMULA_NOTE, PlannedOpportunity
from agent.energy.intervention_review import (
    AdaptiveInterventionEngine,
    BARRIER_TYPES,
    ExperimentAssignmentStore,
    TTM_STAGES,
    normalize_barrier,
    normalize_ttm_stage,
)


def _make_opps(
    outcomes: list[str],
    *,
    household: str = "hh-001",
    action_id: str = "ac_temp_up_1c",
    start_dt: datetime | None = None,
    step_hours: int = 24,
) -> list[dict]:
    base = start_dt or datetime(2027, 1, 1, 20, 0, 0, tzinfo=timezone.utc)
    items = []
    for idx, outcome in enumerate(outcomes):
        ts = base + timedelta(hours=idx * step_hours)
        items.append({
            "household_alias": household,
            "action_id": action_id,
            "plan_version": "p1",
            "scheduled_at": ts.isoformat(),
            "opportunity_id": f"{household}-{action_id}-opp-{idx + 1}",
            "decision_id": f"dec-{idx + 1}",
            "outcome": outcome,
            "event_time": None if outcome in {"no_reply", "no_response"} else (ts + timedelta(minutes=30)).isoformat(),
            "revision": 1,
        })
    return items


def _find_seed_for_arms(
    experiment_id: str,
    strata_key: str,
    expected: dict[str, str],
) -> str:
    """Deterministically locate a seed that assigns each household to its expected RCT arm."""
    for idx in range(1, 500):
        seed = f"ce102-seed-{idx}"
        probe = ExperimentAssignmentStore()
        ok = True
        for hh, want_arm in expected.items():
            res = probe.assign_household(
                hh,
                consented=True,
                strata_key=strata_key,
                experiment_id=experiment_id,
                seed=seed,
            )
            if res["arm"] != want_arm:
                ok = False
                break
        if ok:
            return seed
    raise AssertionError("Could not find deterministic seed for expected arm split")


# ========== 1. TTM Stages & 3-State Adherence Integration ==========

@pytest.mark.parametrize("stage", TTM_STAGES)
def test_e02_all_ttm_stages_and_three_state_adherence(stage: str):
    engine = AdaptiveInterventionEngine()
    opps = _make_opps(["completed", "partial", "completed"], household="hh-stage")
    res = engine.evaluate(
        opps,
        ttm_stage=stage,
        reported_barrier="none",
        action_id="ac_temp_up_1c",
        household_alias="hh-stage",
        consent_status="granted",
    )
    assert res["ttm_stage"] == stage
    assert res["stage_scaffold"]["scaffold_type"]
    assert res["adherence_review"]["adherence_rate"] == pytest.approx(2 / 3)
    assert res["formula_note"] == ADHERENCE_FORMULA_NOTE
    assert res["cooldown_active"] is False
    assert res["reminders_allowed"] is True
    assert res["new_reminders_scheduled"] == 1
    assert res["capability_penalty"] == 0.0
    assert res["silence_penalizes_capability"] is False


def test_e02_chinese_stage_and_barrier_aliases():
    assert normalize_ttm_stage("准备") == "preparation"
    assert normalize_ttm_stage("行动") == "action"
    assert normalize_barrier("忘记") == "forgot"
    assert normalize_barrier("家庭意见不一致") == "family_disagreement"
    assert normalize_barrier("舒适度受损") == "comfort_loss"
    assert normalize_barrier(None) == "none"


# ========== 2. Anti-Harassment Cooldown & Zero Capability Penalty ==========

def test_e02_anti_harassment_cooldown_default_threshold_2():
    engine = AdaptiveInterventionEngine()  # default cooldown_threshold=2

    # Non-consecutive no_response -> trailing streak is 1 (< 2) -> no cooldown
    non_consec = _make_opps(["no_response", "completed", "no_response"])
    res_1 = engine.evaluate(
        non_consec,
        ttm_stage="action",
        action_id="ac_temp_up_1c",
        household_alias="hh-001",
    )
    assert res_1["consecutive_no_response"] == 1
    assert res_1["cooldown_active"] is False
    assert res_1["reminders_allowed"] is True
    assert res_1["new_reminders_scheduled"] == 1
    assert res_1["capability_penalty"] == 0.0

    # Two consecutive trailing no_response -> enters cooldown, 0 reminders, 0 capability penalty
    consec_2 = _make_opps(["completed", "no_response", "no_response"])
    res_2 = engine.evaluate(
        consec_2,
        ttm_stage="action",
        action_id="ac_temp_up_1c",
        household_alias="hh-001",
    )
    assert res_2["consecutive_no_response"] == 2
    assert res_2["cooldown_active"] is True
    assert res_2["reminder_action"] == "pause_and_cooldown"
    assert res_2["reminders_allowed"] is False
    assert res_2["new_reminders_scheduled"] == 0
    assert res_2["capability_penalty"] == 0.0
    assert res_2["adherence_review"]["capability_penalty"] == 0.0


# ========== 3. CE-10.2 Exact Numeric Fixture ==========

def test_ce102_shared_policy_cache_cooldown_48h_replay_dedup_and_recovery():
    """CE-10.2 exact numeric fixture:
    - Experiment E: A and C in 'intervention', B in 'control' (shared policy cache).
    - Consecutive no_response threshold = 3 -> cooldown 48h.
    - At 3rd window expiry time t, duplicate delivery & replay of old reminder for A:
      consecutive count stays 3, cooldown until t + 48h, new sends for A during [t, t + 48h) = 0.
    - During the same cooldown window, trigger & retry B and C:
      send stub receives strictly 1 send for C ONLY (0 for B control, 0 for A in cooldown, deduplicated on retry for C).
    - After t + 48h, A becomes eligible again (cooldown_active = False, can be re-selected!).
    """
    experiment_id = "E"
    strata_key = "baseline_mid"
    seed = _find_seed_for_arms(
        experiment_id,
        strata_key,
        {"A": "intervention", "C": "intervention", "B": "control"},
    )

    store = ExperimentAssignmentStore()
    assign_a = store.assign_household("A", consented=True, strata_key=strata_key, experiment_id=experiment_id, seed=seed)
    assign_b = store.assign_household("B", consented=True, strata_key=strata_key, experiment_id=experiment_id, seed=seed)
    assign_c = store.assign_household("C", consented=True, strata_key=strata_key, experiment_id=experiment_id, seed=seed)
    assert assign_a["arm"] == "intervention"
    assert assign_b["arm"] == "control"
    assert assign_c["arm"] == "intervention"

    # Single shared engine (shared policy cache) with threshold=3 and cooldown=48h
    engine = AdaptiveInterventionEngine(cooldown_threshold=3, cooldown_hours=48.0)

    t0 = datetime(2027, 1, 10, 8, 0, 0, tzinfo=timezone.utc)
    # 3rd window expiry time t = t0 + 48h
    opps_a_base = _make_opps(
        ["no_response", "no_response", "no_response"],
        household="A",
        action_id="ac_temp_up_1c",
        start_dt=t0,
        step_hours=24,
    )
    t_third = t0 + timedelta(hours=48)
    expected_cooldown_until = t_third + timedelta(hours=48)

    # Duplicate delivery & replay of old reminder for A (replaying opp-1 and opp-3)
    opps_a_with_replays = opps_a_base + [dict(opps_a_base[0]), dict(opps_a_base[2])]

    eval_a_at_t = engine.evaluate(
        opps_a_with_replays,
        ttm_stage="action",
        action_id="ac_temp_up_1c",
        household_alias="A",
        consent_status="granted",
        now=t_third,
        assignment_store=store,
        experiment_id=experiment_id,
    )
    assert eval_a_at_t["consecutive_no_response"] == 3  # Replays MUST NOT inflate count!
    assert eval_a_at_t["cooldown_active"] is True
    assert eval_a_at_t["reminder_action"] == "pause_and_cooldown"
    assert eval_a_at_t["cooldown_until"] == expected_cooldown_until.isoformat()
    assert eval_a_at_t["new_reminders_scheduled"] == 0
    assert eval_a_at_t["capability_penalty"] == 0.0

    # Send stub recording every actual dispatch
    sent_log: list[dict] = []

    def send_stub(payload: dict) -> str:
        sent_log.append(payload)
        return f"sent:{payload['household']}"

    # During [t, t + 48h): attempt sends for A, B (trigger + retry), and C (trigger + retry)
    t_during = t_third + timedelta(hours=12)

    # A in cooldown -> 0 sends (even on repeated attempts)
    for attempt in range(2):
        res_send_a = engine.execute_reminder_callback(
            send_stub,
            payload={"household": "A", "attempt": attempt},
            household_alias="A",
            assignment_store=store,
            experiment_id=experiment_id,
            now=t_during,
            idempotency_key="window-during-A",
        )
        assert res_send_a["dispatched"] is False
        assert res_send_a["reason"] == "anti_harassment_cooldown"

    # B in control -> 0 sends on trigger and retry
    eval_b = engine.evaluate(
        _make_opps(["completed"], household="B", start_dt=t0),
        ttm_stage="action",
        action_id="ac_temp_up_1c",
        household_alias="B",
        consent_status="granted",
        now=t_during,
        assignment_store=store,
        experiment_id=experiment_id,
    )
    assert eval_b["reminders_allowed"] is False
    assert eval_b["new_reminders_scheduled"] == 0
    for attempt in range(2):
        res_send_b = engine.execute_reminder_callback(
            send_stub,
            payload={"household": "B", "attempt": attempt},
            household_alias="B",
            assignment_store=store,
            experiment_id=experiment_id,
            now=t_during,
            idempotency_key="window-during-B",
        )
        assert res_send_b["dispatched"] is False
        assert res_send_b["reason"] == "control_arm_no_intervention_nudge"

    # C in intervention (not in cooldown) -> strictly 1 send, deduplicated on retry
    eval_c = engine.evaluate(
        _make_opps(["completed", "partial"], household="C", start_dt=t0),
        ttm_stage="action",
        action_id="ac_temp_up_1c",
        household_alias="C",
        consent_status="granted",
        now=t_during,
        assignment_store=store,
        experiment_id=experiment_id,
    )
    assert eval_c["cooldown_active"] is False
    assert eval_c["reminders_allowed"] is True
    assert eval_c["new_reminders_scheduled"] == 1

    res_send_c_1 = engine.execute_reminder_callback(
        send_stub,
        payload={"household": "C", "attempt": 1},
        household_alias="C",
        assignment_store=store,
        experiment_id=experiment_id,
        now=t_during,
        idempotency_key="window-during-C",
    )
    res_send_c_retry = engine.execute_reminder_callback(
        send_stub,
        payload={"household": "C", "attempt": 2},
        household_alias="C",
        assignment_store=store,
        experiment_id=experiment_id,
        now=t_during,
        idempotency_key="window-during-C",
    )
    assert res_send_c_1["dispatched"] is True
    assert res_send_c_retry["dispatched"] is False
    assert res_send_c_retry["deduplicated"] is True

    # Strict CE-10.2 assertion: send stub received strictly 1 send for C ONLY during [t, t + 48h)
    assert len(sent_log) == 1
    assert sent_log[0]["household"] == "C"

    # Just before t + 48h (t + 47h59m): A is STILL in cooldown
    t_before_expiry = expected_cooldown_until - timedelta(minutes=1)
    eval_a_before = engine.evaluate(
        opps_a_with_replays,
        ttm_stage="action",
        action_id="ac_temp_up_1c",
        household_alias="A",
        consent_status="granted",
        now=t_before_expiry,
        assignment_store=store,
        experiment_id=experiment_id,
    )
    assert eval_a_before["cooldown_active"] is True
    assert eval_a_before["new_reminders_scheduled"] == 0

    # At/after t + 48h: A becomes eligible again (cooldown_active = False, can be re-selected!)
    t_after_expiry = expected_cooldown_until + timedelta(seconds=1)
    eval_a_after = engine.evaluate(
        opps_a_with_replays,
        ttm_stage="action",
        action_id="ac_temp_up_1c",
        household_alias="A",
        consent_status="granted",
        now=t_after_expiry,
        assignment_store=store,
        experiment_id=experiment_id,
    )
    assert eval_a_after["cooldown_active"] is False
    assert eval_a_after["reminders_allowed"] is True
    assert eval_a_after["new_reminders_scheduled"] == 1

    res_send_a_after = engine.execute_reminder_callback(
        send_stub,
        payload={"household": "A", "window": "post_cooldown"},
        household_alias="A",
        assignment_store=store,
        experiment_id=experiment_id,
        now=t_after_expiry,
        idempotency_key="window-post-cooldown-A",
    )
    assert res_send_a_after["dispatched"] is True
    assert len(sent_log) == 2
    assert sent_log[1]["household"] == "A"


# ========== 4. Barrier-Specific Strategies ==========

def test_e02_barrier_specific_strategies():
    engine = AdaptiveInterventionEngine()
    opps = _make_opps(["partial", "completed"])

    # forgot with user-chosen existing habit cue
    res_forgot = engine.evaluate(
        opps,
        ttm_stage="action",
        reported_barrier="forgot",
        user_chosen_habit_cue="睡前关客厅主灯后",
        action_id="unplug_standby",
    )
    bs_f = res_forgot["barrier_strategy"]
    assert bs_f["strategy_code"] == "if_then_habit_cue"
    assert bs_f["user_chosen_habit_cue"] == "睡前关客厅主灯后"
    assert bs_f["if_then_plan"]["user_chosen"] is True
    assert bs_f["requires_user_habit_choice"] is False
    assert res_forgot["capability_penalty"] == 0.0

    # forgot without cue yet -> prompts user to choose their own existing habit
    res_forgot_no_cue = engine.evaluate(
        opps,
        ttm_stage="preparation",
        reported_barrier="forgot",
        action_id="unplug_standby",
    )
    assert res_forgot_no_cue["barrier_strategy"]["strategy_code"] == "if_then_habit_cue"
    assert res_forgot_no_cue["barrier_strategy"]["requires_user_habit_choice"] is True

    # family_disagreement -> individual small non-intrusive action
    res_family = engine.evaluate(
        opps,
        ttm_stage="action",
        reported_barrier="family_disagreement",
        action_id="ac_temp_up_1c",
    )
    bs_fam = res_family["barrier_strategy"]
    assert bs_fam["strategy_code"] == "individual_small_non_intrusive_action"
    assert bs_fam["solo_only"] is True
    assert bs_fam["non_intrusive"] is True
    assert res_family["capability_penalty"] == 0.0

    # comfort_loss -> scale down or pause
    res_comfort = engine.evaluate(
        opps,
        ttm_stage="action",
        reported_barrier="comfort_loss",
        action_id="ac_temp_up_1c",
    )
    bs_comf = res_comfort["barrier_strategy"]
    assert bs_comf["strategy_code"] == "scale_down_or_pause"
    assert bs_comf["allow_pause"] is True
    assert res_comfort["capability_penalty"] == 0.0

    # budget -> zero-cost behavioral option
    res_budget = engine.evaluate(
        opps,
        ttm_stage="contemplation",
        reported_barrier="budget",
        action_id="unplug_standby",
    )
    assert res_budget["barrier_strategy"]["strategy_code"] == "zero_cost_behavioral_option"
    assert res_budget["barrier_strategy"]["zero_upfront_cost"] is True


# ========== 5. Consent, Pause, Unsubscribe & Pre-Send Callback Re-Check ==========

@pytest.mark.parametrize(
    "kwargs",
    [
        {"unsubscribed": True, "paused": False, "consent_status": "granted"},
        {"unsubscribed": False, "paused": True, "consent_status": "granted"},
        {"unsubscribed": False, "paused": False, "consent_status": "pending"},
        {"unsubscribed": False, "paused": False, "consent_status": "withdrawn"},
        {"unsubscribed": False, "paused": False, "consent_status": "unknown"},
    ],
)
def test_e02_consent_unsubscribe_pause_cancel_reminders_and_block_callback(kwargs: dict):
    engine = AdaptiveInterventionEngine()
    opps = _make_opps(["completed", "completed"])

    res = engine.evaluate(
        opps,
        ttm_stage="action",
        action_id="ac_temp_up_1c",
        household_alias="hh-gate",
        **kwargs,
    )
    assert res["pending_reminders_cancelled"] is True
    assert res["new_reminders_scheduled"] == 0
    assert res["reminders_allowed"] is False
    assert res["permission_recheck_required_before_send"] is True

    called = []
    cb_res = engine.execute_reminder_callback(
        lambda p: called.append(p),
        payload={"msg": "nudge"},
        household_alias="hh-gate",
        **kwargs,
    )
    assert cb_res["dispatched"] is False
    assert cb_res["callback_invoked"] is False
    assert cb_res["pending_reminders_cancelled"] is True
    assert cb_res["new_reminders_scheduled"] == 0
    assert cb_res["rechecked_before_dispatch"] is True
    assert called == []


# ========== 6. RCT ExperimentAssignmentStore (H02/E02) ==========

def test_h02_unconsented_rejected_and_never_assigned():
    store = ExperimentAssignmentStore()
    res = store.assign_household(
        "hh-no-consent",
        consented=False,
        strata_key="high_baseline",
        experiment_id="exp-2027-01",
    )
    assert res["assigned"] is False
    assert res["arm"] is None
    assert res["reason"] == "consent_required"
    assert res["assignment_receipt"] is None
    assert res["reminders_allowed"] is False
    assert res["new_reminders_scheduled"] == 0
    assert store.get_assignment("exp-2027-01", "hh-no-consent") is None
    assert store.list_assignments("exp-2027-01") == []


def test_h02_deterministic_idempotent_assignment_and_no_cross_arm_contamination():
    store_1 = ExperimentAssignmentStore()
    store_2 = ExperimentAssignmentStore()

    first = store_1.assign_household(
        "hh-101",
        consented=True,
        strata_key="baseline_low",
        experiment_id="exp-2027-01",
        seed="rct-v1",
    )
    assert first["assigned"] is True
    assert first["arm"] in {"control", "intervention"}
    assert first["assignment_receipt"].startswith("rct-")
    assert first["idempotent_replay"] is False

    # Same inputs on independent store instance -> identical deterministic assignment & receipt
    from_store_2 = store_2.assign_household(
        "hh-101",
        consented=True,
        strata_key="baseline_low",
        experiment_id="exp-2027-01",
        seed="rct-v1",
    )
    assert from_store_2["arm"] == first["arm"]
    assert from_store_2["assignment_receipt"] == first["assignment_receipt"]

    # Calling twice on same store -> idempotent replay, no duplicate rows
    second = store_1.assign_household(
        "hh-101",
        consented=True,
        strata_key="baseline_low",
        experiment_id="exp-2027-01",
        seed="rct-v1",
    )
    assert second["arm"] == first["arm"]
    assert second["assignment_receipt"] == first["assignment_receipt"]
    assert second["idempotent_replay"] is True
    assert len(store_1.list_assignments("exp-2027-01")) == 1

    # Retrying with different strata_key / seed MUST NOT switch arm (zero cross-arm contamination)
    drift_attempt = store_1.assign_household(
        "hh-101",
        consented=True,
        strata_key="baseline_high_tampered",
        experiment_id="exp-2027-01",
        seed="different-seed",
    )
    assert drift_attempt["arm"] == first["arm"]
    assert drift_attempt["assignment_receipt"] == first["assignment_receipt"]
    assert len(store_1.list_assignments("exp-2027-01")) == 1


def test_h02_withdraw_household_cancels_future_reminders_and_blocks_callback():
    store = ExperimentAssignmentStore()
    engine = AdaptiveInterventionEngine()
    seed = _find_seed_for_arms("exp-w", "s1", {"hh-w": "intervention"})
    rec = store.assign_household("hh-w", consented=True, strata_key="s1", experiment_id="exp-w", seed=seed)
    assert rec["arm"] == "intervention"
    assert store.is_reminder_allowed("exp-w", "hh-w") is True

    w_res = store.withdraw_household("exp-w", "hh-w")
    assert w_res["withdrawn"] is True
    assert w_res["pending_reminders_cancelled"] is True
    assert w_res["new_reminders_scheduled"] == 0
    assert w_res["reminders_allowed"] is False
    assert store.is_withdrawn("exp-w", "hh-w") is True
    assert store.is_reminder_allowed("exp-w", "hh-w") is False

    # Pre-send callback re-check MUST block send after withdrawal
    invoked = []
    cb = engine.execute_reminder_callback(
        lambda p: invoked.append(p),
        payload={"household": "hh-w"},
        household_alias="hh-w",
        assignment_store=store,
        experiment_id="exp-w",
    )
    assert cb["dispatched"] is False
    assert cb["callback_invoked"] is False
    assert cb["pending_reminders_cancelled"] is True
    assert cb["new_reminders_scheduled"] == 0
    assert invoked == []


# ========== 7. Household-Level RCT Arm Summary (Never Repeated-Days-As-Independent) ==========

def test_h02_summarize_rct_arms_household_level_not_repeated_days():
    """Multiplying each household's daily observations 10x MUST NOT shrink CI or inflate household_count."""
    exp_id = "exp-rct-summary"
    expected_arms = {
        "hh-c1": "control",
        "hh-c2": "control",
        "hh-c3": "control",
        "hh-t1": "intervention",
        "hh-t2": "intervention",
        "hh-t3": "intervention",
    }
    seed = _find_seed_for_arms(exp_id, "stratum-A", expected_arms)
    store = ExperimentAssignmentStore()
    for hh in expected_arms:
        store.assign_household(hh, consented=True, strata_key="stratum-A", experiment_id=exp_id, seed=seed)

    # Control household adherence rates: 0.25, 0.50, 0.50 -> mean = 0.4166667
    # Intervention household adherence rates: 0.75, 0.75, 1.00 -> mean = 0.8333333
    # Difference in means = +0.4166667
    patterns = {
        "hh-c1": ["completed", "partial", "explicit_not_done", "no_response"],           # 1/4 = 0.25
        "hh-c2": ["completed", "completed", "partial", "no_response"],                   # 2/4 = 0.50
        "hh-c3": ["completed", "completed", "explicit_not_done", "no_opportunity"],      # 2/4 = 0.50
        "hh-t1": ["completed", "completed", "completed", "partial"],                     # 3/4 = 0.75
        "hh-t2": ["completed", "completed", "completed", "no_response"],                 # 3/4 = 0.75
        "hh-t3": ["completed", "completed", "completed", "completed"],                   # 4/4 = 1.00
    }

    records_4d = []
    records_40d = []
    for hh, pat in patterns.items():
        records_4d.extend(_make_opps(pat, household=hh, action_id="ac_temp_up_1c"))
        records_40d.extend(_make_opps(pat * 10, household=hh, action_id="ac_temp_up_1c"))

    # Add an unassigned household to verify it is excluded
    records_4d.extend(_make_opps(["completed", "completed"], household="hh-unconsented", action_id="ac_temp_up_1c"))

    s4 = store.summarize_rct_arms(exp_id, records_4d, action_id="ac_temp_up_1c", is_synthetic=True)
    s40 = store.summarize_rct_arms(exp_id, records_40d, action_id="ac_temp_up_1c", is_synthetic=True)

    assert s4["unit_of_analysis"] == "household"
    assert s4["treats_repeated_days_as_independent"] is False
    assert s4["proves_real_world_effect"] is False
    assert s4["is_synthetic"] is True
    assert "合成轨迹" in s4["research_disclaimer"]
    assert s4["unassigned_excluded_households"] == ["hh-unconsented"]

    assert s4["arms"]["control"]["household_count"] == 3
    assert s4["arms"]["control"]["observation_count"] == 12
    assert s4["arms"]["intervention"]["household_count"] == 3
    assert s4["arms"]["intervention"]["observation_count"] == 12

    assert s40["arms"]["control"]["household_count"] == 3
    assert s40["arms"]["control"]["observation_count"] == 120
    assert s40["arms"]["intervention"]["household_count"] == 3
    assert s40["arms"]["intervention"]["observation_count"] == 120

    # Exact household-level means, difference, SE, and 95% CI MUST be identical between 4d and 40d!
    assert s4["arms"]["control"]["mean_adherence_rate"] == pytest.approx(5 / 12)
    assert s4["arms"]["intervention"]["mean_adherence_rate"] == pytest.approx(10 / 12)
    assert s4["difference_in_means"] == pytest.approx(5 / 12)
    assert s4["ci_95"] is not None
    assert s4["ci_95"][0] < s4["difference_in_means"] < s4["ci_95"][1]

    assert s40["difference_in_means"] == pytest.approx(s4["difference_in_means"])
    assert s40["se_difference"] == pytest.approx(s4["se_difference"])
    assert s40["ci_95"][0] == pytest.approx(s4["ci_95"][0])
    assert s40["ci_95"][1] == pytest.approx(s4["ci_95"][1])
