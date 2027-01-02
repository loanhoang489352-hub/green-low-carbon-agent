"""M4 Appliance Lifecycle Cost (LCC) & PV/TOU Surplus Scheduler (G01).

Implements:
- ``appliance_lifecycle_cost(...)``:
  * NIST HB 135 LCC formula:
    ``LCC = sum_t (purchase + repair + operation + disposal - recycle - salvage)_t / (1 + r)^t``
    comparing ``continue_use``, ``repair``, and ``replace`` while excluding sunk purchase
    costs and preventing salvage/recycle double-counting.
  * Embodied carbon payback guard: computes ``annual_carbon_saving_kg``,
    ``carbon_payback_years``, and ``net_lifecycle_carbon_delta_kg``. If
    ``carbon_payback_years > lifetime_years`` OR ``net_lifecycle_carbon_delta_kg >= 0``,
    sets ``recommend_replace_as_greener = False`` with an explicit warning.
- ``pv_tou_scheduler(...)``:
  * Schedules up to 4 controllable loads (EV / washer / water heater) over hourly slots
    with PV surplus ``S = max(gen - base_load, 0)`` and exact incremental cost
    ``max(D - S, 0) * buy_price + min(D, S) * feed_in_price`` across combined demand ``D``,
    guaranteeing each unit of PV surplus is allocated AT MOST ONCE.
  * Strict validation of ``max_power_kw`` and per-device ``departure_hour`` (returns
    ``feasible=False`` with explicit violation reasons if impossible); disabling PV surplus
    falls back cleanly to pure TOU scheduling.
"""
from __future__ import annotations

from collections import deque
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple


DEFAULT_GRID_FACTOR_KG_PER_KWH = 0.5089  # 2024 China national consumption electricity factor
MAX_CONTROLLABLE_DEVICES = 4
_EPS = 1e-9


def _finite(value: Any, name: str, *, allow_negative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    f = float(value)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite")
    if not allow_negative and f < 0:
        raise ValueError(f"{name} must be >= 0")
    return f


def _discounted_option_lcc(
    *,
    years: int,
    discount_rate: float,
    electricity_price_cny_per_kwh: float,
    annual_kwh: float,
    initial_purchase_cny: float = 0.0,
    initial_repair_cny: float = 0.0,
    annual_maintenance_cny: float = 0.0,
    initial_disposal_cny: float = 0.0,
    initial_recycle_cny: float = 0.0,
    end_disposal_cny: float = 0.0,
    end_salvage_cny: float = 0.0,
    end_recycle_cny: float = 0.0,
    salvage_includes_recycle: bool = True,
    service_life_years: Optional[int] = None,
    mid_horizon_replacement_cny: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute NIST HB 135 present-value LCC for a single option over ``years``."""
    warnings: List[str] = []
    # Guard against double-counting terminal salvage and terminal recycle revenue
    effective_end_recycle = 0.0
    if end_recycle_cny > 0:
        if salvage_includes_recycle and end_salvage_cny > 0:
            warnings.append("terminal_recycle_not_double_counted_with_salvage")
            effective_end_recycle = 0.0
        else:
            effective_end_recycle = end_recycle_cny

    # t = 0 cash flows (sunk purchase cost is intentionally excluded)
    t0_cashflow = (
        initial_purchase_cny
        + initial_repair_cny
        + initial_disposal_cny
        - initial_recycle_cny
    )
    pv_total = t0_cashflow
    pv_operation = 0.0
    pv_maintenance = 0.0
    pv_replacement = 0.0

    for t in range(1, years + 1):
        df = (1.0 + discount_rate) ** t
        op_t = annual_kwh * electricity_price_cny_per_kwh
        maint_t = annual_maintenance_cny
        rep_t = 0.0
        if (
            service_life_years is not None
            and service_life_years > 0
            and t < years
            and t % service_life_years == 0
        ):
            rep_t = (
                mid_horizon_replacement_cny
                if mid_horizon_replacement_cny is not None
                else initial_purchase_cny
            )
        end_t = 0.0
        if t == years:
            end_t = end_disposal_cny - effective_end_recycle - end_salvage_cny

        pv_operation += op_t / df
        pv_maintenance += maint_t / df
        pv_replacement += rep_t / df
        pv_total += (op_t + maint_t + rep_t + end_t) / df

    return {
        "lcc_cny": round(pv_total, 4),
        "initial_cost_cny": round(t0_cashflow, 4),
        "pv_operation_cny": round(pv_operation, 4),
        "pv_maintenance_cny": round(pv_maintenance, 4),
        "pv_mid_replacement_cny": round(pv_replacement, 4),
        "total_operating_kwh": round(annual_kwh * years, 4),
        "warnings": warnings,
    }


def appliance_lifecycle_cost(
    *,
    years: int,
    electricity_price_cny_per_kwh: float,
    repair_cost_cny: float,
    repair_annual_kwh: float,
    replace_purchase_cost_cny: float,
    replace_annual_kwh: float,
    discount_rate: float = 0.0,
    continue_use_annual_kwh: Optional[float] = None,
    continue_use_annual_maintenance_cny: float = 0.0,
    repair_annual_maintenance_cny: float = 0.0,
    replace_annual_maintenance_cny: float = 0.0,
    repair_salvage_cny: float = 0.0,
    replace_salvage_cny: float = 0.0,
    continue_use_salvage_cny: float = 0.0,
    replace_old_unit_disposal_cny: float = 0.0,
    replace_old_unit_recycle_cny: float = 0.0,
    end_disposal_cny: float = 0.0,
    end_recycle_cny: float = 0.0,
    salvage_includes_recycle: bool = True,
    sunk_purchase_cost_cny: float = 0.0,
    embodied_carbon_kg: Optional[float] = None,
    annual_operational_carbon_saving_kg: Optional[float] = None,
    grid_factor_kg_per_kwh: float = DEFAULT_GRID_FACTOR_KG_PER_KWH,
    lifetime_years: Optional[float] = None,
    subsidy_cny: float = 0.0,
    purchase_year: Optional[int] = None,
    appliance_category: Optional[str] = None,
    verified_local_subsidy: bool = False,
) -> Dict[str, Any]:
    """Compare ``continue_use``, ``repair``, and ``replace`` via NIST HB 135 LCC & carbon payback guard."""
    if isinstance(years, bool) or not isinstance(years, int) or years <= 0:
        raise ValueError("years must be a positive integer")
    price = _finite(electricity_price_cny_per_kwh, "electricity_price_cny_per_kwh")
    r = _finite(discount_rate, "discount_rate")
    rep_cost = _finite(repair_cost_cny, "repair_cost_cny")
    rep_kwh = _finite(repair_annual_kwh, "repair_annual_kwh")
    new_cost = _finite(replace_purchase_cost_cny, "replace_purchase_cost_cny")
    new_kwh = _finite(replace_annual_kwh, "replace_annual_kwh")
    grid_factor = _finite(grid_factor_kg_per_kwh, "grid_factor_kg_per_kwh")
    sunk_cost = _finite(sunk_purchase_cost_cny, "sunk_purchase_cost_cny")
    raw_subsidy = _finite(subsidy_cny, "subsidy_cny")

    subsidy_warnings: List[str] = []
    if purchase_year is not None and not isinstance(purchase_year, bool) and int(purchase_year) >= 2027 and not verified_local_subsidy:
        effective_subsidy = 0.0
        subsidy_warnings.append("NATIONAL_SUBSIDY_EXPIRED_CHECK_LOCAL")
    else:
        effective_subsidy = raw_subsidy
    effective_new_cost = max(0.0, new_cost - effective_subsidy)

    effective_lifetime = float(lifetime_years) if lifetime_years is not None else float(years)
    if not math.isfinite(effective_lifetime) or effective_lifetime <= 0:
        raise ValueError("lifetime_years must be positive and finite")

    repair_res = _discounted_option_lcc(
        years=years,
        discount_rate=r,
        electricity_price_cny_per_kwh=price,
        annual_kwh=rep_kwh,
        initial_repair_cny=rep_cost,
        annual_maintenance_cny=_finite(repair_annual_maintenance_cny, "repair_annual_maintenance_cny"),
        end_disposal_cny=_finite(end_disposal_cny, "end_disposal_cny"),
        end_salvage_cny=_finite(repair_salvage_cny, "repair_salvage_cny"),
        end_recycle_cny=_finite(end_recycle_cny, "end_recycle_cny"),
        salvage_includes_recycle=salvage_includes_recycle,
    )

    replace_res = _discounted_option_lcc(
        years=years,
        discount_rate=r,
        electricity_price_cny_per_kwh=price,
        annual_kwh=new_kwh,
        initial_purchase_cny=effective_new_cost,
        annual_maintenance_cny=_finite(replace_annual_maintenance_cny, "replace_annual_maintenance_cny"),
        initial_disposal_cny=_finite(replace_old_unit_disposal_cny, "replace_old_unit_disposal_cny"),
        initial_recycle_cny=_finite(replace_old_unit_recycle_cny, "replace_old_unit_recycle_cny"),
        end_disposal_cny=_finite(end_disposal_cny, "end_disposal_cny"),
        end_salvage_cny=_finite(replace_salvage_cny, "replace_salvage_cny"),
        end_recycle_cny=_finite(end_recycle_cny, "end_recycle_cny"),
        salvage_includes_recycle=salvage_includes_recycle,
    )

    continue_res: Optional[Dict[str, Any]] = None
    if continue_use_annual_kwh is not None:
        cont_kwh = _finite(continue_use_annual_kwh, "continue_use_annual_kwh")
        continue_res = _discounted_option_lcc(
            years=years,
            discount_rate=r,
            electricity_price_cny_per_kwh=price,
            annual_kwh=cont_kwh,
            annual_maintenance_cny=_finite(continue_use_annual_maintenance_cny, "continue_use_annual_maintenance_cny"),
            end_disposal_cny=_finite(end_disposal_cny, "end_disposal_cny"),
            end_salvage_cny=_finite(continue_use_salvage_cny, "continue_use_salvage_cny"),
            end_recycle_cny=_finite(end_recycle_cny, "end_recycle_cny"),
            salvage_includes_recycle=salvage_includes_recycle,
        )

    options: Dict[str, Dict[str, Any]] = {
        "repair": repair_res,
        "replace": replace_res,
    }
    if continue_res is not None:
        options["continue_use"] = continue_res

    lowest_cost_option = min(options.items(), key=lambda kv: kv[1]["lcc_cny"])[0]
    operating_kwh_saved = round((rep_kwh - new_kwh) * years, 4)
    cost_delta_cny = round(replace_res["lcc_cny"] - repair_res["lcc_cny"], 4)

    warnings: List[str] = list(subsidy_warnings)
    for opt in options.values():
        for w in opt["warnings"]:
            if w not in warnings:
                warnings.append(w)

    if sunk_cost > 0:
        warnings.append("sunk_purchase_cost_excluded_per_nist_lcc")

    # Embodied carbon payback guard
    annual_kwh_saved = rep_kwh - new_kwh
    if annual_operational_carbon_saving_kg is not None:
        annual_carbon_saving_kg = round(
            _finite(annual_operational_carbon_saving_kg, "annual_operational_carbon_saving_kg", allow_negative=True),
            6,
        )
    else:
        annual_carbon_saving_kg = round(annual_kwh_saved * grid_factor, 6)
    carbon_payback_years: Optional[float]
    net_lifecycle_carbon_delta_kg: Optional[float]
    recommend_replace_as_greener: bool
    carbon_scope: str

    if embodied_carbon_kg is None:
        carbon_payback_years = None
        net_lifecycle_carbon_delta_kg = None
        recommend_replace_as_greener = False
        carbon_scope = "operational_only"
        warnings.append("missing_embodied_carbon_data_operational_difference_only")
    else:
        emb = _finite(embodied_carbon_kg, "embodied_carbon_kg")
        carbon_scope = "lifecycle_with_embodied_carbon"
        if annual_carbon_saving_kg > 0:
            carbon_payback_years = round(emb / annual_carbon_saving_kg, 4)
        else:
            carbon_payback_years = float("inf")
        net_lifecycle_carbon_delta_kg = round(emb - annual_carbon_saving_kg * years, 6)

        if carbon_payback_years > effective_lifetime or net_lifecycle_carbon_delta_kg >= 0:
            recommend_replace_as_greener = False
            warnings.append(
                "embodied_carbon_payback_exceeds_lifetime_or_no_net_carbon_reduction"
            )
        else:
            recommend_replace_as_greener = True

    return {
        "years": years,
        "discount_rate": r,
        "electricity_price_cny_per_kwh": price,
        "excluded_sunk_cost_cny": sunk_cost,
        "subsidy_cny": round(effective_subsidy, 4),
        "applied_subsidy_cny": round(effective_subsidy, 4),
        "purchase_year": purchase_year,
        "appliance_category": appliance_category,
        "repair_lcc": repair_res["lcc_cny"],
        "replace_lcc": replace_res["lcc_cny"],
        "continue_use_lcc": None if continue_res is None else continue_res["lcc_cny"],
        "options": options,
        "lowest_cost_option": lowest_cost_option,
        "operating_kwh_saved": operating_kwh_saved,
        "cost_delta_cny": cost_delta_cny,
        "grid_factor_kg_per_kwh": grid_factor,
        "embodied_carbon_kg": embodied_carbon_kg,
        "annual_carbon_saving_kg": annual_carbon_saving_kg,
        "carbon_payback_years": carbon_payback_years,
        "net_lifecycle_carbon_delta_kg": net_lifecycle_carbon_delta_kg,
        "recommend_replace_as_greener": recommend_replace_as_greener,
        "carbon_scope": carbon_scope,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# G01: PV / TOU Surplus Scheduler (with Multi-Valley & Tiered Marginal Tariff)
# ---------------------------------------------------------------------------

def _hour_in_window(hour: int, start: int, end: int) -> bool:
    h = hour % 24
    s = start % 24
    e = end % 24
    if s == e:
        return True
    if s < e:
        return s <= h < e
    return h >= s or h < e


def build_tou_hourly_prices(
    *,
    flat_price: float,
    valley_price: float,
    peak_price: Optional[float] = None,
    valley_windows: Sequence[Tuple[int, int]] = ((22, 6),),
    peak_windows: Sequence[Tuple[int, int]] = (),
    horizon: int = 24,
) -> List[float]:
    """Build hourly TOU tariff vector supporting multiple valley windows (e.g. night 22-06 + midday PV 11-14)."""
    if isinstance(horizon, bool) or not isinstance(horizon, int) or horizon <= 0:
        raise ValueError("horizon must be a positive integer")
    flat = _finite(flat_price, "flat_price", allow_negative=True)
    valley = _finite(valley_price, "valley_price", allow_negative=True)
    peak = _finite(peak_price, "peak_price", allow_negative=True) if peak_price is not None else flat
    prices: List[float] = []
    for h in range(horizon):
        if any(_hour_in_window(h, int(s), int(e)) for s, e in valley_windows):
            prices.append(valley)
        elif any(_hour_in_window(h, int(s), int(e)) for s, e in peak_windows):
            prices.append(peak)
        else:
            prices.append(flat)
    return prices


def tiered_marginal_adder(
    cumulative_kwh: float,
    tier_adders: Sequence[Tuple[float, float]],
) -> float:
    """Return residential tiered marginal electricity price adder (CNY/kWh) at ``cumulative_kwh``."""
    cum = _finite(cumulative_kwh, "cumulative_kwh")
    if not tier_adders:
        return 0.0
    ordered = sorted(
        ((_finite(th, "tier_threshold"), _finite(add, "tier_adder", allow_negative=True)) for th, add in tier_adders),
        key=lambda x: x[0],
    )
    adder = ordered[0][1]
    for th, add in ordered:
        if cum >= th - _EPS:
            adder = add
    return adder


def compute_tiered_hourly_cost(
    hourly_grid_buy_kwh: Sequence[float],
    base_hourly_prices: Sequence[float],
    cumulative_monthly_kwh: float,
    tier_adders: Sequence[Tuple[float, float]],
) -> Dict[str, Any]:
    """Compute exact stepped marginal cost when cumulative monthly kWh crosses residential tier thresholds."""
    if len(hourly_grid_buy_kwh) != len(base_hourly_prices):
        raise ValueError("hourly_grid_buy_kwh and base_hourly_prices must have equal length")
    cum = _finite(cumulative_monthly_kwh, "cumulative_monthly_kwh")
    ordered = sorted(
        ((_finite(th, "tier_threshold"), _finite(add, "tier_adder", allow_negative=True)) for th, add in tier_adders),
        key=lambda x: x[0],
    )
    hourly_costs: List[float] = []
    hourly_effective_prices: List[float] = []
    tier_crossings: List[Dict[str, Any]] = []

    for h, (buy_kwh_raw, base_p_raw) in enumerate(zip(hourly_grid_buy_kwh, base_hourly_prices)):
        remaining = _finite(buy_kwh_raw, "hourly_grid_buy_kwh")
        base_p = _finite(base_p_raw, "base_hourly_prices", allow_negative=True)
        if remaining <= _EPS:
            hourly_costs.append(0.0)
            hourly_effective_prices.append(round(base_p + tiered_marginal_adder(cum, ordered), 6))
            continue

        hour_cost = 0.0
        rem_left = remaining
        while rem_left > _EPS:
            curr_adder = ordered[0][1] if ordered else 0.0
            next_th: Optional[float] = None
            for idx, (th, add) in enumerate(ordered):
                if cum >= th - _EPS:
                    curr_adder = add
                    if idx + 1 < len(ordered):
                        next_th = ordered[idx + 1][0]
                    else:
                        next_th = None
            if next_th is not None and cum < next_th - _EPS:
                chunk = min(rem_left, next_th - cum)
            else:
                chunk = rem_left
            hour_cost += chunk * (base_p + curr_adder)
            prev_cum = cum
            cum += chunk
            rem_left -= chunk
            if next_th is not None and prev_cum < next_th - _EPS and cum >= next_th - _EPS:
                tier_crossings.append({"hour": h, "threshold_kwh": next_th, "cumulative_kwh": round(cum, 6)})

        hourly_costs.append(round(hour_cost, 6))
        hourly_effective_prices.append(round(hour_cost / remaining, 6))

    return {
        "total_cost_cny": round(sum(hourly_costs), 6),
        "hourly_cost_cny": hourly_costs,
        "hourly_effective_price_cny": hourly_effective_prices,
        "ending_monthly_kwh": round(cum, 6),
        "tier_crossings": tier_crossings,
    }


def evaluate_pv_tou_cost(
    hourly_combined_demand_kwh: Sequence[float],
    *,
    pv_gen_kwh: Optional[Sequence[float]],
    base_load_kwh: Optional[Sequence[float]],
    buy_price: Sequence[float],
    feed_in_price: Optional[Sequence[float]],
    enable_pv_surplus: bool = True,
) -> Dict[str, Any]:
    """Compute exact PV-surplus + TOU incremental cost for combined hourly controllable demand.

    For each hour ``h``:
      ``S_h = max(pv_gen_kwh[h] - base_load_kwh[h], 0)`` if ``enable_pv_surplus`` else ``0``
      ``cost_h = max(D_h - S_h, 0) * buy_price[h] + min(D_h, S_h) * feed_in_price[h]``
    """
    horizon = len(buy_price)
    if len(hourly_combined_demand_kwh) != horizon:
        raise ValueError("hourly_combined_demand_kwh length must match buy_price")

    surplus_list: List[float] = []
    surplus_used_list: List[float] = []
    grid_buy_list: List[float] = []
    hourly_costs: List[float] = []

    for h in range(horizon):
        d = float(hourly_combined_demand_kwh[h])
        buy = float(buy_price[h])
        fit = float(feed_in_price[h]) if feed_in_price is not None else 0.0
        if enable_pv_surplus and pv_gen_kwh is not None:
            gen = float(pv_gen_kwh[h])
            base = float(base_load_kwh[h]) if base_load_kwh is not None else 0.0
            s = max(gen - base, 0.0)
        else:
            s = 0.0

        used_surplus = min(d, s)
        grid_buy = max(d - s, 0.0)
        cost = grid_buy * buy + used_surplus * fit

        surplus_list.append(round(s, 6))
        surplus_used_list.append(round(used_surplus, 6))
        grid_buy_list.append(round(grid_buy, 6))
        hourly_costs.append(round(cost, 6))

    return {
        "incremental_cost_cny": round(sum(hourly_costs), 6),
        "hourly_surplus_kwh": surplus_list,
        "hourly_surplus_used_kwh": surplus_used_list,
        "hourly_grid_buy_kwh": grid_buy_list,
        "hourly_cost_cny": hourly_costs,
        "total_surplus_used_kwh": round(sum(surplus_used_list), 6),
        "total_grid_buy_kwh": round(sum(grid_buy_list), 6),
    }


def validate_pv_tou_schedule(
    schedule: Mapping[str, Sequence[float]],
    *,
    devices: Sequence[Mapping[str, Any]],
    max_power_kw: float,
    horizon: int,
    meter_limit_kw: Optional[float] = None,
    base_load_kwh: Optional[Sequence[float]] = None,
    pv_gen_kwh: Optional[Sequence[float]] = None,
) -> Dict[str, Any]:
    """Strictly validate a candidate schedule against power ceiling, meter limit, departure deadline, and energy."""
    violations: List[str] = []
    hourly_total = [0.0] * horizon

    for dev in devices:
        name = str(dev["name"])
        req_energy = float(dev["energy_kwh"])
        dev_max_kw = float(dev["max_kw"])
        arrival = int(dev.get("arrival_hour", 0))
        departure = int(dev["departure_hour"])

        alloc = list(schedule.get(name, []))
        if len(alloc) != horizon:
            violations.append(f"{name}:schedule_length_mismatch")
            continue

        delivered = 0.0
        for h, val in enumerate(alloc):
            v = float(val)
            if v < -_EPS:
                violations.append(f"{name}:negative_power_at_hour_{h}")
            if v > dev_max_kw + 1e-6:
                violations.append(f"{name}:exceeds_device_max_kw_at_hour_{h}")
            if v > 1e-6 and (h < arrival or h >= departure):
                violations.append(f"{name}:scheduled_after_departure_or_before_arrival_at_hour_{h}")
            delivered += v
            hourly_total[h] += v

        if abs(delivered - req_energy) > 1e-5:
            violations.append(f"{name}:energy_mismatch({delivered:.4f}!={req_energy:.4f})")

    for h, tot in enumerate(hourly_total):
        if tot > max_power_kw + 1e-6:
            violations.append(f"hour_{h}:exceeds_max_power_kw({tot:.4f}>{max_power_kw:.4f})")
        if meter_limit_kw is not None:
            base = float(base_load_kwh[h]) if base_load_kwh is not None else 0.0
            pv = float(pv_gen_kwh[h]) if pv_gen_kwh is not None else 0.0
            net_import = base + tot - pv
            if net_import > meter_limit_kw + 1e-6:
                violations.append(
                    f"hour_{h}:exceeds_meter_limit_kw({net_import:.4f}>{meter_limit_kw:.4f})"
                )

    return {
        "feasible": len(violations) == 0,
        "violations": violations,
        "hourly_combined_demand_kwh": [round(x, 6) for x in hourly_total],
        "peak_kw": round(max(hourly_total) if hourly_total else 0.0, 6),
    }


class _MinCostMaxFlow:
    """Small exact continuous min-cost max-flow solver (SPFA) for <= 4 devices x <= 24 hours."""

    def __init__(self, n: int) -> None:
        self.n = n
        self.adj: List[List[List[Any]]] = [[] for _ in range(n)]

    def add_edge(self, u: int, v: int, cap: float, cost: float) -> Tuple[int, int]:
        if cap <= _EPS:
            return (-1, -1)
        fwd_idx = len(self.adj[u])
        rev_idx = len(self.adj[v])
        self.adj[u].append([v, float(cap), float(cost), rev_idx, 0.0])  # [to, rem_cap, cost, rev, flow]
        self.adj[v].append([u, 0.0, -float(cost), fwd_idx, 0.0])
        return (u, fwd_idx)

    def solve(self, src: int, snk: int, target_flow: float) -> Tuple[float, float]:
        total_flow = 0.0
        total_cost = 0.0

        while total_flow + 1e-9 < target_flow:
            dist = [float("inf")] * self.n
            parent_node = [-1] * self.n
            parent_edge = [-1] * self.n
            in_queue = [False] * self.n

            dist[src] = 0.0
            q: deque[int] = deque([src])
            in_queue[src] = True

            while q:
                u = q.popleft()
                in_queue[u] = False
                for idx, edge in enumerate(self.adj[u]):
                    v, cap, cost, _, _ = edge
                    if cap > 1e-9 and dist[u] + cost < dist[v] - 1e-11:
                        dist[v] = dist[u] + cost
                        parent_node[v] = u
                        parent_edge[v] = idx
                        if not in_queue[v]:
                            q.append(v)
                            in_queue[v] = True

            if parent_node[snk] == -1:
                break

            push = target_flow - total_flow
            cur = snk
            while cur != src:
                u = parent_node[cur]
                e = self.adj[u][parent_edge[cur]]
                if e[1] < push:
                    push = e[1]
                cur = u

            cur = snk
            while cur != src:
                u = parent_node[cur]
                idx = parent_edge[cur]
                e = self.adj[u][idx]
                rev = self.adj[cur][e[3]]
                e[1] -= push
                e[4] += push
                rev[1] += push
                rev[4] -= push
                cur = u

            total_flow += push
            total_cost += push * dist[snk]

        return total_flow, total_cost


def pv_tou_scheduler(
    *,
    devices: Sequence[Mapping[str, Any]],
    buy_price: Optional[Sequence[float]] = None,
    max_power_kw: Optional[float] = None,
    meter_limit_kw: Optional[float] = None,
    pv_gen_kwh: Optional[Sequence[float]] = None,
    base_load_kwh: Optional[Sequence[float]] = None,
    feed_in_price: Optional[Sequence[float]] = None,
    enable_pv_surplus: bool = True,
    valley_windows: Optional[Sequence[Tuple[int, int]]] = None,
    peak_windows: Optional[Sequence[Tuple[int, int]]] = None,
    valley_price: Optional[float] = None,
    peak_price: Optional[float] = None,
    flat_price: Optional[float] = None,
    horizon: Optional[int] = None,
    cumulative_monthly_kwh: Optional[float] = None,
    tier_adders: Optional[Sequence[Tuple[float, float]]] = None,
) -> Dict[str, Any]:
    """Schedule up to 4 controllable loads under PV surplus opportunity cost and TOU tariffs.

    Guarantees:
    - Each unit of PV surplus ``S_h = max(pv_gen_kwh[h] - base_load_kwh[h], 0)`` is allocated
      AT MOST ONCE across all devices in hour ``h``.
    - Combined power never exceeds ``max_power_kw`` in any hour.
    - When ``meter_limit_kw`` is provided, net grid import ``base_load[h] + charge[h] - pv[h]``
      never exceeds ``meter_limit_kw``.
    - Every device finishes at or before its ``departure_hour``.
    - If impossible, returns ``feasible=False`` with explicit violation reasons and ``shortfall_kwh``.
    - When ``enable_pv_surplus=False``, cleanly falls back to pure TOU scheduling.
    - Supports multi-valley TOU windows (e.g. night 22:00-06:00 + midday PV 11:00-14:00)
      and residential tiered marginal electricity pricing when cumulative monthly kWh crosses tiers.
    """
    if buy_price is None:
        if flat_price is None or valley_price is None:
            raise ValueError("buy_price must be non-empty (or provide flat_price and valley_price)")
        inferred_horizon = (
            horizon
            if horizon is not None
            else (len(pv_gen_kwh) if pv_gen_kwh is not None else (len(base_load_kwh) if base_load_kwh is not None else 24))
        )
        buy_price = build_tou_hourly_prices(
            flat_price=flat_price,
            valley_price=valley_price,
            peak_price=peak_price,
            valley_windows=valley_windows if valley_windows is not None else ((22, 6),),
            peak_windows=peak_windows if peak_windows is not None else (),
            horizon=inferred_horizon,
        )
    horizon_len = len(buy_price)
    if horizon_len <= 0:
        raise ValueError("buy_price must be non-empty")
    horizon = horizon_len
    base_rates_buy = [_finite(p, "buy_price", allow_negative=True) for p in buy_price]
    if valley_windows is not None and valley_price is not None:
        v_price = _finite(valley_price, "valley_price", allow_negative=True)
        base_rates_buy = [
            v_price if any(_hour_in_window(h, int(s), int(e)) for s, e in valley_windows) else p
            for h, p in enumerate(base_rates_buy)
        ]
    marginal_adder = 0.0
    if cumulative_monthly_kwh is not None and tier_adders:
        marginal_adder = tiered_marginal_adder(cumulative_monthly_kwh, tier_adders)
    rates_buy = [p + marginal_adder for p in base_rates_buy]
    if max_power_kw is None and meter_limit_kw is None:
        raise ValueError("max_power_kw or meter_limit_kw is required")
    meter_lim = _finite(meter_limit_kw, "meter_limit_kw") if meter_limit_kw is not None else None
    if meter_lim is not None and meter_lim <= 0:
        raise ValueError("meter_limit_kw must be > 0")
    limit_kw = _finite(max_power_kw, "max_power_kw") if max_power_kw is not None else float(meter_lim)
    if limit_kw <= 0:
        raise ValueError("max_power_kw must be > 0")

    if pv_gen_kwh is not None and len(pv_gen_kwh) != horizon:
        raise ValueError("pv_gen_kwh length must match buy_price")
    if base_load_kwh is not None and len(base_load_kwh) != horizon:
        raise ValueError("base_load_kwh length must match buy_price")
    if feed_in_price is not None and len(feed_in_price) != horizon:
        raise ValueError("feed_in_price length must match buy_price")

    rates_fit = (
        [_finite(p, "feed_in_price", allow_negative=True) for p in feed_in_price]
        if feed_in_price is not None
        else [0.0] * horizon
    )
    gen_arr = [_finite(g, "pv_gen_kwh") for g in pv_gen_kwh] if pv_gen_kwh is not None else [0.0] * horizon
    base_arr = [_finite(b, "base_load_kwh") for b in base_load_kwh] if base_load_kwh is not None else [0.0] * horizon

    violations: List[str] = []
    if not devices:
        return {
            "feasible": False,
            "violations": ["no_devices_provided"],
            "mode": "pv_tou" if enable_pv_surplus else "pure_tou",
            "incremental_cost_cny": None,
            "schedule": {},
            "hourly_combined_demand_kwh": [0.0] * horizon,
            "read_only_plan": True,
            "control_actions": [],
        }

    if len(devices) > MAX_CONTROLLABLE_DEVICES:
        return {
            "feasible": False,
            "violations": [f"exceeds_max_controllable_devices:{len(devices)}>{MAX_CONTROLLABLE_DEVICES}"],
            "mode": "pv_tou" if enable_pv_surplus else "pure_tou",
            "incremental_cost_cny": None,
            "schedule": {},
            "hourly_combined_demand_kwh": [0.0] * horizon,
            "read_only_plan": True,
            "control_actions": [],
        }

    normalized_devices: List[Dict[str, Any]] = []
    seen_names = set()
    for idx, raw in enumerate(devices):
        name = str(raw.get("name") or f"device_{idx + 1}").strip()
        if name in seen_names:
            violations.append(f"duplicate_device_name:{name}")
        seen_names.add(name)

        energy = _finite(raw["energy_kwh"], f"{name}.energy_kwh")
        dev_max_kw = _finite(raw["max_kw"], f"{name}.max_kw")
        arrival = int(raw.get("arrival_hour", 0))
        departure = int(raw["departure_hour"])

        if arrival < 0 or departure > horizon or arrival >= departure:
            violations.append(f"{name}:invalid_window({arrival}..{departure},horizon={horizon})")
        else:
            window_hours = departure - arrival
            if dev_max_kw * window_hours + 1e-9 < energy:
                violations.append(
                    f"{name}:cannot_finish_before_departure_hour({energy}>{dev_max_kw}*{window_hours})"
                )
            if limit_kw * window_hours + 1e-9 < energy:
                violations.append(
                    f"{name}:exceeds_max_power_kw_before_departure({energy}>{limit_kw}*{window_hours})"
                )

        normalized_devices.append({
            "name": name,
            "energy_kwh": energy,
            "max_kw": min(dev_max_kw, limit_kw),
            "raw_max_kw": dev_max_kw,
            "arrival_hour": arrival,
            "departure_hour": departure,
        })

    if violations:
        return {
            "feasible": False,
            "violations": violations,
            "mode": "pv_tou" if enable_pv_surplus else "pure_tou",
            "incremental_cost_cny": None,
            "schedule": {},
            "hourly_combined_demand_kwh": [0.0] * horizon,
            "read_only_plan": True,
            "control_actions": [],
        }

    # Build exact min-cost max-flow network:
    # 0 = SRC, 1..D = devices, 1+D..D+H = hours, 1+D+H = SNK
    num_dev = len(normalized_devices)
    src = 0
    dev_offset = 1
    hour_offset = 1 + num_dev
    snk = hour_offset + horizon
    mcmf = _MinCostMaxFlow(snk + 1)

    total_required_energy = 0.0
    dev_hour_edges: List[List[Tuple[int, int, int]]] = [[] for _ in range(num_dev)]

    for i, dev in enumerate(normalized_devices):
        total_required_energy += dev["energy_kwh"]
        mcmf.add_edge(src, dev_offset + i, dev["energy_kwh"], 0.0)
        for h in range(dev["arrival_hour"], dev["departure_hour"]):
            u, eidx = mcmf.add_edge(dev_offset + i, hour_offset + h, dev["max_kw"], 0.0)
            if u != -1:
                dev_hour_edges[i].append((h, u, eidx))

    for h in range(horizon):
        if enable_pv_surplus and pv_gen_kwh is not None:
            s_h = max(gen_arr[h] - base_arr[h], 0.0)
            pv_offset = gen_arr[h]
        else:
            s_h = 0.0
            pv_offset = 0.0

        hour_cap = limit_kw
        if meter_lim is not None:
            # base_load + charge - pv <= meter_limit  ==>  charge <= meter_limit - base_load + pv
            meter_headroom = max(meter_lim - base_arr[h] + pv_offset, 0.0)
            hour_cap = min(hour_cap, meter_headroom)

        surplus_cap = min(s_h, hour_cap)
        grid_cap = max(hour_cap - surplus_cap, 0.0)

        if surplus_cap > _EPS:
            mcmf.add_edge(hour_offset + h, snk, surplus_cap, rates_fit[h])
        if grid_cap > _EPS:
            mcmf.add_edge(hour_offset + h, snk, grid_cap, rates_buy[h])

    delivered_flow, _ = mcmf.solve(src, snk, total_required_energy)

    if delivered_flow + 1e-6 < total_required_energy:
        shortfall = round(total_required_energy - delivered_flow, 6)
        return {
            "feasible": False,
            "violations": [
                f"aggregate_power_or_departure_constraint_infeasible(shortfall_kwh={shortfall})"
            ],
            "unmet_energy_kwh": shortfall,
            "shortfall_kwh": shortfall,
            "delivered_energy_kwh": round(delivered_flow, 6),
            "mode": "pv_tou" if enable_pv_surplus else "pure_tou",
            "incremental_cost_cny": None,
            "schedule": {},
            "hourly_combined_demand_kwh": [0.0] * horizon,
            "read_only_plan": True,
            "control_actions": [],
        }

    # Extract per-device hourly allocations
    schedule: Dict[str, List[float]] = {}
    hourly_combined = [0.0] * horizon
    for i, dev in enumerate(normalized_devices):
        alloc = [0.0] * horizon
        for h, u, eidx in dev_hour_edges[i]:
            flow_val = mcmf.adj[u][eidx][4]
            if flow_val > 1e-9:
                alloc[h] = round(flow_val, 6)
                hourly_combined[h] += flow_val
        schedule[dev["name"]] = alloc

    # Post-solve strict validation
    check = validate_pv_tou_schedule(
        schedule,
        devices=[
            {
                "name": d["name"],
                "energy_kwh": d["energy_kwh"],
                "max_kw": d["raw_max_kw"],
                "arrival_hour": d["arrival_hour"],
                "departure_hour": d["departure_hour"],
            }
            for d in normalized_devices
        ],
        max_power_kw=limit_kw,
        horizon=horizon,
        meter_limit_kw=meter_lim,
        base_load_kwh=base_arr,
        pv_gen_kwh=gen_arr if (enable_pv_surplus and pv_gen_kwh is not None) else None,
    )
    if not check["feasible"]:
        return {
            "feasible": False,
            "violations": check["violations"],
            "shortfall_kwh": 0.0,
            "mode": "pv_tou" if enable_pv_surplus else "pure_tou",
            "incremental_cost_cny": None,
            "schedule": schedule,
            "hourly_combined_demand_kwh": check["hourly_combined_demand_kwh"],
            "read_only_plan": True,
            "control_actions": [],
        }

    cost_eval = evaluate_pv_tou_cost(
        hourly_combined,
        pv_gen_kwh=gen_arr if (enable_pv_surplus and pv_gen_kwh is not None) else None,
        base_load_kwh=base_arr,
        buy_price=rates_buy,
        feed_in_price=rates_fit,
        enable_pv_surplus=enable_pv_surplus,
    )

    result: Dict[str, Any] = {
        "feasible": True,
        "violations": [],
        "shortfall_kwh": 0.0,
        "delivered_energy_kwh": round(delivered_flow, 6),
        "mode": "pv_tou" if (enable_pv_surplus and pv_gen_kwh is not None) else "pure_tou",
        "pv_surplus_enabled": bool(enable_pv_surplus and pv_gen_kwh is not None),
        "incremental_cost_cny": cost_eval["incremental_cost_cny"],
        "schedule": schedule,
        "hourly_combined_demand_kwh": check["hourly_combined_demand_kwh"],
        "hourly_surplus_kwh": cost_eval["hourly_surplus_kwh"],
        "hourly_surplus_used_kwh": cost_eval["hourly_surplus_used_kwh"],
        "hourly_grid_buy_kwh": cost_eval["hourly_grid_buy_kwh"],
        "hourly_cost_cny": cost_eval["hourly_cost_cny"],
        "total_surplus_used_kwh": cost_eval["total_surplus_used_kwh"],
        "total_grid_buy_kwh": cost_eval["total_grid_buy_kwh"],
        "peak_kw": check["peak_kw"],
        "max_power_kw": limit_kw,
        "meter_limit_kw": meter_lim,
        "read_only_plan": True,
        "control_actions": [],
    }
    if cumulative_monthly_kwh is not None and tier_adders:
        tiered_eval = compute_tiered_hourly_cost(
            cost_eval["hourly_grid_buy_kwh"],
            base_rates_buy,
            cumulative_monthly_kwh,
            tier_adders,
        )
        surplus_opp_cost = sum(
            s * f for s, f in zip(cost_eval["hourly_surplus_used_kwh"], rates_fit)
        )
        result["tiered_tariff_applied"] = True
        result["starting_monthly_kwh"] = round(float(cumulative_monthly_kwh), 6)
        result["ending_monthly_kwh"] = tiered_eval["ending_monthly_kwh"]
        result["marginal_tier_adder_cny"] = round(marginal_adder, 6)
        result["tier_crossings"] = tiered_eval["tier_crossings"]
        result["tiered_hourly_effective_price_cny"] = tiered_eval["hourly_effective_price_cny"]
        result["incremental_cost_cny"] = round(surplus_opp_cost + tiered_eval["total_cost_cny"], 6)
    return result


__all__ = [
    "DEFAULT_GRID_FACTOR_KG_PER_KWH",
    "MAX_CONTROLLABLE_DEVICES",
    "appliance_lifecycle_cost",
    "build_tou_hourly_prices",
    "tiered_marginal_adder",
    "compute_tiered_hourly_cost",
    "evaluate_pv_tou_cost",
    "validate_pv_tou_schedule",
    "pv_tou_scheduler",
]
