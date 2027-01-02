"""Run M5 Thesis 3-Experiment Reproducible Offline Evaluation Suite (`m5-thesis-eval-v1`).

Generates `docs/operations/thesis-eval-sample-20270102.json` with seed=42.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from evaluation.thesis_eval_protocol import DEFAULT_RANDOM_SEED, run_full_thesis_eval  # noqa: E402


DEFAULT_OUTPUT_PATH = REPO_ROOT / "docs" / "operations" / "thesis-eval-sample-20270102.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run M5 thesis 3-experiment reproducible offline evaluation suite."
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_RANDOM_SEED,
        help=f"Deterministic random seed (default: {DEFAULT_RANDOM_SEED})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help=f"Output JSON report path (default: {DEFAULT_OUTPUT_PATH})",
    )
    args = parser.parse_args(argv)

    report = run_full_thesis_eval(seed=args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )

    meta = report["metadata"]
    e1 = report["experiment_1"]
    e2 = report["experiment_2"]
    e3 = report["experiment_3"]
    print(
        f"[m5-thesis-eval] wrote {args.output} "
        f"(protocol={meta['protocol_version']}, seed={meta['random_seed']}, "
        f"sha256={meta['dataset_sha256'][:16]}...)"
    )
    print(
        f"  Exp1: cases={e1['num_cases']}, avg_carbon_reduction_kg={e1['avg_carbon_reduction_kg']}, "
        f"CSR={e1['csr']}, PDR={e1['pdr']}, NDR={e1['ndr']}, utility_gain={e1['profile_utility_gain']}"
    )
    print(
        f"  Exp2: RR={e2['rr']}, CAR={e2['car']}, CFR={e2['cfr']}, ITT_AR={e2['itt_ar']}, "
        f"quiet_violations={e2['quiet_hours_violation_count']}, "
        f"attrition_gap={e2['differential_attrition_gap']} (alert={e2['differential_attrition_alert']})"
    )
    print(
        f"  Exp3: verified={e3['verified_households']}/{e3['total_households']}, "
        f"verified_savings_kwh={e3['verified_savings_total_kwh']}, "
        f"VSCR_hh={e3['vscr_households']}, VSCR_energy={e3['vscr_energy']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
