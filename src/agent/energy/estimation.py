"""Deterministic planning scenarios; defaults never become household facts.

Emissions = activity × the versioned electricity factor. Engineering assumptions
are deliberately separate from official factors and from measured savings.
"""
from __future__ import annotations

import math

from carbon.accounting import electricity_factor_for
from .policies import lookup_city_pricing


SCENARIO_VERSION = "household-scenarios-2026-10-14-v1"


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except (OverflowError, ValueError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _range(low, high):
    return {"low": round(low, 3), "high": round(high, 3)}


def household_electricity_scenario(profile):
    """Bill-derived monthly usage interval and an explicitly hypothetical target.

    The electricity bill must be present. Its division by the registered minimum
    and maximum tier price is a bound, not a precise inverse of stepped billing.
    A missing local tariff never blocks the independent device action plan.
    """
    bill = _number(profile.monthly_electricity_bill)
    pricing = lookup_city_pricing(profile.city) if profile.city else None
    if bill is None or pricing is None or pricing.city == "default":
        return None
    prices = [_number(t.unit_price_cny) for t in pricing.tiers]
    prices = [p for p in prices if p is not None and p > 0]
    if not prices:
        return None
    factor = electricity_factor_for(profile.city)
    low, high = bill / max(prices), bill / min(prices)
    return {
        "status": "estimated_scenario", "period": "month", "unit": "kgCO2",
        "scenario_version": SCENARIO_VERSION, "factor": factor.to_dict(),
        "monthly_bill_cny": bill,
        "electricity_kwh_range": _range(low, high),
        "emission_kg_range": _range(low * factor.value, high * factor.value),
        "saving_target_percent": {"low": 5, "high": 10},
        "saving_target_kg_range": _range(low * .05 * factor.value, high * .10 * factor.value),
        "formula": "用电量范围 = 月电费 ÷ 已登记最高/最低电价；排放 = kWh × 地区电力因子；目标情景 = 排放 × 5%～10%",
        "assumptions": [
            "月电费全部用于电能费用，未拆分固定费用、峰谷套餐或补贴；本地登记电价仅用于粗估。",
            "5%～10%是可调整的节电目标假设，不是官方承诺的节能率，也不是各项行动已实现的收益。",
            "不与行动预计减排量相加，不代表账本中的实际或经核证减排量。",
        ],
        "price_source": pricing.source_ref,
        "note": "情景粗估，非实测；补充账单上的kWh可缩小范围。",
    }


def shower_scenario(profile, electricity_price=None):
    """Annual one-minute reduction scenario, optionally electric water heating.

    Unknown flow/frequency/temperature are shown as chosen scenario intervals,
    not population statistics. Only explicitly recorded electric heaters enable
    the electric heating estimate. Gas and unknown heaters are not guessed.
    """
    people = _number(profile.family_size)
    if people is None or people <= 0:
        return None
    flow = _number(profile.shower_flow_lpm)
    frequency = _number(profile.showers_per_person_week)
    minutes = _number(profile.shower_minutes)
    water_price = _number(profile.water_price_per_m3)
    assumed = []
    if flow is None:
        flow, flow_bounds = 9.0, (6.0, 12.0)
        assumed.append("花洒流量未知，情景取6～12 L/min，中值9；这是可替换假设，不是用户实测或国家平均。")
    else:
        flow_bounds = (flow, flow)
    if frequency is None:
        frequency, frequency_bounds = 5.0, (3.0, 7.0)
        assumed.append("淋浴频率未知，情景取每人每周3～7次，中值5。")
    else:
        frequency_bounds = (frequency, frequency)
    reduction = min(1.0, max(0.0, minutes - 3.0)) if minutes is not None else 1.0
    if minutes is None:
        assumed.append("淋浴时长未知，仅假设每次有缩短1分钟的舒适余量；已经很短则不执行。")
    water = people * reduction * flow * frequency * 52 / 1000
    water_low = people * reduction * flow_bounds[0] * frequency_bounds[0] * 52 / 1000
    water_high = people * reduction * flow_bounds[1] * frequency_bounds[1] * 52 / 1000
    details = {
        "status": "estimated_scenario" if assumed else "estimated_from_inputs",
        "scenario_version": SCENARIO_VERSION, "period": "year",
        "formula": "节水m³ = 人数 × 每次缩短分钟 × 流量L/min × 每人每周次数 × 52 ÷ 1000",
        "water_m3": round(water, 3), "water_m3_range": _range(water_low, water_high),
        "assumptions": assumed + ["假设全年52周保持该习惯；所有结果均为计划估算，不是实测或已实现减排。"],
        "inputs": {"people": people, "reduction_minutes": reduction,
                   "flow_lpm": flow, "showers_per_person_week": frequency},
        "saving_cny": round(water * water_price, 2) if water_price is not None else None,
        "source": "standard:knowledge_base/evidence/household_carbon_estimation.md#淋浴物理情景；情景参数是显式假设，用户填写值优先",
    }
    if water_price is not None:
        details["saving_cny_range"] = _range(water_low * water_price, water_high * water_price)
    if any(a in {"电热水器", "electric_water_heater"} for a in (profile.appliances or [])):
        factor = electricity_factor_for(profile.city)
        # Water heat capacity ~4.186 kJ/(kg K); 1 m³ water ~1000 kg.
        kwh = water * 1000 * 4.186 * 25 / 3600 / .95
        kwh_low = water_low * 1000 * 4.186 * 20 / 3600
        kwh_high = water_high * 1000 * 4.186 * 35 / 3600 / .85
        details.update(
            status="estimated_scenario", factor=factor.to_dict(),
            electricity_kwh=round(kwh, 3), electricity_kwh_range=_range(kwh_low, kwh_high),
            carbon_kg=round(kwh * factor.value, 3),
            carbon_kg_range=_range(kwh_low * factor.value, kwh_high * factor.value),
            heating_formula="节电kWh = 节水m³ × 1000 × 4.186 × 温升°C ÷ 3600 ÷ 热效率；CO2 = kWh × 地区电力因子",
        )
        details["assumptions"].append("仅针对已登记电热水器的电阻加热情景，假设节约的水原本全部需加热；温升20～35°C、效率85%～100%，中值25°C/95%；不能套用于空气能/太阳能热水器，不含待机及管路损耗，也不计供排水碳排。")
        price = _number(electricity_price)
        if price is not None:
            details["saving_cny"] = round((details["saving_cny"] or 0) + kwh * price, 2)
            old_range = details.get("saving_cny_range") or {"low": 0, "high": 0}
            details["saving_cny_range"] = _range(old_range["low"] + kwh_low * price, old_range["high"] + kwh_high * price)
            details["assumptions"].append("费用含节约的电费" + ("和水费。" if water_price is not None else "，因水价未知未含水费。"))
    else:
        details["assumptions"].append("未明确电热水器及热源，当前仅算节水；不把节水量直接当成节碳量。")
    return details
