"""2026-10 内测修复:节能报告的金额/碳排必须按家庭参数缩放,不再"同城同结果"。

覆盖:
  1. 同城 + 不同住房面积 → 空调类年度节电量不同
  2. 同城 + 不同家庭人数 → 洗衣类年度节电量不同
  3. 同城 + 不同月电费 → 落在不同阶梯电价档位
  4. 缺月电费 → 回落第一档,并在口径里说明(不猜)
  5. 极端面积夹在允许系数区间内,不会放大到荒谬值
  6. 每个数字都带"估算口径 + 不是实测"
"""
import sys
from pathlib import Path

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root / "src"))

import pytest

from agent.energy.models import HouseholdProfile
from agent.energy.planner import EnergyPlanner, _SCALE_FACTOR_MAX, _SCALE_FACTOR_MIN


def _plan(**overrides):
    fields = {
        "user_id": "alice",
        "city": "beijing",
        "family_size": 3,
        "home_size_sqm": 90.0,
        "monthly_electricity_bill": 200.0,
        "appliances": ["空调", "热水器", "冰箱", "洗衣机"],
        "delegation_level": 1,
    }
    fields.update(overrides)
    plan = EnergyPlanner().generate_plan(HouseholdProfile(**fields))
    assert plan.actions, f"用例画像应当产出方案: {getattr(plan, 'warning', '')}"
    return {action.id: action for action in plan.actions}


class TestScalingByHousehold:
    def test_larger_home_saves_more_aircon_kwh(self):
        small = _plan(home_size_sqm=60.0)["ac_temp_up_1c"]
        large = _plan(home_size_sqm=150.0)["ac_temp_up_1c"]
        assert small.estimated_saving_kwh < large.estimated_saving_kwh
        assert small.estimated_saving_cny < large.estimated_saving_cny
        assert small.estimated_saving_co2_kg < large.estimated_saving_co2_kg
        assert "户内面积" in small.estimate_note and "户内面积" in large.estimate_note

    def test_bigger_family_saves_more_laundry_kwh(self):
        two = _plan(family_size=2)["washer_full_load"]
        five = _plan(family_size=5)["washer_full_load"]
        assert two.estimated_saving_kwh < five.estimated_saving_kwh
        assert "常住人口" in five.estimate_note

    def test_same_city_same_household_is_reproducible(self):
        """同一份画像两次生成数值一致(缩放的确定性,不是随机)。"""
        first = _plan()["ac_temp_up_1c"]
        second = _plan()["ac_temp_up_1c"]
        assert first.estimated_saving_kwh == second.estimated_saving_kwh
        assert first.estimated_saving_cny == second.estimated_saving_cny

    def test_scale_factor_is_clamped(self):
        """2000㎡ 不该算出 20 倍节省量:系数被夹在允许区间内。"""
        action = _plan(home_size_sqm=2000.0)["ac_temp_up_1c"]
        ratio = action.estimated_saving_kwh / 50.0   # 模板基准 50 kWh/年
        assert ratio == pytest.approx(_SCALE_FACTOR_MAX, abs=0.01)
        assert _SCALE_FACTOR_MIN <= ratio <= _SCALE_FACTOR_MAX


class TestElectricityTier:
    def test_high_bill_lands_on_a_higher_tier(self):
        cheap = _plan(monthly_electricity_bill=100.0)["ac_temp_up_1c"]
        # 北京:0-2520 kWh/年 ≈ 月 210 度。月电费 900 元 ≈ 1600 度/月 → 第三档
        expensive = _plan(monthly_electricity_bill=900.0)["ac_temp_up_1c"]
        cheap_price = cheap.estimated_saving_cny / cheap.estimated_saving_kwh
        expensive_price = expensive.estimated_saving_cny / expensive.estimated_saving_kwh
        assert expensive_price > cheap_price
        assert "tier3" in expensive.estimate_note

    def test_missing_bill_falls_back_to_first_tier_and_says_so(self):
        action = _plan(monthly_electricity_bill=0)["ac_temp_up_1c"]
        assert "未提供月电费" in action.estimate_note
        assert action.estimated_saving_cny > 0

    def test_tier_selection_matches_city_threshold_units(self):
        """广州档位阈值写的是 kWh/月,北京是 kWh/年 —— 两城都要选对档。"""
        guangzhou = EnergyPlanner().generate_plan(HouseholdProfile(
            user_id="gz", city="guangzhou", family_size=3, home_size_sqm=90.0,
            monthly_electricity_bill=600.0, delegation_level=1,
            appliances=["空调", "冰箱", "洗衣机"],
        ))
        assert guangzhou.actions, "广州用例应当产出方案"
        aircon = next(a for a in guangzhou.actions if a.id == "ac_temp_up_1c")
        assert "tier" in aircon.estimate_note
        assert "tier1（" not in aircon.estimate_note   # 600 元 ≈ 1000 度/月,远超第一档

    def test_unknown_city_keeps_working_without_price(self):
        """城市不在电价表里时由 GUARD 拦截或退回兜底电价,不能崩。"""
        plan = EnergyPlanner().generate_plan(HouseholdProfile(
            user_id="nowhere", city="atlantis", family_size=3, home_size_sqm=90.0,
            monthly_electricity_bill=200.0, delegation_level=1, appliances=["空调"],
        ))
        if getattr(plan, "blocked", False):
            assert not plan.actions
            return
        for action in plan.actions:
            assert action.estimate_kind in ("calculated", "qualitative", "reference")


class TestEstimateDisclosure:
    def test_every_quantified_action_states_basis_and_is_not_measured(self):
        for action in _plan().values():
            if action.estimate_kind != "calculated":
                continue
            assert "估算口径" in action.estimate_note
            assert "不是实测" in action.estimate_note

    def test_quantified_actions_declare_their_fields(self):
        for action in _plan().values():
            if action.estimate_kind != "calculated":
                continue
            assert "estimated_saving_kwh" in action.quantified_fields
            assert "estimated_saving_co2_kg" in action.quantified_fields
