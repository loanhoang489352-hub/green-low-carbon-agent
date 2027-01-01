"""因子登记表完整性回归 — 数值可追溯、边界不混淆、模板不藏硬编码。

目的：出行/节能两条主链路都从 `carbon_factors.json` 这一单一事实源取值，
任何数值改动都必须有可引用的出处；模板层(APPLIANCE_SAVINGS)不得再埋藏
会与版本化因子打架的硬编码 CO2/元 数值。
"""
from dataclasses import fields as dataclass_fields

from carbon.accounting import factor_registry
from agent.energy.policies import APPLIANCE_SAVINGS, ApplianceSaving


def _registry():
    return factor_registry()


def test_national_transport_factors_pin_to_ccg_appendix_f():
    """CCG 2022 附录F 生命周期参考口径，逐项锁定防漂移。"""
    values = _registry()["transport_passenger"]["national_reference"]["values"]
    assert values == {
        "bus_electric": 0.009,
        "bus_diesel": 0.015,
        "metro": 0.04314,
        "high_speed_rail": 0.026,
        "rail_conventional": 0.027,
        "taxi_diesel": 0.045,
        "air_medium": 0.082,
        "air_large": 0.095,
    }
    meta = _registry()["transport_passenger"]["national_reference"]
    assert meta["version"] == "ccg2022-f1-r2"
    assert meta["gas"] == "CO2e"                       # 生命周期口径
    assert meta["factor_unit"] == "kgCO2e/person-km"
    assert meta["boundary"] == "transport_passenger_lifecycle_reference"
    assert "CCG" in meta["publisher"] or "温室气体" in meta["publisher"]


def test_historical_transport_factors_pin_to_beijing_pdd_and_never_cross_boundary():
    """历史北京参数保持可追溯，且 CO2（运行）不得与全国 CO2e（生命周期）相加。"""
    ref = _registry()["transport_reference"]
    assert ref["values"] == {
        "bus": 0.054,
        "metro": 0.0286,
        "high_carbon_proxy": 0.25,
        "taxi": 0.27,
    }
    assert ref["version"] == "2018-pdd-2020-11-30"
    assert ref["gas"] == "CO2"
    assert ref["boundary"] == "transport_operational_energy_reference"
    national = _registry()["transport_passenger"]["national_reference"]
    assert ref["gas"] != national["gas"]              # CO2 与 CO2e 边界分离，不可混加


def test_electricity_registry_has_national_and_provinces():
    """电力 CO2 因子覆盖全国 + 30 省级行政区，全国平均为兜底。

    注：西藏不在生态环境部 2023 电力因子公开表内（本仓库未编造其值，
    缺失城市经 electricity_factor_for 回退到全国平均 0.5306）。
    """
    values = _registry()["electricity"]["electricity_generation_co2"]["values"]
    assert "全国" in values
    assert values["全国"] == 0.5306
    assert len(values) == 31                            # 全国 + 30 省（西藏缺源，未编造）
    assert "西藏" not in values                          # 明确缺源，而不是给了个假数
    lifecycle = _registry()["electricity"]["electricity_lifecycle"]["values"]
    assert lifecycle == {"全国": 0.5777}
    assert _registry()["electricity"]["electricity_lifecycle"]["gas"] == "CO2e"


def test_appliance_template_carries_no_hardcoded_co2_or_cny():
    """节能行动模板只存可追溯的基准 kWh + source_ref，费用/减排在 planner 按版本化因子实时算。

    这是 2026-10 的诚实性收口：旧模板里 0.8 kg/kWh（电）、0.6 kg/m³（水）、300kg（燃气）
    等硬编码数值与版本化因子矛盾且从无消费者，已删除。
    """
    field_names = {f.name for f in dataclass_fields(ApplianceSaving)}
    assert "saving_co2_kg_per_action" not in field_names
    assert "saving_cny_per_action" not in field_names
    assert "saving_kwh_per_action" in field_names       # 基准 kWh 仍在（有国标/知识库出处）
    for key, tmpl in APPLIANCE_SAVINGS.items():
        assert tmpl.source_ref, f"{key} 缺 source_ref"
        assert tmpl.source_ref.startswith(("standard:", "policy:")), f"{key} 出处不以 standard:/policy: 开头"


def test_travel_assessment_reads_registry_not_hardcoded():
    """出行碳估必须来自 factor_registry() 单一事实源，改动 registry 立即反映到结果。"""
    from agent.travel.carbon import assess_route_carbon
    reg = _registry()
    bus_rate = reg["transport_passenger"]["national_reference"]["values"]["bus_diesel"]
    assert assess_route_carbon("公交", 10, "北京")["carbon_kg"] == round(10 * bus_rate, 4)
    # 单位也应与注册表一致
    assert "CO2e" in assess_route_carbon("公交", 10, "北京")["carbon_factor_unit"]
