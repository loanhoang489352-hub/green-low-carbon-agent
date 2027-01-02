"""Tests for M5 Thesis 3-Experiment Reproducible Offline Evaluation Suite (`m5-thesis-eval-v1`).

Covers all Track 4 & CE-11.3 invariants:
- Reproducibility of dataset_sha256, sample members, numerators, denominators, and
  unrounded metrics across two isolated empty temp directories with seed=42.
- Train/holdout disjointness AND content-fingerprint leakage rejection even when
  a copied holdout sample has its ID changed (`LeakageDetectedError` / `eval_rejected=True`).
- Experiment 1: CSR, PDR, NDR, avg_carbon_reduction_kg, profile_utility_gain.
- Experiment 2: RR, CAR (strictly excluding no_response; CE-11.3 2/3 invariance after
  appending 100 no_response records), CFR, ITT-AR, passive-signal exclusion,
  quiet_hours_violation_count, and differential_attrition_alert (> 0.15).
- Experiment 3: IPMVP Option C 4-gate check (R^2, CV-RMSE, |NMBE|, completeness),
  strict exclusion of unverified households (CE-11.3 100 kWh vs 900 kWh fixture),
  explicit no-verified-samples status when 0 verified households, and VSCR_households/VSCR_energy.
"""
from __future__ import annotations

import copy
import os
from pathlib import Path

import pytest

from evaluation.thesis_eval_protocol import (
    DATA_PROVENANCE,
    DEFAULT_RANDOM_SEED,
    DIFFERENTIAL_ATTRITION_THRESHOLD,
    IPMVP_GATE_MAX_ABS_NMBE,
    IPMVP_GATE_MAX_CV_RMSE,
    IPMVP_GATE_MIN_COMPLETENESS,
    IPMVP_GATE_MIN_R2,
    PROTOCOL_VERSION,
    LeakageDetectedError,
    build_synthetic_benchmark_dataset,
    check_train_holdout_leakage,
    compute_dataset_sha256,
    evaluate_experiment_1_multiojective_decision,
    evaluate_experiment_2_behavior_intervention,
    evaluate_experiment_3_ipmvp_baseline,
    run_full_thesis_eval,
)


# ---------------------------------------------------------------------------
# 1. Reproducibility & Metadata (including CE-11.3 two isolated empty temp dirs)
# ---------------------------------------------------------------------------


def test_metadata_and_provenance_invariants():
    report = run_full_thesis_eval(seed=DEFAULT_RANDOM_SEED)
    assert report["eval_rejected"] is False
    meta = report["metadata"]
    assert meta["protocol_version"] == PROTOCOL_VERSION == "m5-thesis-eval-v1"
    assert meta["random_seed"] == 42
    assert meta["data_provenance"] == DATA_PROVENANCE == "OFFLINE_SYNTHETIC_BENCHMARK"
    assert meta["proves_real_world_behavior_or_savings"] is False
    assert meta["real_recruitment_enabled"] is False
    assert isinstance(meta["dataset_sha256"], str) and len(meta["dataset_sha256"]) == 64
    assert isinstance(meta["git_commit"], str) and len(meta["git_commit"]) > 0


def test_ce11_3_strict_reproducibility_in_two_isolated_temp_dirs(tmp_path: Path):
    """Run seed=42 offline in two isolated empty temp dirs -> strictly equal results."""
    dir_a = tmp_path / "isolated_run_a"
    dir_b = tmp_path / "isolated_run_b"
    dir_a.mkdir()
    dir_b.mkdir()
    assert list(dir_a.iterdir()) == []
    assert list(dir_b.iterdir()) == []

    prev_cwd = Path.cwd()
    try:
        os.chdir(dir_a)
        report_a = run_full_thesis_eval(seed=42)
        os.chdir(dir_b)
        report_b = run_full_thesis_eval(seed=42)
    finally:
        os.chdir(prev_cwd)

    assert report_a["metadata"]["dataset_sha256"] == report_b["metadata"]["dataset_sha256"]
    assert report_a == report_b

    for exp_key in ("experiment_1", "experiment_2", "experiment_3"):
        ea = report_a[exp_key]
        eb = report_b[exp_key]
        assert ea["sample_ids"] == eb["sample_ids"]
        assert ea["numerators"] == eb["numerators"]
        assert ea["denominators"] == eb["denominators"]

    # Explicit unrounded metric strict equality across all 3 experiments
    for k in ("avg_carbon_reduction_kg", "csr", "pdr", "ndr", "profile_utility_gain"):
        assert report_a["experiment_1"][k] == report_b["experiment_1"][k]
    for k in ("rr", "car", "cfr", "itt_ar", "differential_attrition_gap"):
        assert report_a["experiment_2"][k] == report_b["experiment_2"][k]
    for k in ("verified_savings_total_kwh", "vscr_households", "vscr_energy"):
        assert report_a["experiment_3"][k] == report_b["experiment_3"][k]


def test_dataset_sha256_canonical_and_seed_sensitive():
    ds42_a = build_synthetic_benchmark_dataset(seed=42)
    ds42_b = build_synthetic_benchmark_dataset(seed=42)
    ds99 = build_synthetic_benchmark_dataset(seed=99)

    assert ds42_a["dataset_sha256"] == ds42_b["dataset_sha256"]
    assert compute_dataset_sha256(ds42_a) == ds42_a["dataset_sha256"]
    assert ds42_a["dataset_sha256"] != ds99["dataset_sha256"]


# ---------------------------------------------------------------------------
# 2. CE-11.3 Train/Holdout Leakage Detection (ID & Content-Fingerprint)
# ---------------------------------------------------------------------------


def test_ce11_3_train_holdout_disjoint_and_changed_id_leakage_rejected():
    ds = build_synthetic_benchmark_dataset(seed=42)
    train = ds["train_holdout_split"]["train"]
    holdout = ds["train_holdout_split"]["holdout"]
    assert len(train) > 0 and len(holdout) > 0

    clean = check_train_holdout_leakage(train, holdout, raise_on_leakage=True)
    assert clean["id_overlap_count"] == 0
    assert clean["content_fingerprint_overlap_count"] == 0
    assert clean["leakage_detected"] is False
    assert clean["eval_rejected"] is False

    # Deliberately copy a holdout sample into train WITH A CHANGED ID
    leaked_ds = copy.deepcopy(ds)
    forged = copy.deepcopy(leaked_ds["train_holdout_split"]["holdout"][0])
    forged["case_id"] = "forged_train_copy_with_new_id_999"
    forged["split"] = "train"
    leaked_ds["train_holdout_split"]["train"].append(forged)

    # 1) Default raise_on_leakage=True raises LeakageDetectedError
    with pytest.raises(LeakageDetectedError):
        run_full_thesis_eval(seed=42, dataset=leaked_ds, raise_on_leakage=True)

    # 2) raise_on_leakage=False returns explicit eval_rejected=True
    rejected = run_full_thesis_eval(seed=42, dataset=leaked_ds, raise_on_leakage=False)
    assert rejected["eval_rejected"] is True
    assert rejected["train_holdout_leakage_check"]["leakage_detected"] is True
    assert rejected["train_holdout_leakage_check"]["id_overlap_count"] == 0
    assert rejected["train_holdout_leakage_check"]["content_fingerprint_overlap_count"] == 1
    assert rejected["experiment_1"] is None
    assert rejected["experiment_2"] is None
    assert rejected["experiment_3"] is None


# ---------------------------------------------------------------------------
# 3. Experiment 1: Multi-Objective Low-Carbon Decision Evaluation
# ---------------------------------------------------------------------------


def test_experiment_1_synthetic_benchmark_metrics():
    report = run_full_thesis_eval(seed=42)
    e1 = report["experiment_1"]
    assert e1["num_cases"] == 30
    assert e1["avg_carbon_reduction_kg"] > 0.0
    assert e1["csr"] == 1.0
    assert 0.0 < e1["pdr"] <= 1.0
    assert e1["ndr"] == 1.0
    assert e1["profile_utility_gain"] > 0.0


def test_experiment_1_exact_pareto_and_csr_fixture():
    cases = [
        # Case 1: selected strictly dominates baseline & is feasible -> CSR=1, PDR=1, NDR=1
        {
            "case_id": "c1",
            "candidates": [
                {
                    "option_id": "base",
                    "carbon_kg": 10.0,
                    "cost_cny": 30.0,
                    "time_min": 40.0,
                    "comfort_score": 0.6,
                    "hard_constraints_satisfied": True,
                    "personalized_utility": 0.4,
                },
                {
                    "option_id": "sel",
                    "carbon_kg": 4.0,
                    "cost_cny": 20.0,
                    "time_min": 35.0,
                    "comfort_score": 0.8,
                    "hard_constraints_satisfied": True,
                    "personalized_utility": 0.8,
                },
            ],
            "selected_option_id": "sel",
            "baseline_selected_option_id": "base",
        },
        # Case 2: selected trades time for carbon (non-dominated, does not dominate base)
        {
            "case_id": "c2",
            "candidates": [
                {
                    "option_id": "base",
                    "carbon_kg": 8.0,
                    "cost_cny": 25.0,
                    "time_min": 30.0,
                    "comfort_score": 0.7,
                    "hard_constraints_satisfied": True,
                    "personalized_utility": 0.5,
                },
                {
                    "option_id": "sel",
                    "carbon_kg": 2.0,
                    "cost_cny": 15.0,
                    "time_min": 45.0,
                    "comfort_score": 0.75,
                    "hard_constraints_satisfied": True,
                    "personalized_utility": 0.7,
                },
            ],
            "selected_option_id": "sel",
            "baseline_selected_option_id": "base",
        },
    ]
    res = evaluate_experiment_1_multiojective_decision(cases)
    assert res["num_cases"] == 2
    assert res["avg_carbon_reduction_kg"] == pytest.approx(6.0)
    assert res["csr"] == 1.0
    assert res["pdr"] == 0.5
    assert res["ndr"] == 1.0
    assert res["profile_utility_gain"] == pytest.approx(0.3)


# ---------------------------------------------------------------------------
# 4. Experiment 2: Behavior Intervention & Adherence Decoupling (incl. CE-11.3)
# ---------------------------------------------------------------------------


def test_experiment_2_synthetic_benchmark_invariants():
    report = run_full_thesis_eval(seed=42)
    e2 = report["experiment_2"]
    assert 0.0 < e2["rr"] < 1.0
    assert 0.0 < e2["car"] <= 1.0
    assert 0.0 < e2["cfr"] < e2["car"]  # CAR > CFR whenever there are no_response records
    assert 0.0 < e2["itt_ar"] <= e2["car"]
    assert e2["passive_signal_excluded_from_self_report"] is True
    assert e2["passive_signal_records_excluded"] > 0
    assert e2["quiet_hours_violation_count"] == 0
    assert e2["differential_attrition_gap"] <= DIFFERENTIAL_ATTRITION_THRESHOLD
    assert e2["differential_attrition_alert"] is False


def test_ce11_3_behavior_car_excludes_no_response_strictly():
    """completed=2, failed=1, no_response=7 -> CAR = 2/3; +100 no_response leaves CAR == 2/3."""
    base_records = (
        [{"record_id": f"c{i}", "household_id": "h1", "arm": "intervention", "outcome": "completed", "sent_hour_local": 10} for i in range(2)]
        + [{"record_id": "f0", "household_id": "h1", "arm": "intervention", "outcome": "failed", "sent_hour_local": 11}]
        + [{"record_id": f"n{i}", "household_id": "h1", "arm": "intervention", "outcome": "no_response", "sent_hour_local": 12} for i in range(7)]
    )
    res_base = evaluate_experiment_2_behavior_intervention(base_records)
    assert res_base["rr"] == 3 / 10
    assert res_base["car"] == 2 / 3
    assert res_base["cfr"] == 2 / 10
    assert res_base["itt_ar"] == 2 / 10
    assert res_base["quiet_hours_violation_count"] == 0
    assert res_base["passive_signal_excluded_from_self_report"] is True

    # Append 100 more no_response records -> CAR MUST remain strictly 2/3!
    extended_records = base_records + [
        {"record_id": f"extra_n{i}", "household_id": "h1", "arm": "intervention", "outcome": "no_response", "sent_hour_local": 14}
        for i in range(100)
    ]
    res_ext = evaluate_experiment_2_behavior_intervention(extended_records)
    assert res_ext["car"] == 2 / 3
    assert res_ext["car"] == res_base["car"]
    assert res_ext["rr"] == 3 / 110
    assert res_ext["cfr"] == 2 / 110


def test_experiment_2_passive_exclusion_quiet_hours_and_attrition_alert():
    traces = {
        "households": [
            # Intervention: 3/10 dropped out (0.30)
            *[
                {"household_id": f"int_{i}", "arm": "intervention", "dropped_out": i < 3, "planned_opportunities": 2}
                for i in range(10)
            ],
            # Control: 1/10 dropped out (0.10) -> gap = 0.20 > 0.15 -> alert True!
            *[
                {"household_id": f"ctl_{i}", "arm": "control", "dropped_out": i < 1, "planned_opportunities": 2}
                for i in range(10)
            ],
        ],
        "records": [
            {"record_id": "r1", "household_id": "int_0", "arm": "intervention", "outcome": "completed", "source": "self_report", "sent_hour_local": 23},
            {"record_id": "r2", "household_id": "int_1", "arm": "intervention", "outcome": "explicit_not_done", "source": "self_report", "sent_hour_local": 3},
            # Passive sensor signal MUST be excluded from self-report numerator/denominator
            {"record_id": "p1", "household_id": "int_2", "arm": "intervention", "outcome": "completed", "source": "passive_sensor", "is_passive_signal": True, "sent_hour_local": None},
            {"record_id": "c1", "household_id": "ctl_0", "arm": "control", "outcome": "completed", "source": "self_report", "sent_hour_local": 10},
        ],
    }
    res = evaluate_experiment_2_behavior_intervention(traces)
    assert res["passive_signal_excluded_from_self_report"] is True
    assert res["passive_signal_records_excluded"] == 1
    assert res["car"] == 0.5  # 1 completed / 2 responded (passive excluded!)
    assert res["quiet_hours_violation_count"] == 2  # hours 23 and 3 inside [22, 7)
    assert res["differential_attrition_gap"] == pytest.approx(0.20)
    assert res["differential_attrition_alert"] is True


# ---------------------------------------------------------------------------
# 5. Experiment 3: IPMVP Option C 4-Gate Check & VSCR (incl. CE-11.3)
# ---------------------------------------------------------------------------


def test_experiment_3_synthetic_benchmark_4_gates_and_vscr():
    report = run_full_thesis_eval(seed=42)
    e3 = report["experiment_3"]
    assert e3["status"] == "ok"
    assert e3["has_verified_samples"] is True
    assert e3["unverified_households_excluded_from_savings"] is True
    assert e3["gate_thresholds"] == {
        "min_r2": IPMVP_GATE_MIN_R2,
        "max_cv_rmse": IPMVP_GATE_MAX_CV_RMSE,
        "max_abs_nmbe": IPMVP_GATE_MAX_ABS_NMBE,
        "min_completeness_rate": IPMVP_GATE_MIN_COMPLETENESS,
    }
    assert "protocol evaluation gates" in e3["gate_policy_note"]
    assert e3["verified_households"] == 17
    assert e3["unverified_households"] == 7
    assert e3["total_households"] == 24
    assert e3["vscr_households"] == 17 / 24
    assert e3["vscr_energy"] == e3["verified_baseline_kwh"] / e3["total_baseline_kwh"]
    assert e3["gate_failure_counts"]["r2"] == 2
    assert e3["gate_failure_counts"]["cv_rmse"] == 2
    assert e3["gate_failure_counts"]["nmbe"] == 2
    assert e3["gate_failure_counts"]["completeness_rate"] == 1


def test_ce11_3_ipmvp_unverified_strictly_excluded_and_zero_verified_status():
    """verified=100 kWh + unverified=900 kWh -> verified_savings_total_kwh==100.0, verified_households==1;
    removing verified household -> verified_households==0, has_verified_samples=False, savings is None.
    """
    hh_verified = {
        "household_id": "hh_ok",
        "r2": 0.88,
        "cv_rmse": 0.08,
        "nmbe": 0.01,
        "completeness_rate": 0.96,
        "baseline_kwh": 500.0,
        "actual_kwh": 400.0,  # +100 kWh verified
    }
    hh_unverified = {
        "household_id": "hh_bad",
        "r2": 0.60,  # fails R^2 < 0.75
        "cv_rmse": 0.10,
        "nmbe": 0.02,
        "completeness_rate": 0.95,
        "baseline_kwh": 1500.0,
        "actual_kwh": 600.0,  # +900 kWh unverified -> MUST be excluded!
    }

    res_both = evaluate_experiment_3_ipmvp_baseline([hh_verified, hh_unverified])
    assert res_both["status"] == "ok"
    assert res_both["has_verified_samples"] is True
    assert res_both["verified_households"] == 1
    assert res_both["unverified_households"] == 1
    assert res_both["verified_savings_total_kwh"] == 100.0
    assert res_both["unverified_savings_excluded_kwh"] == 900.0
    assert res_both["vscr_households"] == 0.5
    assert res_both["vscr_energy"] == 500.0 / 2000.0

    # Remove the verified household -> explicit no-verified-samples status
    res_none = evaluate_experiment_3_ipmvp_baseline([hh_unverified])
    assert res_none["verified_households"] == 0
    assert res_none["has_verified_samples"] is False
    assert res_none["status"] == "no_verified_samples"
    assert res_none["verified_savings_total_kwh"] is None
    assert res_none["unverified_savings_excluded_kwh"] == 900.0
    assert res_none["vscr_households"] == 0.0
    assert res_none["vscr_energy"] == 0.0


def test_experiment_3_all_four_gates_enforced_individually():
    households = [
        {"household_id": "fail_r2", "r2": 0.749, "cv_rmse": 0.10, "nmbe": 0.01, "completeness_rate": 0.95, "baseline_kwh": 300.0, "actual_kwh": 250.0},
        {"household_id": "fail_cv", "r2": 0.85, "cv_rmse": 0.151, "nmbe": 0.01, "completeness_rate": 0.95, "baseline_kwh": 300.0, "actual_kwh": 250.0},
        {"household_id": "fail_nmbe_pos", "r2": 0.85, "cv_rmse": 0.10, "nmbe": 0.051, "completeness_rate": 0.95, "baseline_kwh": 300.0, "actual_kwh": 250.0},
        {"household_id": "fail_nmbe_neg", "r2": 0.85, "cv_rmse": 0.10, "nmbe": -0.051, "completeness_rate": 0.95, "baseline_kwh": 300.0, "actual_kwh": 250.0},
        {"household_id": "fail_comp", "r2": 0.85, "cv_rmse": 0.10, "nmbe": 0.01, "completeness_rate": 0.899, "baseline_kwh": 300.0, "actual_kwh": 250.0},
    ]
    res = evaluate_experiment_3_ipmvp_baseline(households)
    assert res["verified_households"] == 0
    assert res["unverified_households"] == 5
    assert res["has_verified_samples"] is False
    assert res["status"] == "no_verified_samples"
    assert res["verified_savings_total_kwh"] is None
    assert res["gate_failure_counts"]["r2"] == 1
    assert res["gate_failure_counts"]["cv_rmse"] == 1
    assert res["gate_failure_counts"]["nmbe"] == 2
    assert res["gate_failure_counts"]["completeness_rate"] == 1
