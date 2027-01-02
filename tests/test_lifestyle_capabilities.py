"""Isolated calculations only. No production records, external requests or device commands."""
import json
from itertools import product

import pytest

from agent.skills.lifestyle import SKILLS
from agent.skills.skill import SkillContext
from agent.tools.base import BaseTool
from agent.tools.carbon_inclusive_ledger import CarbonInclusiveLedgerTool
from agent.tools.diet_consumption_lca import DietConsumptionLcaTool
from agent.tools.ev_and_smart_home_scheduler import EvAndSmartHomeSchedulerTool
from agent.tools.household_energy_budget import HouseholdEnergyBudgetTool
from skill_market.manifest import SkillManifest
from skill_market.safety import scan_package
from skill_market.standard import validate_package


@pytest.mark.parametrize("cls", SKILLS)
def test_skill_example_is_executable_without_account_or_write(cls):
    skill = cls()
    assert skill.validate() == []
    folder = skill.write_skill_md().parent
    assert validate_package(folder) == []
    assert scan_package(folder).blocks() == []
    manifest = SkillManifest.from_dir(folder)
    assert manifest.requires_tools == skill.allowed_tools == [t.name for t in skill.tools]
    assert manifest.description == skill.description
    assert manifest.name.replace("-", "_") == skill.name
    sample = (folder / "references" / "usage.md").read_text(encoding="utf-8").split("```json")[1].split("```")[0]
    direct = skill.execute(SkillContext(message=sample))
    assert direct.success
    assert direct.data == skill.execute(SkillContext(metadata={"arguments": json.loads(sample)})).data
    for bad in ("{}", "[]", "{}", '{"self":1}', '{"user_id":"other"}', "缺少信息"):
        response = skill.execute(SkillContext(message=bad))
        assert not response.success and response.data["summary"]


@pytest.mark.parametrize("cls", [DietConsumptionLcaTool, EvAndSmartHomeSchedulerTool,
                                 HouseholdEnergyBudgetTool, CarbonInclusiveLedgerTool])
def test_tool_contract(cls):
    tool = cls()
    assert isinstance(tool, BaseTool)
    assert tool.name and tool.description and tool.parameters
    assert not tool.execute().success
    assert not tool.execute(user_id="another_user").success
    assert not tool.execute(**{p["name"]: None for p in tool.parameters}).success


PORK = {"name": "猪肉", "quantity": 200, "unit": "g"}
CHICKEN = {"name": "鸡肉", "quantity": 0.2, "unit": "kg"}
PHONE = {"name": "iPhone 16 128GB", "quantity": 1, "unit": "台"}


def test_food_proxy_and_product_boundaries():
    tool = DietConsumptionLcaTool()
    data = tool.execute(items=[PORK], alternatives=[CHICKEN]).data
    assert data["difference_kgco2e"] == 0.27
    assert data["items"][0]["quantity"] == 0.2
    assert "代理" in data["items"][0]["basis"] and data["food_method"].startswith("https://")
    assert tool.execute(items=[CHICKEN], alternatives=[PORK]).data["difference_kgco2e"] == -0.27
    mixed = tool.execute(items=[PORK, PHONE], alternatives=[CHICKEN]).data
    assert mixed["total_kgco2e"] == 57.0268 and mixed["difference_kgco2e"] is None
    custom = dict(name="合成样品", quantity=2, unit="件", factor_kgco2e=3.4, boundary="原料到出厂")
    assert not tool.execute(items=[custom]).success
    assert tool.execute(items=[dict(custom, source="演示参数")]).data["total_kgco2e"] == 6.8


@pytest.mark.parametrize("row", [
    dict(PORK, quantity=float("nan")), dict(PORK, quantity=True), dict(PORK, quantity=0),
    dict(PORK, quantity=-1), dict(PORK, quantity=float("inf")), dict(PORK, unit="份"),
    dict(PHONE, quantity=1.5), dict(PHONE, name="手机"), dict(PORK, source="无因子"),
])
def test_lca_rejects_incomplete_or_wrong_units(row):
    assert not DietConsumptionLcaTool().execute(items=[PORK, row]).success


EV = dict(name="电车", start=22, end=7, power_kw=7, energy_kwh=14)
RATES = [0.3] * 8 + [0.9] * 16


def test_scheduler_overnight_priority_and_fractional_hour():
    tool = EvAndSmartHomeSchedulerTool()
    args = dict(devices=[dict(EV, energy_kwh=10.5)], prices=RATES, power_limit_kw=7, green_hours=[23])
    plan = tool.execute(**args).data
    ev = plan["schedule"][0]
    assert ev["duration_minutes"] == 90 and ev["start"] == "次日 00:00"
    assert ev["reserved_until"] == "次日 02:00" and plan["cost_cny"] == 3.15
    green = tool.execute(**args, priority="green").data
    assert green["schedule"][0]["start"] == "23:00"
    assert green["cost_cny"] == 7.35 and green["green_window_kwh"] == 7


def test_scheduler_backtracks_and_rejects_overlapping_loads():
    tool = EvAndSmartHomeSchedulerTool()
    heater = dict(name="热水器", start=0, end=2, power_kw=1.5, energy_kwh=3)
    args = dict(prices=RATES, power_limit_kw=7)
    data = tool.execute(devices=[EV, heater], **args).data
    assert data["schedule"][0]["start"] == "次日 02:00"
    assert data["peak_kw"] == 7
    assert not tool.execute(devices=[dict(EV, start=0, end=2), heater], **args).success
    assert not tool.execute(devices=[dict(EV, energy_kwh=64)], **args).success
    assert not tool.execute(devices=[EV, EV], **args).success
    assert not tool.execute(devices=[EV], **args, green_hours=[24]).success
    assert not tool.execute(devices=[EV], prices=RATES[1:], power_limit_kw=7).success


@pytest.mark.parametrize("priority", ["green", "cost"])
def test_schedule_matches_exhaustive_search(priority):
    duration = [1, 2, 3, 1]
    powers = [2, 3, 1, 2]
    rates = [2, 7, 9, 2, 3, 4] + [1] * 18
    devices = [dict(name=str(i), start=0, end=6, power_kw=p, energy_kwh=p*d)
               for i, (p, d) in enumerate(zip(powers, duration))]
    ranks = []
    for starts in product(*(range(7-d) for d in duration)):
        usage = [sum(p for start, p, d in zip(starts, powers, duration) if start <= h < start + d)
                 for h in range(6)]
        if max(usage) <= 4:
            cost = sum(v * p for v, p in zip(usage, rates))
            green = usage[2] + usage[3]
            ranks.append((cost, -green) if priority == "cost" else (-green, cost))
    data = EvAndSmartHomeSchedulerTool().execute(devices=devices, prices=rates,
        power_limit_kw=4, priority=priority, green_hours=[2, 3]).data
    rank = data["cost_cny"], -data["green_window_kwh"]
    assert (rank if priority == "cost" else rank[::-1]) == min(ranks)


CHECK = dict(id="a1", member="甲", date="2024-02-01", electricity_kwh=5)
BUDGET = dict(month="2024-02", as_of="2024-02-02", members=["甲", "乙"],
              targets=dict(electricity_kwh=100, water_m3=2, gas_m3=1))


def test_budget_multiple_members_duplicate_sparse_and_leap_year():
    second = dict(id="b2", member="乙", date="2024-02-02", electricity_kwh=7, water_m3=2.1)
    data = HouseholdEnergyBudgetTool().execute(**BUDGET, daily_limits={"electricity_kwh": 6},
                                             checkins=[CHECK, second, CHECK]).data
    assert data["member_checkins"] == {"甲": 1, "乙": 1} and data["duplicate_rows"] == 1
    meters = data["meters"]
    assert meters["electricity_kwh"]["projected_month"] == 174
    assert meters["electricity_kwh"]["above_limit_dates"] == ["2024-02-02"]
    assert meters["electricity_kwh"]["balance"] == 88
    assert meters["water_m3"]["projected_month"] is None and meters["water_m3"]["balance"] == -0.1
    assert meters["gas_m3"]["recorded"] is None


@pytest.mark.parametrize("bad", [
    dict(CHECK, member="丙"), dict(CHECK, date="2024-01-31"), dict(CHECK, date="2024-02-03"),
    dict(CHECK, electricity_kwh=-1), dict(CHECK, user_id="x"), dict(CHECK, id="13300000000"),
])
def test_budget_rejects_invalid_data_without_persisting(bad):
    tool = HouseholdEnergyBudgetTool()
    assert not tool.execute(**BUDGET, checkins=[bad]).success
    assert not tool.execute(**BUDGET, checkins=[CHECK, dict(CHECK, electricity_kwh=0)]).success
    assert tool.execute(**BUDGET, checkins=[]).data["member_checkins"] == {"甲": 0, "乙": 0}


TRIP = dict(id="a1", kind="shared_bike", quantity=2, confirmed=True)
RECEIPT = dict(id="r1", activity_id="a1", grams=186, points=180)


def test_ledger_supports_versioned_defaults_and_unlinked_receipts():
    tool = CarbonInclusiveLedgerTool()
    result = tool.execute(region="上海", activities=[TRIP, TRIP], receipts=[
        RECEIPT, RECEIPT, dict(RECEIPT, id="r2", activity_id="unknown")]).data
    line = result["lines"][0]
    assert line["estimated_grams"] == 186.2 and line["difference_grams"] == -0.2
    assert line["points_if_fully_converted"] == 186 and line["reported_points"] == 180
    assert result["duplicate_rows"] == 2 and result["unlinked_receipt_ids"] == ["r2"]
    gd = tool.execute(region="广东", activities=[TRIP], receipts=[]).data["lines"][0]
    assert gd["estimated_grams"] == 79.173 and gd["status"] == "missing_receipt"
    assert "points_if_fully_converted" not in gd
    bj = tool.execute(region="北京", activities=[TRIP], receipts=[RECEIPT]).data["lines"][0]
    assert bj["status"] == "missing_factor" and bj["difference_grams"] is None


def test_ledger_unconfirmed_custom_factor_and_conflicts():
    tool = CarbonInclusiveLedgerTool()
    custom = dict(TRIP, kind="electricity_saved", factor_g=93, source="演示因子")
    matched = tool.execute(region="北京", activities=[custom], receipts=[RECEIPT]).data["lines"][0]
    assert matched["status"] == "matched" and matched["unit"] == "kWh"
    event = dict(TRIP, confirmed=False)
    line = tool.execute(region="上海", activities=[event], receipts=[RECEIPT]).data["lines"][0]
    assert line["estimated_grams"] is None and line["status"] == "unconfirmed"
    assert not tool.execute(region="上海", activities=[TRIP, event], receipts=[]).success
    for receipts in ([dict(RECEIPT, region="广东")], [RECEIPT, dict(RECEIPT, id="r3")],
                     [RECEIPT, dict(RECEIPT, grams=999)]):
        assert not tool.execute(region="上海", activities=[TRIP], receipts=receipts).success
    assert not tool.execute(region="未知", activities=[TRIP], receipts=[]).success
