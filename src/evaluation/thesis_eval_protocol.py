"""M5 Thesis 3-Experiment Reproducible Offline Evaluation Suite (`m5-thesis-eval-v1`).

Pure-Python, deterministic, zero-network offline evaluation protocol for thesis
chapters covering:
1. Experiment 1: Multi-objective low-carbon decision ranking (CSR, PDR, NDR,
   carbon reduction, profile utility gain vs non-personalized baseline).
2. Experiment 2: Dynamic behavior intervention & 3-state/6-state adherence
   decoupling (RR, CAR excluding no_response, CFR, ITT-AR, passive-signal
   exclusion, quiet-hours zero violation, differential attrition alert).
3. Experiment 3: IPMVP Option C 4-gate baseline verification (R^2 >= 0.75,
   CV-RMSE <= 0.15, |NMBE| <= 0.05, completeness >= 0.90; strict exclusion of
   unverified households from verified_savings_total_kwh; VSCR_households &
   VSCR_energy; explicit no-verified-samples status when verified_households==0).
4. CE-11.3 Reproducibility & Leakage Guard:
   - Deterministic dataset & canonical SHA-256 across isolated environments.
   - Train/holdout ID AND content-fingerprint leakage detection (catches copied
     holdout samples even when IDs are changed; raises `LeakageDetectedError`
     or returns `eval_rejected=True`).

Methodological disclaimer:
- All synthetic cohorts and traces generated here have provenance
  `OFFLINE_SYNTHETIC_BENCHMARK`.
- `proves_real_world_behavior_or_savings = False` and
  `real_recruitment_enabled = False`.
- Offline benchmark metrics MUST NOT be extrapolated as real-world human
  behavior change or metered household carbon savings.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union


PROTOCOL_VERSION = "m5-thesis-eval-v1"
DEFAULT_RANDOM_SEED = 42
DATA_PROVENANCE = "OFFLINE_SYNTHETIC_BENCHMARK"

# Experiment 2 constants
DIFFERENTIAL_ATTRITION_THRESHOLD = 0.15
DEFAULT_QUIET_HOURS_START = 22
DEFAULT_QUIET_HOURS_END = 7

# Experiment 3 protocol evaluation gates (explicitly labeled as protocol gates)
IPMVP_GATE_MIN_R2 = 0.75
IPMVP_GATE_MAX_CV_RMSE = 0.15
IPMVP_GATE_MAX_ABS_NMBE = 0.05
IPMVP_GATE_MIN_COMPLETENESS = 0.90

IPMVP_PROTOCOL_GATE_NOTE = (
    "R^2 >= 0.75, CV-RMSE <= 0.15, |NMBE| <= 0.05, and completeness_rate >= 0.90 "
    "are protocol evaluation gates for this offline thesis benchmark (m5-thesis-eval-v1), "
    "not a claim of official IPMVP/FEMP certification."
)

# Canonical outcome alias map (aligned with src/agent/energy/adherence_review.py)
_OUTCOME_ALIASES: Dict[str, str] = {
    "completed": "completed",
    "full_execution": "completed",
    "complete": "completed",
    "full": "completed",
    "done": "completed",
    "partial": "partial",
    "partial_execution": "partial",
    "half": "partial",
    "explicit_not_done": "explicit_not_done",
    "not_done": "explicit_not_done",
    "skipped": "explicit_not_done",
    "failed": "explicit_not_done",
    "fail": "explicit_not_done",
    "no_response": "no_response",
    "no_reply": "no_response",
    "silent": "no_response",
    "silence": "no_response",
    "unanswered": "no_response",
    "no_opportunity": "no_opportunity",
    "no_chance": "no_opportunity",
    "technical_missing": "technical_missing",
    "tech_missing": "technical_missing",
}

_DEFAULT_ID_KEYS = frozenset(
    {"id", "sample_id", "case_id", "household_id", "record_id", "split", "fold"}
)


class LeakageDetectedError(ValueError):
    """Raised when train/holdout ID or content-fingerprint overlap is detected."""


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def compute_dataset_sha256(dataset: Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 hex digest over dataset payload (excluding dataset_sha256)."""
    payload = {k: v for k, v in dataset.items() if k != "dataset_sha256"}
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _sample_content_fingerprint(
    sample: Mapping[str, Any],
    id_keys: Iterable[str] = _DEFAULT_ID_KEYS,
) -> str:
    """Compute canonical content SHA-256 ignoring identifier/split metadata fields."""
    ignore = set(id_keys)
    stripped = {k: v for k, v in sample.items() if k not in ignore}
    return hashlib.sha256(_canonical_json(stripped).encode("utf-8")).hexdigest()


def _extract_sample_id(
    sample: Mapping[str, Any],
    id_keys: Iterable[str] = _DEFAULT_ID_KEYS,
) -> Optional[str]:
    for key in ("sample_id", "case_id", "household_id", "record_id", "id"):
        if key in sample and sample[key] is not None:
            return str(sample[key])
    for key in id_keys:
        if key not in {"split", "fold"} and key in sample and sample[key] is not None:
            return str(sample[key])
    return None


def check_train_holdout_leakage(
    train_samples: Sequence[Mapping[str, Any]],
    holdout_samples: Sequence[Mapping[str, Any]],
    *,
    id_keys: Iterable[str] = _DEFAULT_ID_KEYS,
    raise_on_leakage: bool = True,
) -> Dict[str, Any]:
    """Verify train/holdout disjointness by BOTH sample ID and content fingerprint.

    Deliberately copying a holdout sample into train with a changed ID is caught
    via content-fingerprint matching and rejects evaluation.
    """
    train_ids = {
        sid for s in train_samples if (sid := _extract_sample_id(s, id_keys)) is not None
    }
    holdout_ids = {
        sid for s in holdout_samples if (sid := _extract_sample_id(s, id_keys)) is not None
    }
    id_overlap = sorted(train_ids & holdout_ids)

    train_fps = {_sample_content_fingerprint(s, id_keys) for s in train_samples}
    holdout_fps = {_sample_content_fingerprint(s, id_keys) for s in holdout_samples}
    fp_overlap = sorted(train_fps & holdout_fps)

    leakage_detected = bool(id_overlap or fp_overlap)
    result = {
        "train_count": len(train_samples),
        "holdout_count": len(holdout_samples),
        "id_overlap_count": len(id_overlap),
        "id_overlaps": id_overlap,
        "content_fingerprint_overlap_count": len(fp_overlap),
        "content_fingerprint_overlaps": fp_overlap,
        "leakage_detected": leakage_detected,
        "eval_rejected": leakage_detected,
    }
    if leakage_detected and raise_on_leakage:
        raise LeakageDetectedError(
            "Train/holdout leakage detected: "
            f"id_overlap_count={len(id_overlap)}, "
            f"content_fingerprint_overlap_count={len(fp_overlap)}"
        )
    return result


def get_git_commit_safe(repo_root: Optional[Path] = None) -> str:
    """Return current git commit hash, or 'unknown' in offline/sandbox environments."""
    cwd = str(repo_root) if repo_root is not None else str(Path(__file__).resolve().parents[2])
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        commit = out.decode("utf-8", errors="ignore").strip()
        if commit and len(commit) >= 7:
            return commit
    except Exception:
        pass
    return "unknown"


# ---------------------------------------------------------------------------
# Deterministic Synthetic Benchmark Dataset Builder
# ---------------------------------------------------------------------------


def _build_exp1_cases(rng: random.Random, n_cases: int = 30) -> List[Dict[str, Any]]:
    """Generate deterministic multi-objective low-carbon decision benchmark cases."""
    cases: List[Dict[str, Any]] = []
    domains = ("travel", "energy")

    for idx in range(n_cases):
        domain = domains[idx % 2]
        w_carbon = round(rng.uniform(0.35, 0.55), 3)
        w_cost = round(rng.uniform(0.15, 0.28), 3)
        w_time = round(rng.uniform(0.10, 0.22), 3)
        w_comfort = round(max(0.05, 1.0 - (w_carbon + w_cost + w_time)), 3)
        w_sum = w_carbon + w_cost + w_time + w_comfort
        weights = {
            "carbon": w_carbon / w_sum,
            "cost": w_cost / w_sum,
            "time": w_time / w_sum,
            "comfort": w_comfort / w_sum,
        }

        base_carbon = rng.uniform(3.2, 12.0) if domain == "travel" else rng.uniform(4.0, 14.0)
        base_cost = rng.uniform(18.0, 65.0) if domain == "travel" else rng.uniform(25.0, 80.0)
        base_time = rng.uniform(35.0, 90.0) if domain == "travel" else rng.uniform(15.0, 45.0)
        base_comfort = rng.uniform(0.55, 0.72)

        strictly_dominate = (idx % 10) < 7

        opt_baseline = {
            "option_id": "opt_baseline",
            "carbon_kg": base_carbon,
            "cost_cny": base_cost,
            "time_min": base_time,
            "comfort_score": base_comfort,
            "hard_constraints_satisfied": (idx % 6) != 0,
        }

        if strictly_dominate:
            green_time = base_time * rng.uniform(0.82, 0.96)
            green_comfort = min(0.98, base_comfort + rng.uniform(0.05, 0.16))
        else:
            green_time = base_time * rng.uniform(1.04, 1.16)
            green_comfort = min(0.98, base_comfort + rng.uniform(0.08, 0.18))

        opt_green = {
            "option_id": "opt_green_personalized",
            "carbon_kg": base_carbon * rng.uniform(0.28, 0.52),
            "cost_cny": base_cost * rng.uniform(0.55, 0.85),
            "time_min": green_time,
            "comfort_score": green_comfort,
            "hard_constraints_satisfied": True,
        }

        opt_infeasible = {
            "option_id": "opt_infeasible_extreme",
            "carbon_kg": base_carbon * 0.08,
            "cost_cny": base_cost * 0.15,
            "time_min": base_time * 1.45,
            "comfort_score": 0.22,
            "hard_constraints_satisfied": False,
        }

        opt_premium = {
            "option_id": "opt_fast_high_carbon",
            "carbon_kg": base_carbon * rng.uniform(1.15, 1.35),
            "cost_cny": base_cost * rng.uniform(1.30, 1.65),
            "time_min": base_time * rng.uniform(0.65, 0.78),
            "comfort_score": min(0.99, base_comfort + 0.18),
            "hard_constraints_satisfied": True,
        }

        candidates = [opt_baseline, opt_green, opt_infeasible, opt_premium]

        max_c = max(c["carbon_kg"] for c in candidates)
        min_c = min(c["carbon_kg"] for c in candidates)
        max_p = max(c["cost_cny"] for c in candidates)
        min_p = min(c["cost_cny"] for c in candidates)
        max_t = max(c["time_min"] for c in candidates)
        min_t = min(c["time_min"] for c in candidates)

        def _norm_low(val: float, lo: float, hi: float) -> float:
            return 1.0 if hi <= lo else (hi - val) / (hi - lo)

        for cand in candidates:
            nc = _norm_low(cand["carbon_kg"], min_c, max_c)
            np_ = _norm_low(cand["cost_cny"], min_p, max_p)
            nt = _norm_low(cand["time_min"], min_t, max_t)
            ncf = cand["comfort_score"]
            cand["personalized_utility"] = (
                weights["carbon"] * nc
                + weights["cost"] * np_
                + weights["time"] * nt
                + weights["comfort"] * ncf
            )
            cand["baseline_utility"] = 0.25 * (nc + np_ + nt + ncf)

        cases.append(
            {
                "case_id": f"exp1_case_{idx + 1:02d}",
                "split": "train" if idx < int(n_cases * 0.7) else "holdout",
                "domain": domain,
                "profile_weights": weights,
                "candidates": candidates,
                "selected_option_id": "opt_green_personalized",
                "baseline_selected_option_id": "opt_baseline",
            }
        )
    return cases


def _build_exp2_traces(
    rng: random.Random, households_per_arm: int = 20, opportunities_per_hh: int = 10
) -> Dict[str, Any]:
    """Generate deterministic 3-state/6-state behavior intervention traces with two RCT arms."""
    records: List[Dict[str, Any]] = []
    households_meta: List[Dict[str, Any]] = []

    for arm in ("intervention", "control"):
        # Synthetic attrition: intervention 10% (2/20), control 15% (3/20) -> gap 0.05 <= 0.15
        dropout_count = 2 if arm == "intervention" else 3
        for hh_idx in range(households_per_arm):
            hh_id = f"{arm[:3]}_hh_{hh_idx + 1:02d}"
            dropped_out = hh_idx < dropout_count
            dropout_after = rng.randint(3, 5) if dropped_out else opportunities_per_hh
            households_meta.append(
                {
                    "household_id": hh_id,
                    "arm": arm,
                    "dropped_out": dropped_out,
                    "planned_opportunities": opportunities_per_hh,
                }
            )
            for opp_idx in range(opportunities_per_hh):
                # Schedule reminders strictly outside quiet hours (22:00-07:00) -> 08:00..20:00
                sent_hour = rng.randint(8, 20)
                if opp_idx >= dropout_after:
                    outcome = "no_response"
                else:
                    draw = rng.random()
                    if arm == "intervention":
                        if draw < 0.56:
                            outcome = "completed"
                        elif draw < 0.72:
                            outcome = "partial"
                        elif draw < 0.84:
                            outcome = "explicit_not_done"
                        else:
                            outcome = "no_response"
                    else:
                        if draw < 0.36:
                            outcome = "completed"
                        elif draw < 0.52:
                            outcome = "partial"
                        elif draw < 0.74:
                            outcome = "explicit_not_done"
                        else:
                            outcome = "no_response"

                records.append(
                    {
                        "record_id": f"{hh_id}_opp_{opp_idx + 1:02d}",
                        "household_id": hh_id,
                        "arm": arm,
                        "outcome": outcome,
                        "source": "self_report",
                        "sent_hour_local": sent_hour,
                        "quiet_hours_start": DEFAULT_QUIET_HOURS_START,
                        "quiet_hours_end": DEFAULT_QUIET_HOURS_END,
                        "dropped_out": dropped_out,
                    }
                )

            # Synthetic passive sensor signals (MUST be excluded from self-report metrics)
            if hh_idx % 4 == 0:
                records.append(
                    {
                        "record_id": f"{hh_id}_passive_01",
                        "household_id": hh_id,
                        "arm": arm,
                        "outcome": "completed",
                        "source": "passive_sensor",
                        "is_passive_signal": True,
                        "sent_hour_local": None,
                        "quiet_hours_start": DEFAULT_QUIET_HOURS_START,
                        "quiet_hours_end": DEFAULT_QUIET_HOURS_END,
                        "dropped_out": dropped_out,
                    }
                )

    return {
        "households": households_meta,
        "records": records,
    }


def _build_exp3_households(rng: random.Random, n_households: int = 24) -> List[Dict[str, Any]]:
    """Generate deterministic synthetic household cohorts for IPMVP Option C 4-gate check."""
    households: List[Dict[str, Any]] = []
    failure_modes = {
        17: "low_r2",
        18: "low_r2",
        19: "high_cv_rmse",
        20: "high_cv_rmse",
        21: "high_nmbe",
        22: "high_nmbe",
        23: "low_completeness",
    }

    for idx in range(n_households):
        hh_id = f"exp3_hh_{idx + 1:02d}"
        baseline_kwh = rng.uniform(260.0, 620.0)
        mode = failure_modes.get(idx, "pass")

        if mode == "pass":
            r2 = rng.uniform(0.79, 0.96)
            cv_rmse = rng.uniform(0.04, 0.13)
            nmbe = rng.uniform(-0.042, 0.042)
            completeness_rate = rng.uniform(0.92, 1.0)
            if idx in (15, 16):
                actual_kwh = baseline_kwh * rng.uniform(1.02, 1.07)
            else:
                actual_kwh = baseline_kwh * rng.uniform(0.84, 0.95)
        elif mode == "low_r2":
            r2 = rng.uniform(0.45, 0.68)
            cv_rmse = rng.uniform(0.08, 0.13)
            nmbe = rng.uniform(-0.03, 0.03)
            completeness_rate = rng.uniform(0.93, 1.0)
            actual_kwh = baseline_kwh * rng.uniform(0.78, 0.88)
        elif mode == "high_cv_rmse":
            r2 = rng.uniform(0.78, 0.86)
            cv_rmse = rng.uniform(0.18, 0.28)
            nmbe = rng.uniform(-0.03, 0.03)
            completeness_rate = rng.uniform(0.93, 1.0)
            actual_kwh = baseline_kwh * rng.uniform(0.76, 0.86)
        elif mode == "high_nmbe":
            r2 = rng.uniform(0.80, 0.90)
            cv_rmse = rng.uniform(0.07, 0.12)
            nmbe = rng.choice([-1.0, 1.0]) * rng.uniform(0.065, 0.11)
            completeness_rate = rng.uniform(0.94, 1.0)
            actual_kwh = baseline_kwh * rng.uniform(0.80, 0.89)
        else:
            r2 = rng.uniform(0.82, 0.92)
            cv_rmse = rng.uniform(0.06, 0.11)
            nmbe = rng.uniform(-0.02, 0.02)
            completeness_rate = rng.uniform(0.68, 0.84)
            actual_kwh = baseline_kwh * rng.uniform(0.75, 0.85)

        households.append(
            {
                "household_id": hh_id,
                "r2": r2,
                "cv_rmse": cv_rmse,
                "nmbe": nmbe,
                "completeness_rate": completeness_rate,
                "baseline_kwh": baseline_kwh,
                "actual_kwh": actual_kwh,
                "has_structural_break": False,
            }
        )
    return households


def build_synthetic_benchmark_dataset(seed: int = DEFAULT_RANDOM_SEED) -> Dict[str, Any]:
    """Build deterministic synthetic benchmark dataset with canonical SHA-256 digest."""
    rng = random.Random(int(seed))
    exp1_cases = _build_exp1_cases(rng)
    exp2_traces = _build_exp2_traces(rng)
    exp3_households = _build_exp3_households(rng)

    train_split = [c for c in exp1_cases if c.get("split") == "train"]
    holdout_split = [c for c in exp1_cases if c.get("split") == "holdout"]

    dataset: Dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "random_seed": int(seed),
        "data_provenance": DATA_PROVENANCE,
        "experiment_1_cases": exp1_cases,
        "experiment_2_traces": exp2_traces,
        "experiment_3_households": exp3_households,
        "train_holdout_split": {
            "train": train_split,
            "holdout": holdout_split,
        },
    }
    dataset["dataset_sha256"] = compute_dataset_sha256(dataset)
    return dataset


# ---------------------------------------------------------------------------
# Experiment 1: Multi-Objective Low-Carbon Decision Evaluation
# ---------------------------------------------------------------------------


def _pareto_dominates(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Return True iff option `a` Pareto-dominates `b`.

    Objectives: minimize (carbon_kg, cost_cny, time_min), maximize comfort_score.
    """
    no_worse = (
        float(a["carbon_kg"]) <= float(b["carbon_kg"])
        and float(a["cost_cny"]) <= float(b["cost_cny"])
        and float(a["time_min"]) <= float(b["time_min"])
        and float(a["comfort_score"]) >= float(b["comfort_score"])
    )
    if not no_worse:
        return False
    strictly_better = (
        float(a["carbon_kg"]) < float(b["carbon_kg"])
        or float(a["cost_cny"]) < float(b["cost_cny"])
        or float(a["time_min"]) < float(b["time_min"])
        or float(a["comfort_score"]) > float(b["comfort_score"])
    )
    return strictly_better


def evaluate_experiment_1_multiojective_decision(
    cases: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Evaluate multi-objective low-carbon decision traces (unrounded IEEE-754 floats).

    Computes:
    - avg_carbon_reduction_kg: mean (baseline_selected.carbon_kg - selected.carbon_kg)
    - csr: hard Constraint Satisfaction Rate (0..1)
    - pdr: Pareto Dominance Rate (selected dominates baseline_selected)
    - ndr: Non-Dominated Rate (selected is feasible & not dominated by any feasible candidate)
    - profile_utility_gain: mean (selected.personalized_utility - baseline_selected.personalized_utility)
    """
    total = len(cases)
    sample_ids = [str(c.get("case_id", f"case_{i}")) for i, c in enumerate(cases)]
    if total == 0:
        return {
            "num_cases": 0,
            "sample_ids": [],
            "numerators": {
                "carbon_reduction_sum_kg": 0.0,
                "csr_hits": 0,
                "baseline_csr_hits": 0,
                "pdr_hits": 0,
                "ndr_hits": 0,
                "profile_utility_gain_sum": 0.0,
            },
            "denominators": {"total_cases": 0},
            "avg_carbon_reduction_kg": 0.0,
            "csr": 0.0,
            "baseline_csr": 0.0,
            "pdr": 0.0,
            "ndr": 0.0,
            "profile_utility_gain": 0.0,
            "avg_personalized_utility": 0.0,
            "avg_baseline_utility": 0.0,
        }

    carbon_reductions: List[float] = []
    utility_gains: List[float] = []
    selected_utilities: List[float] = []
    baseline_utilities: List[float] = []
    csr_hits = 0
    baseline_csr_hits = 0
    pdr_hits = 0
    ndr_hits = 0

    for case in cases:
        candidates = list(case.get("candidates", []))
        by_id = {str(c["option_id"]): c for c in candidates}
        sel_id = str(case["selected_option_id"])
        base_id = str(case["baseline_selected_option_id"])
        if sel_id not in by_id or base_id not in by_id:
            raise ValueError(
                f"Case {case.get('case_id')!r} references missing option_id ({sel_id!r}, {base_id!r})"
            )
        selected = by_id[sel_id]
        baseline = by_id[base_id]

        carbon_reductions.append(float(baseline["carbon_kg"]) - float(selected["carbon_kg"]))

        sel_util = float(selected["personalized_utility"])
        base_util = float(baseline["personalized_utility"])
        selected_utilities.append(sel_util)
        baseline_utilities.append(base_util)
        utility_gains.append(sel_util - base_util)

        sel_feasible = bool(selected.get("hard_constraints_satisfied", False))
        base_feasible = bool(baseline.get("hard_constraints_satisfied", False))
        if sel_feasible:
            csr_hits += 1
        if base_feasible:
            baseline_csr_hits += 1

        if _pareto_dominates(selected, baseline):
            pdr_hits += 1

        feasible_pool = [c for c in candidates if bool(c.get("hard_constraints_satisfied", False))]
        if sel_feasible and not any(
            str(other["option_id"]) != sel_id and _pareto_dominates(other, selected)
            for other in feasible_pool
        ):
            ndr_hits += 1

    carbon_sum = sum(carbon_reductions)
    utility_gain_sum = sum(utility_gains)

    return {
        "num_cases": total,
        "sample_ids": sample_ids,
        "numerators": {
            "carbon_reduction_sum_kg": carbon_sum,
            "csr_hits": csr_hits,
            "baseline_csr_hits": baseline_csr_hits,
            "pdr_hits": pdr_hits,
            "ndr_hits": ndr_hits,
            "profile_utility_gain_sum": utility_gain_sum,
        },
        "denominators": {"total_cases": total},
        "avg_carbon_reduction_kg": carbon_sum / total,
        "csr": csr_hits / total,
        "baseline_csr": baseline_csr_hits / total,
        "pdr": pdr_hits / total,
        "ndr": ndr_hits / total,
        "profile_utility_gain": utility_gain_sum / total,
        "avg_personalized_utility": sum(selected_utilities) / total,
        "avg_baseline_utility": sum(baseline_utilities) / total,
    }


evaluate_experiment_1_multiobjective_decision = evaluate_experiment_1_multiojective_decision


# ---------------------------------------------------------------------------
# Experiment 2: Dynamic Behavior Intervention & Adherence Decoupling
# ---------------------------------------------------------------------------


def _normalize_outcome(raw: Any) -> str:
    text = str(raw or "").strip().lower()
    if text not in _OUTCOME_ALIASES:
        raise ValueError(f"Unsupported behavior outcome: {raw!r}")
    return _OUTCOME_ALIASES[text]


def _is_passive_record(rec: Mapping[str, Any]) -> bool:
    if bool(rec.get("is_passive_signal", False)):
        return True
    src = str(rec.get("source", "self_report")).strip().lower()
    return src in {"passive", "passive_sensor", "meter_passive", "device_telemetry"}


def _is_quiet_hours_violation(rec: Mapping[str, Any]) -> bool:
    if rec.get("quiet_hours_violation") is True:
        return True
    hour = rec.get("sent_hour_local")
    if hour is None:
        return False
    h = int(hour)
    start = int(rec.get("quiet_hours_start", DEFAULT_QUIET_HOURS_START))
    end = int(rec.get("quiet_hours_end", DEFAULT_QUIET_HOURS_END))
    if start > end:
        return h >= start or h < end
    return start <= h < end


def _compute_arm_adherence(
    records: Sequence[Mapping[str, Any]],
    randomized_planned_total: Optional[int] = None,
) -> Dict[str, Any]:
    counts = {
        "completed": 0,
        "partial": 0,
        "explicit_not_done": 0,
        "no_response": 0,
        "no_opportunity": 0,
        "technical_missing": 0,
    }
    for rec in records:
        outcome = _normalize_outcome(rec.get("outcome"))
        counts[outcome] += 1

    responded = counts["completed"] + counts["partial"] + counts["explicit_not_done"]
    planned = responded + counts["no_response"]
    itt_denom = randomized_planned_total if randomized_planned_total is not None else planned

    rr = (responded / planned) if planned > 0 else None
    # CAR STRICTLY excludes `no_response` from denominator!
    car = (counts["completed"] / responded) if responded > 0 else None
    cfr = (counts["completed"] / planned) if planned > 0 else None
    itt_ar = (counts["completed"] / itt_denom) if itt_denom > 0 else None

    return {
        "counts": counts,
        "numerators": {
            "responded": responded,
            "completed": counts["completed"],
        },
        "denominators": {
            "planned": planned,
            "responded": responded,
            "itt_planned": itt_denom,
        },
        "planned": planned,
        "responded": responded,
        "itt_denominator": itt_denom,
        "rr": rr,
        "car": car,
        "cfr": cfr,
        "itt_ar": itt_ar,
    }


def evaluate_experiment_2_behavior_intervention(
    traces: Union[Mapping[str, Any], Sequence[Mapping[str, Any]]],
) -> Dict[str, Any]:
    """Evaluate behavior intervention traces with 4 decoupled adherence metrics.

    Metrics (unrounded IEEE-754 floats):
    - rr: Response Rate = responded / planned
    - car: Conditional Adherence Rate = completed / responded (STRICTLY excludes no_response)
    - cfr: Completed Full Rate = completed / planned
    - itt_ar: Intent-to-Treat Adherence Rate across randomized arm
    - passive_signal_excluded_from_self_report: True
    - quiet_hours_violation_count: count of reminders sent during quiet hours
    - differential_attrition_gap & differential_attrition_alert (> 0.15)
    """
    if isinstance(traces, Mapping):
        raw_records = list(traces.get("records", []))
        households_meta = list(traces.get("households", []))
    else:
        raw_records = list(traces)
        households_meta = []

    self_report_records: List[Mapping[str, Any]] = []
    passive_excluded_count = 0
    quiet_hours_violations = 0

    for rec in raw_records:
        if _is_quiet_hours_violation(rec):
            quiet_hours_violations += 1
        if _is_passive_record(rec):
            passive_excluded_count += 1
            continue
        self_report_records.append(rec)

    by_arm: Dict[str, List[Mapping[str, Any]]] = {"intervention": [], "control": []}
    for rec in self_report_records:
        arm = str(rec.get("arm", "intervention")).strip().lower()
        if arm not in by_arm:
            by_arm[arm] = []
        by_arm[arm].append(rec)

    arm_hh_total: Dict[str, int] = {"intervention": 0, "control": 0}
    arm_hh_dropped: Dict[str, int] = {"intervention": 0, "control": 0}
    arm_itt_planned: Dict[str, Optional[int]] = {"intervention": None, "control": None}

    if households_meta:
        arm_itt_planned = {"intervention": 0, "control": 0}
        for hh in households_meta:
            arm = str(hh.get("arm", "intervention")).strip().lower()
            arm_hh_total[arm] = arm_hh_total.get(arm, 0) + 1
            if bool(hh.get("dropped_out", False)):
                arm_hh_dropped[arm] = arm_hh_dropped.get(arm, 0) + 1
            planned_opp = int(hh.get("planned_opportunities", 0))
            arm_itt_planned[arm] = (arm_itt_planned.get(arm) or 0) + planned_opp
    else:
        seen_hh: Dict[str, Dict[str, bool]] = {"intervention": {}, "control": {}}
        for rec in self_report_records:
            arm = str(rec.get("arm", "intervention")).strip().lower()
            hh_id = str(rec.get("household_id", "hh_default"))
            seen_hh.setdefault(arm, {})
            seen_hh[arm][hh_id] = seen_hh[arm].get(hh_id, False) or bool(rec.get("dropped_out", False))
        for arm, hh_map in seen_hh.items():
            arm_hh_total[arm] = len(hh_map)
            arm_hh_dropped[arm] = sum(1 for d in hh_map.values() if d)

    attrition_intervention = (
        (arm_hh_dropped["intervention"] / arm_hh_total["intervention"])
        if arm_hh_total.get("intervention", 0) > 0
        else 0.0
    )
    attrition_control = (
        (arm_hh_dropped["control"] / arm_hh_total["control"])
        if arm_hh_total.get("control", 0) > 0
        else 0.0
    )
    differential_attrition_gap = abs(attrition_intervention - attrition_control)
    differential_attrition_alert = differential_attrition_gap > DIFFERENTIAL_ATTRITION_THRESHOLD

    intervention_metrics = _compute_arm_adherence(
        by_arm["intervention"],
        randomized_planned_total=arm_itt_planned.get("intervention") or None,
    )
    control_metrics = _compute_arm_adherence(
        by_arm["control"],
        randomized_planned_total=arm_itt_planned.get("control") or None,
    )
    overall_itt_total: Optional[int] = None
    if households_meta:
        overall_itt_total = sum(v for v in arm_itt_planned.values() if v is not None)
    overall_metrics = _compute_arm_adherence(
        self_report_records,
        randomized_planned_total=overall_itt_total,
    )

    primary = intervention_metrics if by_arm["intervention"] else overall_metrics

    itt_ar_lift: Optional[float] = None
    if intervention_metrics["itt_ar"] is not None and control_metrics["itt_ar"] is not None:
        itt_ar_lift = intervention_metrics["itt_ar"] - control_metrics["itt_ar"]

    sample_ids = [
        str(rec.get("record_id", f"rec_{i}")) for i, rec in enumerate(self_report_records)
    ]

    return {
        "sample_ids": sample_ids,
        "numerators": primary["numerators"],
        "denominators": primary["denominators"],
        "rr": primary["rr"],
        "car": primary["car"],
        "cfr": primary["cfr"],
        "itt_ar": primary["itt_ar"],
        "itt_ar_lift_vs_control": itt_ar_lift,
        "passive_signal_excluded_from_self_report": True,
        "passive_signal_records_excluded": passive_excluded_count,
        "quiet_hours_violation_count": quiet_hours_violations,
        "attrition_intervention": attrition_intervention,
        "attrition_control": attrition_control,
        "differential_attrition_gap": differential_attrition_gap,
        "differential_attrition_threshold": DIFFERENTIAL_ATTRITION_THRESHOLD,
        "differential_attrition_alert": differential_attrition_alert,
        "arms": {
            "intervention": intervention_metrics,
            "control": control_metrics,
        },
        "overall": overall_metrics,
    }


# ---------------------------------------------------------------------------
# Experiment 3: IPMVP Option C 4-Gate Baseline Verification
# ---------------------------------------------------------------------------


def evaluate_experiment_3_ipmvp_baseline(
    households: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Evaluate synthetic household cohorts under IPMVP Option C 4-gate check.

    Protocol evaluation gates:
    - r2 >= 0.75
    - cv_rmse <= 0.15
    - abs(nmbe) <= 0.05
    - completeness_rate >= 0.90
    (and no structural break)

    Invariants:
    - Unverified households are STRICTLY excluded from `verified_savings_total_kwh`.
    - Computes `vscr_households` and `vscr_energy`.
    - When `verified_households == 0`, returns explicit `status="no_verified_samples"`,
      `has_verified_samples=False`, and `verified_savings_total_kwh=None`.
    """
    total_households = len(households)
    verified_households = 0
    unverified_households = 0
    verified_savings_sum = 0.0
    unverified_savings_excluded_kwh = 0.0
    verified_baseline_kwh = 0.0
    total_baseline_kwh = 0.0

    gate_failure_counts = {
        "r2": 0,
        "cv_rmse": 0,
        "nmbe": 0,
        "completeness_rate": 0,
        "structural_break": 0,
    }
    household_results: List[Dict[str, Any]] = []
    verified_ids: List[str] = []
    unverified_ids: List[str] = []

    for hh in households:
        hh_id = str(hh["household_id"])
        r2 = float(hh["r2"])
        cv_rmse = float(hh["cv_rmse"])
        nmbe = float(hh["nmbe"])
        completeness_rate = float(hh["completeness_rate"])
        baseline_kwh = float(hh["baseline_kwh"])
        actual_kwh = float(hh["actual_kwh"])
        has_structural_break = bool(hh.get("has_structural_break", False))

        raw_savings_kwh = baseline_kwh - actual_kwh
        total_baseline_kwh += baseline_kwh

        r2_ok = math.isfinite(r2) and r2 >= IPMVP_GATE_MIN_R2
        cv_rmse_ok = math.isfinite(cv_rmse) and cv_rmse <= IPMVP_GATE_MAX_CV_RMSE
        nmbe_ok = math.isfinite(nmbe) and abs(nmbe) <= IPMVP_GATE_MAX_ABS_NMBE
        completeness_ok = (
            math.isfinite(completeness_rate) and completeness_rate >= IPMVP_GATE_MIN_COMPLETENESS
        )
        no_break = not has_structural_break

        failed_gates: List[str] = []
        if not r2_ok:
            failed_gates.append("r2")
            gate_failure_counts["r2"] += 1
        if not cv_rmse_ok:
            failed_gates.append("cv_rmse")
            gate_failure_counts["cv_rmse"] += 1
        if not nmbe_ok:
            failed_gates.append("nmbe")
            gate_failure_counts["nmbe"] += 1
        if not completeness_ok:
            failed_gates.append("completeness_rate")
            gate_failure_counts["completeness_rate"] += 1
        if not no_break:
            failed_gates.append("structural_break")
            gate_failure_counts["structural_break"] += 1

        verified = len(failed_gates) == 0
        if verified:
            verified_households += 1
            verified_ids.append(hh_id)
            verified_savings_sum += raw_savings_kwh
            verified_baseline_kwh += baseline_kwh
            status = "verified"
            counted_savings_kwh: Optional[float] = raw_savings_kwh
        else:
            unverified_households += 1
            unverified_ids.append(hh_id)
            unverified_savings_excluded_kwh += raw_savings_kwh
            status = "unverified"
            counted_savings_kwh = None

        household_results.append(
            {
                "household_id": hh_id,
                "status": status,
                "failed_gates": failed_gates,
                "r2": r2,
                "cv_rmse": cv_rmse,
                "nmbe": nmbe,
                "completeness_rate": completeness_rate,
                "baseline_kwh": baseline_kwh,
                "actual_kwh": actual_kwh,
                "raw_savings_kwh": raw_savings_kwh,
                "counted_verified_savings_kwh": counted_savings_kwh,
            }
        )

    has_verified_samples = verified_households > 0
    cohort_status = "ok" if has_verified_samples else "no_verified_samples"
    verified_savings_total_kwh: Optional[float] = (
        verified_savings_sum if has_verified_samples else None
    )

    vscr_households = (verified_households / total_households) if total_households > 0 else 0.0
    vscr_energy = (
        (verified_baseline_kwh / total_baseline_kwh) if total_baseline_kwh > 0.0 else 0.0
    )

    return {
        "status": cohort_status,
        "has_verified_samples": has_verified_samples,
        "gate_thresholds": {
            "min_r2": IPMVP_GATE_MIN_R2,
            "max_cv_rmse": IPMVP_GATE_MAX_CV_RMSE,
            "max_abs_nmbe": IPMVP_GATE_MAX_ABS_NMBE,
            "min_completeness_rate": IPMVP_GATE_MIN_COMPLETENESS,
        },
        "gate_policy_note": IPMVP_PROTOCOL_GATE_NOTE,
        "sample_ids": [h["household_id"] for h in household_results],
        "verified_household_ids": verified_ids,
        "unverified_household_ids": unverified_ids,
        "numerators": {
            "verified_households": verified_households,
            "verified_baseline_kwh": verified_baseline_kwh,
            "verified_savings_total_kwh": verified_savings_total_kwh,
        },
        "denominators": {
            "total_households": total_households,
            "total_baseline_kwh": total_baseline_kwh,
        },
        "total_households": total_households,
        "verified_households": verified_households,
        "unverified_households": unverified_households,
        "unverified_households_excluded_from_savings": True,
        "verified_savings_total_kwh": verified_savings_total_kwh,
        "unverified_savings_excluded_kwh": unverified_savings_excluded_kwh,
        "verified_baseline_kwh": verified_baseline_kwh,
        "total_baseline_kwh": total_baseline_kwh,
        "vscr_households": vscr_households,
        "vscr_energy": vscr_energy,
        "gate_failure_counts": gate_failure_counts,
        "households": household_results,
    }


# ---------------------------------------------------------------------------
# Full Reproducible Evaluation Runner
# ---------------------------------------------------------------------------


def run_full_thesis_eval(
    seed: int = DEFAULT_RANDOM_SEED,
    *,
    dataset: Optional[Mapping[str, Any]] = None,
    raise_on_leakage: bool = True,
) -> Dict[str, Any]:
    """Run all 3 thesis evaluation experiments and produce a reproducible JSON report.

    Enforces train/holdout ID & content-fingerprint leakage detection before
    evaluating. When leakage is detected:
    - If `raise_on_leakage=True` (default), raises `LeakageDetectedError`.
    - If `raise_on_leakage=False`, returns a rejected report with `eval_rejected=True`
      and omits experiment scores.
    """
    active_dataset = (
        dict(dataset) if dataset is not None else build_synthetic_benchmark_dataset(seed=seed)
    )
    dataset_sha256 = compute_dataset_sha256(active_dataset)

    split = active_dataset.get("train_holdout_split", {})
    train_samples = list(split.get("train", []))
    holdout_samples = list(split.get("holdout", []))
    leakage_check = check_train_holdout_leakage(
        train_samples,
        holdout_samples,
        raise_on_leakage=raise_on_leakage,
    )

    metadata = {
        "protocol_version": PROTOCOL_VERSION,
        "dataset_sha256": dataset_sha256,
        "random_seed": int(active_dataset.get("random_seed", seed)),
        "git_commit": get_git_commit_safe(),
        "data_provenance": str(active_dataset.get("data_provenance", DATA_PROVENANCE)),
        "proves_real_world_behavior_or_savings": False,
        "real_recruitment_enabled": False,
    }

    if leakage_check["eval_rejected"]:
        return {
            "eval_rejected": True,
            "rejection_reason": "train_holdout_leakage_detected",
            "metadata": metadata,
            "train_holdout_leakage_check": leakage_check,
            "experiment_1": None,
            "experiment_2": None,
            "experiment_3": None,
        }

    exp1 = evaluate_experiment_1_multiojective_decision(active_dataset["experiment_1_cases"])
    exp2 = evaluate_experiment_2_behavior_intervention(active_dataset["experiment_2_traces"])
    exp3 = evaluate_experiment_3_ipmvp_baseline(active_dataset["experiment_3_households"])

    return {
        "eval_rejected": False,
        "metadata": metadata,
        "train_holdout_leakage_check": leakage_check,
        "experiment_1": exp1,
        "experiment_2": exp2,
        "experiment_3": exp3,
    }
