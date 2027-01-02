"""B04: IPMVP / FEMP 5.0 Section 4.4 weather-normalized household energy baseline estimator.

Pure-Python read-only offline M&V estimator comparing:
1. Candidate weather-normalized OLS model: E_t = beta_0 * d_t + beta_h * HDD_t + beta_c * CDD_t + eps_t
2. Comparison baseline: same-period-last-year daily average (sly_daily_avg)

Key methodological invariants (docs/design/green-agent-research-20270102.md):
- Strict chronological train/holdout split with ZERO data leakage (base temperatures and
  regression coefficients are fitted ONLY on the training slice, evaluated on holdout).
- Explicit degradation gates:
  * Structural break (meter_swap, occupancy_change, pv_install, long_vacancy) -> cut comparison
  * < 12 baseline periods -> degrade to descriptive only
  * Missing HDD/CDD weather data -> degrade to descriptive daily average with explicit notice
- Honest uncertainty & negative savings:
  * net_saving_kwh = baseline_kwh - actual_kwh (negative savings preserved)
  * If saving_interval crosses zero ([low, high] with low <= 0 <= high), direction_certain=False
    and certain_saving_kwh=None (NEVER claim certain savings).
- Never claims professional IPMVP certification and never converts check-ins to metered kWh.
"""
from __future__ import annotations

from datetime import date, datetime
import math
from numbers import Real
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


MIN_BASELINE_PERIODS = 12
PROJECT_GATE_MIN_R2 = 0.75
PROJECT_GATE_MAX_CV_RMSE = 0.15

STRUCTURAL_BREAK_TYPES = frozenset({
    "meter_swap",
    "occupancy_change",
    "pv_install",
    "long_vacancy",
    "abrupt_load_shift",
    "ev_charger_install",
})

REASON_SHORT_SAMPLE = "SHORT_SAMPLE"
REASON_LOW_R2 = "LOW_R2"
REASON_HIGH_CV_RMSE = "HIGH_CV_RMSE"
REASON_ABRUPT_LOAD_SHIFT = "ABRUPT_LOAD_SHIFT"
REASON_MISSING_WEATHER = "MISSING_WEATHER"
REASON_UNCERTAIN_DIRECTION = "UNCERTAIN_DIRECTION"

MODEL_STATUS_FITTED = "fitted"
MODEL_STATUS_INSUFFICIENT_SAMPLES = "degraded_insufficient_samples"
MODEL_STATUS_MISSING_WEATHER = "degraded_missing_weather"
MODEL_STATUS_STRUCTURAL_BREAK = "degraded_structural_break"
MODEL_STATUS_POOR_FIT = "degraded_poor_fit"

PROJECT_FIT_GATE_NOTE = (
    "R² >= 0.75 且 CV-RMSE <= 15% 为本项目验收门禁（project fixture gate），"
    "不宣称其为唯一 IPMVP 硬标准。"
)

DEFAULT_CANDIDATE_BASE_TEMPS: Tuple[Tuple[float, float], ...] = (
    (15.0, 24.0),
    (18.0, 24.0),
    (18.0, 26.0),
    (20.0, 26.0),
    (16.0, 22.0),
)

IPMVP_DISCLAIMER = (
    "本分析借鉴 IPMVP 与美国能源部 FEMP 5.0 第 4.4 节全设施法，仅用于家庭电表离线参考，"
    "不宣称取得专业 IPMVP 认证；行为打卡不换算为计量节电量，也不以全户用电变化为单项行动背书。"
)

# Two-sided 95% Student-t critical values by degrees of freedom (1..30)
_T_CRIT_95: Dict[int, float] = {
    1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571,
    6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228,
    11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131,
    16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093, 20: 2.086,
    21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
    26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042,
}


def _t_critical_95(df: int) -> float:
    if df <= 0:
        return 12.706
    if df in _T_CRIT_95:
        return _T_CRIT_95[df]
    if df <= 60:
        return 2.000
    if df <= 120:
        return 1.980
    return 1.960


def _to_finite_float(value: Any, *, allow_negative: bool = False) -> Optional[float]:
    if value is None or isinstance(value, bool) or not isinstance(value, Real):
        return None
    num = float(value)
    if not math.isfinite(num):
        return None
    if not allow_negative and num < 0:
        return None
    return num


def _parse_iso_dt(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    norm = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        if "T" in norm or " " in norm:
            return datetime.fromisoformat(norm)
        d = date.fromisoformat(norm)
        return datetime(d.year, d.month, d.day)
    except ValueError:
        return None


def _get_field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _normalize_period(raw: Any, index: int) -> Optional[Dict[str, Any]]:
    start_raw = _get_field(raw, "start")
    end_raw = _get_field(raw, "end")
    start_dt = _parse_iso_dt(start_raw)
    end_dt = _parse_iso_dt(end_raw)

    days_raw = _get_field(raw, "days")
    days = _to_finite_float(days_raw, allow_negative=False)
    if days is None and start_dt is not None and end_dt is not None and end_dt > start_dt:
        days = (end_dt - start_dt).total_seconds() / 86400.0
    if days is None or days <= 0:
        return None

    scope = str(_get_field(raw, "measurement_scope", "grid_import") or "grid_import")
    allow_neg = scope == "net_meter"
    energy_kwh = _to_finite_float(_get_field(raw, "energy_kwh"), allow_negative=allow_neg)
    if energy_kwh is None:
        return None

    hdd = _to_finite_float(_get_field(raw, "hdd"), allow_negative=False)
    cdd = _to_finite_float(_get_field(raw, "cdd"), allow_negative=False)

    daily_temps_raw = _get_field(raw, "daily_temps")
    daily_temps: Optional[List[float]] = None
    if isinstance(daily_temps_raw, (list, tuple)) and len(daily_temps_raw) > 0:
        parsed_temps: List[float] = []
        valid_all = True
        for t in daily_temps_raw:
            tf = _to_finite_float(t, allow_negative=True)
            if tf is None:
                valid_all = False
                break
            parsed_temps.append(tf)
        if valid_all:
            daily_temps = parsed_temps

    read_type = str(_get_field(raw, "read_type", "actual") or "actual")
    month = start_dt.month if start_dt is not None else _get_field(raw, "month")
    sort_key = (start_dt.isoformat() if start_dt is not None else f"{index:08d}", index)

    return {
        "index": index,
        "start": start_raw,
        "end": end_raw,
        "month": month,
        "days": float(days),
        "energy_kwh": float(energy_kwh),
        "hdd": hdd,
        "cdd": cdd,
        "daily_temps": daily_temps,
        "read_type": read_type,
        "measurement_scope": scope,
        "sort_key": sort_key,
    }


def _extract_structural_breaks(
    structural_events: Optional[Sequence[Any]],
    all_periods: Sequence[Dict[str, Any]],
) -> List[str]:
    found: List[str] = []
    if structural_events:
        for ev in structural_events:
            if isinstance(ev, str):
                ev_type = ev.strip().lower()
            elif isinstance(ev, Mapping):
                ev_type = str(ev.get("type") or ev.get("event_type") or "").strip().lower()
            else:
                ev_type = str(getattr(ev, "type", "") or getattr(ev, "event_type", "")).strip().lower()
            if ev_type in STRUCTURAL_BREAK_TYPES and ev_type not in found:
                found.append(ev_type)
    for p in all_periods:
        if p.get("read_type") == "meter_replaced" and "meter_swap" not in found:
            found.append("meter_swap")
    return found


def _compute_degree_days(daily_temps: Sequence[float], t_heat: float, t_cool: float) -> Tuple[float, float]:
    hdd = sum(max(t_heat - t, 0.0) for t in daily_temps)
    cdd = sum(max(t - t_cool, 0.0) for t in daily_temps)
    return hdd, cdd


def _solve_linear_3x3(a: List[List[float]], b: List[float]) -> Optional[List[float]]:
    """Solve 3x3 linear system A x = b via Gaussian elimination with partial pivoting."""
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    n = 3
    for col in range(n):
        pivot_row = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot_row][col]) < 1e-15:
            return None
        if pivot_row != col:
            m[col], m[pivot_row] = m[pivot_row], m[col]
        pivot = m[col][col]
        for j in range(col, n + 1):
            m[col][j] /= pivot
        for r in range(n):
            if r != col:
                factor = m[r][col]
                for j in range(col, n + 1):
                    m[r][j] -= factor * m[col][j]
    return [m[i][n] for i in range(n)]


def _invert_3x3(a: List[List[float]]) -> Optional[List[List[float]]]:
    """Invert 3x3 matrix via Gauss-Jordan elimination with partial pivoting."""
    n = 3
    m = [a[i][:] + [1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for col in range(n):
        pivot_row = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot_row][col]) < 1e-15:
            return None
        if pivot_row != col:
            m[col], m[pivot_row] = m[pivot_row], m[col]
        pivot = m[col][col]
        for j in range(2 * n):
            m[col][j] /= pivot
        for r in range(n):
            if r != col:
                factor = m[r][col]
                for j in range(2 * n):
                    m[r][j] -= factor * m[col][j]
    return [m[i][n:] for i in range(n)]


def _fit_ols_3param(
    xs: Sequence[Tuple[float, float, float]],
    ys: Sequence[float],
    ridge_lambda: float = 1e-6,
) -> Tuple[Tuple[float, float, float], List[List[float]], float]:
    """Fit E_t = beta_0 * d_t + beta_h * HDD_t + beta_c * CDD_t via normal equations.

    Applies tiny ridge stabilization on the diagonal so collinear or zero-variance
    degree-day columns (e.g. mild climate with CDD=0) remain well-conditioned.
    """
    xtx = [[0.0, 0.0, 0.0] for _ in range(3)]
    xty = [0.0, 0.0, 0.0]
    for (x0, x1, x2), y in zip(xs, ys):
        row = (x0, x1, x2)
        for i in range(3):
            xty[i] += row[i] * y
            for j in range(3):
                xtx[i][j] += row[i] * row[j]

    # Try near-exact OLS first; escalate ridge slightly if near-singular
    coeffs: Optional[List[float]] = None
    inv_xtx: Optional[List[List[float]]] = None
    for lam in (ridge_lambda, 1e-4, 1e-2, 1.0):
        reg = [
            [xtx[i][j] + (lam if i == j else 0.0) for j in range(3)]
            for i in range(3)
        ]
        cand_coeffs = _solve_linear_3x3(reg, xty)
        cand_inv = _invert_3x3(reg)
        if cand_coeffs is not None and cand_inv is not None:
            coeffs = cand_coeffs
            inv_xtx = cand_inv
            break

    if coeffs is None or inv_xtx is None:
        # Degenerate fallback: pure daily average
        total_d = sum(x[0] for x in xs) or 1.0
        mean_daily = sum(ys) / total_d
        coeffs = [mean_daily, 0.0, 0.0]
        inv_xtx = [[1.0 / max(total_d, 1.0), 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]

    sse = 0.0
    for (x0, x1, x2), y in zip(xs, ys):
        pred = coeffs[0] * x0 + coeffs[1] * x1 + coeffs[2] * x2
        err = y - pred
        sse += err * err
    df = max(1, len(ys) - 3)
    s_e = math.sqrt(sse / df)
    return (coeffs[0], coeffs[1], coeffs[2]), inv_xtx, s_e


def _predict_one(coeffs: Tuple[float, float, float], x: Tuple[float, float, float]) -> float:
    return coeffs[0] * x[0] + coeffs[1] * x[1] + coeffs[2] * x[2]


def _quad_form(vec: Tuple[float, float, float], mat: List[List[float]]) -> float:
    val = 0.0
    for i in range(3):
        for j in range(3):
            val += vec[i] * mat[i][j] * vec[j]
    return max(0.0, val)


def _eval_predictions(
    actuals: Sequence[float],
    preds: Sequence[float],
    intervals: Optional[Sequence[Tuple[float, float]]] = None,
) -> Dict[str, Optional[float]]:
    n = len(actuals)
    if n == 0:
        return {
            "r2": None,
            "cv_rmse": None,
            "mae": None,
            "mean_signed_error": None,
            "prediction_interval_coverage": None,
        }
    errors = [a - p for a, p in zip(actuals, preds)]
    mae = sum(abs(e) for e in errors) / n
    mse_signed = sum(errors) / n
    rmse = math.sqrt(sum(e * e for e in errors) / n)
    mean_y = sum(actuals) / n
    cv_rmse: Optional[float] = None if abs(mean_y) < 1e-12 else rmse / abs(mean_y)

    ss_res = sum(e * e for e in errors)
    ss_tot = sum((a - mean_y) ** 2 for a in actuals)
    if ss_tot < 1e-12:
        r2: Optional[float] = 1.0 if ss_res < 1e-12 else 0.0
    else:
        r2 = 1.0 - (ss_res / ss_tot)

    coverage: Optional[float] = None
    if intervals is not None and len(intervals) == n:
        covered = sum(1 for a, (lo, hi) in zip(actuals, intervals) if lo <= a <= hi)
        coverage = covered / n

    return {
        "r2": round(r2, 6) if r2 is not None else None,
        "cv_rmse": round(cv_rmse, 6) if cv_rmse is not None else None,
        "mae": round(mae, 6),
        "mean_signed_error": round(mse_signed, 6),
        "prediction_interval_coverage": round(coverage, 6) if coverage is not None else None,
    }


def _compute_sly_daily_avg(
    baseline_periods: Sequence[Dict[str, Any]],
    target_periods: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    """Same-period-last-year daily average comparison baseline."""
    if not baseline_periods or not target_periods:
        return {
            "method": "sly_daily_avg",
            "baseline_kwh": None,
            "actual_kwh": None,
            "net_saving_kwh": None,
            "matched_same_month_ratio": 0.0,
            "predictions": [],
        }

    by_month: Dict[int, List[float]] = {}
    all_daily: List[float] = []
    for p in baseline_periods:
        daily = p["energy_kwh"] / p["days"]
        all_daily.append(daily)
        if p.get("month") is not None:
            by_month.setdefault(int(p["month"]), []).append(daily)

    overall_daily = sum(all_daily) / len(all_daily)
    preds: List[float] = []
    matched = 0
    for tp in target_periods:
        m = tp.get("month")
        if m is not None and int(m) in by_month:
            rate = sum(by_month[int(m)]) / len(by_month[int(m)])
            matched += 1
        else:
            rate = overall_daily
        preds.append(rate * tp["days"])

    baseline_kwh = sum(preds)
    actual_kwh = sum(tp["energy_kwh"] for tp in target_periods)
    net_saving_kwh = baseline_kwh - actual_kwh
    return {
        "method": "sly_daily_avg",
        "baseline_kwh": round(baseline_kwh, 4),
        "actual_kwh": round(actual_kwh, 4),
        "net_saving_kwh": round(net_saving_kwh, 4),
        "matched_same_month_ratio": round(matched / len(target_periods), 4),
        "predictions": [round(v, 4) for v in preds],
    }


def _select_base_temps_on_train(
    train_periods: Sequence[Dict[str, Any]],
    candidate_base_temps: Sequence[Tuple[float, float]],
    ridge_lambda: float,
) -> Tuple[float, float]:
    """Select (t_heat, t_cool) strictly on training slice only (zero holdout leakage)."""
    best_pair = candidate_base_temps[0]
    best_sse = float("inf")
    ys = [p["energy_kwh"] for p in train_periods]

    for t_heat, t_cool in candidate_base_temps:
        xs: List[Tuple[float, float, float]] = []
        for p in train_periods:
            hdd, cdd = _compute_degree_days(p["daily_temps"], t_heat, t_cool)
            xs.append((p["days"], hdd, cdd))
        coeffs, _, _ = _fit_ols_3param(xs, ys, ridge_lambda=ridge_lambda)
        sse = sum((y - _predict_one(coeffs, x)) ** 2 for x, y in zip(xs, ys))
        if sse < best_sse:
            best_sse = sse
            best_pair = (t_heat, t_cool)
    return best_pair


def energy_baseline_estimator(
    baseline_periods: Sequence[Any],
    reporting_periods: Sequence[Any],
    *,
    structural_events: Optional[Sequence[Any]] = None,
    holdout_count: int = 3,
    candidate_base_temps: Optional[Sequence[Tuple[float, float]]] = None,
    ridge_lambda: float = 1e-6,
    meter_error_pct: Optional[float] = None,
    min_r2: float = PROJECT_GATE_MIN_R2,
    max_cv_rmse: float = PROJECT_GATE_MAX_CV_RMSE,
    fit_metrics_override: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Estimate weather-normalized household baseline savings with strict M&V gates.

    Parameters
    ----------
    baseline_periods : sequence of dict or BillPeriod-like objects
        Pre-intervention billing periods (>= 12 required for fitted model).
    reporting_periods : sequence of dict or BillPeriod-like objects
        Post-intervention reporting periods to evaluate against baseline.
    structural_events : optional sequence of str or dict
        Structural break events (meter_swap, occupancy_change, pv_install, long_vacancy).
    holdout_count : int, default 3
        Number of latest baseline periods held out strictly for out-of-sample validation.
    candidate_base_temps : optional sequence of (t_heat, t_cool)
        Candidate heating/cooling balance-point temperatures when daily_temps are supplied.
    ridge_lambda : float, default 1e-6
        Small ridge stabilizer for 3x3 normal equations.
    meter_error_pct : optional float
        Optional meter accuracy fraction (e.g. 0.02 for 2%), reported separately.
    """
    if isinstance(holdout_count, bool) or not isinstance(holdout_count, int) or holdout_count < 1:
        raise ValueError("holdout_count must be a positive integer >= 1")

    raw_base_count = len(baseline_periods)
    raw_rep_count = len(reporting_periods)

    norm_base_unsorted = [
        p for idx, raw in enumerate(baseline_periods)
        if (p := _normalize_period(raw, idx)) is not None
    ]
    norm_rep_unsorted = [
        p for idx, raw in enumerate(reporting_periods)
        if (p := _normalize_period(raw, idx)) is not None
    ]

    # Strict chronological ordering
    norm_base = sorted(norm_base_unsorted, key=lambda p: p["sort_key"])
    norm_rep = sorted(norm_rep_unsorted, key=lambda p: p["sort_key"])

    total_raw = raw_base_count + raw_rep_count
    total_valid = len(norm_base) + len(norm_rep)
    evaluable_ratio = round(total_valid / total_raw, 6) if total_raw > 0 else 0.0

    actual_kwh: Optional[float] = (
        round(sum(p["energy_kwh"] for p in norm_rep), 4) if norm_rep else None
    )
    sly_report = _compute_sly_daily_avg(norm_base, norm_rep)

    meter_uncertainty_kwh: Optional[float] = None
    if meter_error_pct is not None and actual_kwh is not None:
        m_err = _to_finite_float(meter_error_pct, allow_negative=False)
        if m_err is not None:
            meter_uncertainty_kwh = round(abs(actual_kwh) * m_err, 4)

    def _degraded_result(
        status: str,
        reasons: List[str],
        note: str,
        *,
        fallback_baseline_kwh: Optional[float] = None,
        fallback_net_saving_kwh: Optional[float] = None,
        fallback_method: Optional[str] = None,
        fit_calls: int = 0,
        r2: Optional[float] = None,
        cv_rmse: Optional[float] = None,
        mae: Optional[float] = None,
        mean_signed_error: Optional[float] = None,
        prediction_interval_coverage: Optional[float] = None,
        train_count: int = 0,
        holdout_used: int = 0,
        coefficients: Optional[Dict[str, float]] = None,
        selected_base_temps: Optional[Dict[str, float]] = None,
        holdout_sly_metrics: Optional[Dict[str, Any]] = None,
        train_metrics: Optional[Dict[str, Any]] = None,
        holdout_metrics: Optional[Dict[str, Any]] = None,
        saving_interval: Optional[List[float]] = None,
        baseline_interval: Optional[List[float]] = None,
        reason_codes: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        codes = list(reason_codes or [])
        return {
            "status": "unverified",
            "model_status": status,
            "status_code": "DEGRADED",
            "degraded": True,
            "reason_code": codes[0] if codes else None,
            "reason_codes": codes,
            "fit_calls": fit_calls,
            "baseline_kwh": fallback_baseline_kwh,
            "actual_kwh": actual_kwh,
            "net_saving_kwh": fallback_net_saving_kwh,
            "verified_savings_kwh": None,
            "saving_interval": saving_interval,
            "baseline_interval": baseline_interval,
            "certain_saving_kwh": None,
            "direction_certain": False,
            "direction": "uncertain",
            "r2": r2,
            "cv_rmse": cv_rmse,
            "mae": mae,
            "mean_signed_error": mean_signed_error,
            "prediction_interval_coverage": prediction_interval_coverage,
            "sample_count": len(norm_base),
            "reporting_count": len(norm_rep),
            "train_count": train_count,
            "holdout_count": holdout_used,
            "evaluable_ratio": evaluable_ratio,
            "coefficients": coefficients,
            "selected_base_temps": selected_base_temps,
            "sly_daily_avg": sly_report,
            "holdout_sly_metrics": holdout_sly_metrics,
            "train_metrics": train_metrics,
            "holdout_metrics": holdout_metrics,
            "fallback_method": fallback_method,
            "meter_uncertainty_kwh": meter_uncertainty_kwh,
            "degradation_reasons": reasons,
            "fit_gate_note": PROJECT_FIT_GATE_NOTE,
            "note": note,
            "disclaimer": IPMVP_DISCLAIMER,
            "ipmvp_certified": False,
            "checkin_to_kwh_conversion": False,
        }

    # Gate 1: Structural break cuts comparison immediately
    breaks = _extract_structural_breaks(structural_events, norm_base + norm_rep)
    if breaks:
        return _degraded_result(
            MODEL_STATUS_STRUCTURAL_BREAK,
            [f"structural_break:{b}" for b in breaks],
            f"检测到重大结构变化（{', '.join(breaks)}），已切断跨期基线比较，需在变化后重新建立独立基线。",
            reason_codes=[REASON_ABRUPT_LOAD_SHIFT],
        )

    # Gate 2: Minimum 12 baseline periods (FEMP 5.0 section 4.4)
    if len(norm_base) < MIN_BASELINE_PERIODS:
        return _degraded_result(
            MODEL_STATUS_INSUFFICIENT_SAMPLES,
            ["insufficient_baseline_periods"],
            (
                f"干预前有效账期仅 {len(norm_base)} 条（少于 FEMP 5.0 建议的至少 {MIN_BASELINE_PERIODS} 期），"
                "降级为描述性统计，不输出确定节电量。"
            ),
            reason_codes=[REASON_SHORT_SAMPLE],
        )

    # Gate 3: Check weather availability (either precomputed HDD/CDD or daily_temps on all periods)
    all_have_daily_temps = all(p["daily_temps"] is not None for p in norm_base) and all(
        p["daily_temps"] is not None for p in norm_rep
    )
    all_have_hdd_cdd = all(
        p["hdd"] is not None and p["cdd"] is not None for p in norm_base
    ) and all(
        p["hdd"] is not None and p["cdd"] is not None for p in norm_rep
    )

    if not all_have_hdd_cdd and not all_have_daily_temps:
        return _degraded_result(
            MODEL_STATUS_MISSING_WEATHER,
            ["missing_hdd_cdd_weather_data"],
            "缺少采暖/制冷度日（HDD/CDD）气象数据，无法拟合气象校正基线，已降级为同期日均描述参考，不输出确定节电量。",
            fallback_baseline_kwh=sly_report["baseline_kwh"],
            fallback_net_saving_kwh=sly_report["net_saving_kwh"],
            fallback_method="sly_daily_avg",
            reason_codes=[REASON_MISSING_WEATHER],
        )

    # Strict chronological train / holdout split (zero leakage)
    effective_holdout = min(holdout_count, max(1, len(norm_base) - 6))
    split_idx = len(norm_base) - effective_holdout
    train_periods = norm_base[:split_idx]
    holdout_periods = norm_base[split_idx:]

    # Base temperature selection ONLY on training slice if daily_temps are used
    selected_base_temps: Optional[Dict[str, float]] = None
    if not all_have_hdd_cdd and all_have_daily_temps:
        candidates = tuple(candidate_base_temps or DEFAULT_CANDIDATE_BASE_TEMPS)
        t_heat, t_cool = _select_base_temps_on_train(train_periods, candidates, ridge_lambda)
        selected_base_temps = {"t_heat": t_heat, "t_cool": t_cool}

        def _features_of(p: Dict[str, Any]) -> Tuple[float, float, float]:
            hdd, cdd = _compute_degree_days(p["daily_temps"], t_heat, t_cool)
            return (p["days"], hdd, cdd)
    else:
        def _features_of(p: Dict[str, Any]) -> Tuple[float, float, float]:
            return (p["days"], float(p["hdd"]), float(p["cdd"]))

    train_xs = [_features_of(p) for p in train_periods]
    train_ys = [p["energy_kwh"] for p in train_periods]
    holdout_xs = [_features_of(p) for p in holdout_periods]
    holdout_ys = [p["energy_kwh"] for p in holdout_periods]

    # Fit OLS strictly on training slice
    fit_calls = 1
    coeffs, inv_xtx, s_e = _fit_ols_3param(train_xs, train_ys, ridge_lambda=ridge_lambda)
    df = max(1, len(train_ys) - 3)
    t_crit = _t_critical_95(df)

    # Evaluate on training slice
    train_preds = [_predict_one(coeffs, x) for x in train_xs]
    train_metrics = _eval_predictions(train_ys, train_preds)

    # Evaluate on chronological holdout slice (out-of-sample, zero leakage)
    holdout_preds: List[float] = []
    holdout_intervals: List[Tuple[float, float]] = []
    for x in holdout_xs:
        pred = _predict_one(coeffs, x)
        se_i = s_e * math.sqrt(1.0 + _quad_form(x, inv_xtx))
        hw_i = t_crit * se_i
        holdout_preds.append(pred)
        holdout_intervals.append((pred - hw_i, pred + hw_i))
    holdout_metrics = _eval_predictions(holdout_ys, holdout_preds, intervals=holdout_intervals)

    # Comparison baseline (sly_daily_avg) evaluated on the exact same holdout slice
    holdout_sly = _compute_sly_daily_avg(train_periods, holdout_periods)
    holdout_sly_metrics = _eval_predictions(holdout_ys, holdout_sly["predictions"])

    # Allow deterministic test injection of fit metrics (CE-9.3 boundary fixtures)
    eval_r2 = holdout_metrics["r2"]
    eval_cv_rmse = holdout_metrics["cv_rmse"]
    if fit_metrics_override is not None:
        if "r2" in fit_metrics_override:
            eval_r2 = float(fit_metrics_override["r2"])
        if "cv_rmse" in fit_metrics_override:
            eval_cv_rmse = float(fit_metrics_override["cv_rmse"])

    coeffs_dict = {
        "beta_0_daily": round(coeffs[0], 6),
        "beta_h_hdd": round(coeffs[1], 6),
        "beta_c_cdd": round(coeffs[2], 6),
    }

    # Gate 4 (CE-9.3 project fixture gate): R^2 >= 0.75 AND CV-RMSE <= 15%
    fit_failures: List[str] = []
    fit_reason_codes: List[str] = []
    if eval_r2 is None or eval_r2 < min_r2:
        fit_failures.append(f"r2_below_threshold:{eval_r2}<{min_r2}")
        fit_reason_codes.append(REASON_LOW_R2)
    if eval_cv_rmse is None or eval_cv_rmse > max_cv_rmse:
        fit_failures.append(f"cv_rmse_above_threshold:{eval_cv_rmse}>{max_cv_rmse}")
        fit_reason_codes.append(REASON_HIGH_CV_RMSE)

    if fit_failures:
        return _degraded_result(
            MODEL_STATUS_POOR_FIT,
            fit_failures,
            (
                f"模型拟合未通过项目验收门禁（R²={eval_r2}, CV-RMSE={eval_cv_rmse}，"
                f"门禁要求 R²>={min_r2} 且 CV-RMSE<={max_cv_rmse}），已降级为 DEGRADED，不输出核实节电量。"
            ),
            fit_calls=fit_calls,
            r2=eval_r2,
            cv_rmse=eval_cv_rmse,
            mae=holdout_metrics["mae"],
            mean_signed_error=holdout_metrics["mean_signed_error"],
            prediction_interval_coverage=holdout_metrics["prediction_interval_coverage"],
            train_count=len(train_periods),
            holdout_used=len(holdout_periods),
            coefficients=coeffs_dict,
            selected_base_temps=selected_base_temps,
            holdout_sly_metrics=holdout_sly_metrics,
            train_metrics=train_metrics,
            holdout_metrics=holdout_metrics,
            reason_codes=fit_reason_codes,
        )

    # Reporting period baseline projection & uncertainty interval
    if norm_rep:
        rep_xs = [_features_of(p) for p in norm_rep]
        rep_preds = [_predict_one(coeffs, x) for x in rep_xs]
        baseline_kwh = sum(rep_preds)
        actual_sum = sum(p["energy_kwh"] for p in norm_rep)
        net_saving_kwh = baseline_kwh - actual_sum

        x_sum = (
            sum(x[0] for x in rep_xs),
            sum(x[1] for x in rep_xs),
            sum(x[2] for x in rep_xs),
        )
        m = len(rep_xs)
        se_total = s_e * math.sqrt(m + _quad_form(x_sum, inv_xtx))
        hw_total = t_crit * se_total

        baseline_interval = [round(baseline_kwh - hw_total, 4), round(baseline_kwh + hw_total, 4)]
        sav_low = net_saving_kwh - hw_total
        sav_high = net_saving_kwh + hw_total
        saving_interval: Optional[List[float]] = [round(sav_low, 4), round(sav_high, 4)]

        # Strict zero-crossing uncertainty gate
        if sav_low <= 0.0 <= sav_high:
            direction_certain = False
            direction = "uncertain"
            certain_saving_kwh: Optional[float] = None
            verified_savings_kwh: Optional[float] = None
        elif sav_low > 0.0:
            direction_certain = True
            direction = "saving"
            certain_saving_kwh = round(sav_low, 4)
            verified_savings_kwh = round(net_saving_kwh, 4)
        else:
            direction_certain = True
            direction = "increase"
            certain_saving_kwh = None
            verified_savings_kwh = None

        baseline_kwh_out: Optional[float] = round(baseline_kwh, 4)
        net_saving_kwh_out: Optional[float] = round(net_saving_kwh, 4)
    else:
        baseline_kwh_out = None
        net_saving_kwh_out = None
        baseline_interval = None
        saving_interval = None
        direction_certain = False
        direction = "uncertain"
        certain_saving_kwh = None
        verified_savings_kwh = None

    note = (
        "预测区间跨越 0，当前无法判断节电方向（不报确定节省）。"
        if (saving_interval is not None and not direction_certain)
        else (
            "实测用电高于气象校正基线，净节电量为负（已诚实保留负值）。"
            if (net_saving_kwh_out is not None and net_saving_kwh_out < 0)
            else "已完成基于训练集拟合与时间留出验证的气象校正基线估算。"
        )
    )

    # Gate 5: Abrupt unmodeled load shift detection in reporting slice (e.g. sudden EV / long vacancy)
    if norm_rep and baseline_kwh > 0:
        load_ratio = actual_sum / baseline_kwh
        if load_ratio >= 2.5 or load_ratio <= 0.25:
            return _degraded_result(
                MODEL_STATUS_STRUCTURAL_BREAK,
                [f"abrupt_load_shift:ratio={round(load_ratio, 4)}"],
                (
                    f"报告期实测用电与气象校正基线偏离过大（比值 {load_ratio:.2f}），"
                    "疑似存在未申报的突变负荷或长期空置，标记为未核验（unverified），不输出核实节电量。"
                ),
                fit_calls=fit_calls,
                r2=eval_r2,
                cv_rmse=eval_cv_rmse,
                mae=holdout_metrics["mae"],
                mean_signed_error=holdout_metrics["mean_signed_error"],
                prediction_interval_coverage=holdout_metrics["prediction_interval_coverage"],
                train_count=len(train_periods),
                holdout_used=len(holdout_periods),
                coefficients=coeffs_dict,
                selected_base_temps=selected_base_temps,
                holdout_sly_metrics=holdout_sly_metrics,
                train_metrics=train_metrics,
                holdout_metrics=holdout_metrics,
                reason_codes=[REASON_ABRUPT_LOAD_SHIFT],
            )

    fitted_status = "verified" if verified_savings_kwh is not None else "unverified"
    fitted_reason_codes = (
        [REASON_UNCERTAIN_DIRECTION]
        if (saving_interval is not None and not direction_certain)
        else []
    )
    return {
        "status": fitted_status,
        "model_status": MODEL_STATUS_FITTED,
        "status_code": "FITTED",
        "degraded": False,
        "reason_code": fitted_reason_codes[0] if fitted_reason_codes else None,
        "reason_codes": fitted_reason_codes,
        "fit_calls": fit_calls,
        "baseline_kwh": baseline_kwh_out,
        "actual_kwh": actual_kwh,
        "net_saving_kwh": net_saving_kwh_out,
        "verified_savings_kwh": verified_savings_kwh,
        "saving_interval": saving_interval,
        "baseline_interval": baseline_interval,
        "certain_saving_kwh": certain_saving_kwh,
        "direction_certain": direction_certain,
        "direction": direction,
        "r2": eval_r2,
        "cv_rmse": eval_cv_rmse,
        "mae": holdout_metrics["mae"],
        "mean_signed_error": holdout_metrics["mean_signed_error"],
        "prediction_interval_coverage": holdout_metrics["prediction_interval_coverage"],
        "sample_count": len(norm_base),
        "reporting_count": len(norm_rep),
        "train_count": len(train_periods),
        "holdout_count": len(holdout_periods),
        "evaluable_ratio": evaluable_ratio,
        "coefficients": coeffs_dict,
        "selected_base_temps": selected_base_temps,
        "sly_daily_avg": sly_report,
        "holdout_sly_metrics": holdout_sly_metrics,
        "train_metrics": train_metrics,
        "holdout_metrics": holdout_metrics,
        "fallback_method": None,
        "meter_uncertainty_kwh": meter_uncertainty_kwh,
        "degradation_reasons": [],
        "fit_gate_note": PROJECT_FIT_GATE_NOTE,
        "note": note,
        "disclaimer": IPMVP_DISCLAIMER,
        "ipmvp_certified": False,
        "checkin_to_kwh_conversion": False,
    }
