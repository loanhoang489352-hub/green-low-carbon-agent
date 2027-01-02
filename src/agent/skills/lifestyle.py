"""First-party, read-only lifestyle skills. The same tools serve chat and /skill."""
import json
from pathlib import Path

from agent.tools.base import ToolResult
from agent.tools.diet_consumption_lca import DietConsumptionLcaTool
from agent.tools.ev_and_smart_home_scheduler import EvAndSmartHomeSchedulerTool
from agent.tools.household_energy_budget import HouseholdEnergyBudgetTool

from .skill import Skill, SkillContext


class _CalculatorSkill(Skill):
    category = "lifestyle"

    @property
    def tools(self):
        return [self.calculator()]

    def write_skill_md(self, base_dir=None):
        # PluginAPI.register_skill invokes this hook on every server startup.
        if base_dir is None:
            return Path(__file__).resolve().parents[3] / "skills" / self.name.replace("_", "-") / "SKILL.md"
        return super().write_skill_md(base_dir)

    def execute(self, context: SkillContext) -> ToolResult:
        args = context.metadata.get("arguments")
        if args is None:
            try:
                args = json.loads(context.message)
            except (ValueError, TypeError, RecursionError):
                args = None
        allowed = {p["name"] for p in self.calculator.parameters}
        if not isinstance(args, dict) or set(args).difference(allowed):
            hint = f"请提供 JSON 参数，或在聊天中说明{self.inputs}。"
            return ToolResult(success=False, error=hint, data={"summary": hint})
        result = self.calculator().execute(**args)
        if not result.success:
            result.data = {"summary": result.error}
        return result


class LowCarbonDietConsumptionSkill(_CalculatorSkill):
    name = "low_carbon_diet_consumption"
    name_cn = "饮食与消费碳足迹"
    description = "按食用量或商品型号估算生命周期碳足迹，比较原清单与替代清单。"
    when_to_use = "饮食碳足迹 / 食材碳排 / 商品碳足迹 / 低碳饮食 / 食品替代 / 消费碳排"
    calculator = DietConsumptionLcaTool
    allowed_tools = [calculator.name]
    inputs = "食材的食用重量、商品的型号和数量，以及希望比较的替代方案"


class EvAndSmartHomeSchedulerSkill(_CalculatorSkill):
    name = "ev_and_smart_home_scheduler"
    name_cn = "电车与家电分时调度"
    description = "按本地电价、光伏时段与功率余量安排连续运行的充电和家电计划。"
    when_to_use = "谷电充电 / 电车充电计划 / 智能家居调度 / 家电定时 / 光伏充电 / 峰谷调度"
    calculator = EvAndSmartHomeSchedulerTool
    allowed_tools = [calculator.name]
    inputs = "电价时段、功率余量和设备功率、需电量及可运行时间"


class HouseholdEnergyBudgetSkill(_CalculatorSkill):
    name = "household_energy_budget"
    name_cn = "家庭能源协作预算"
    description = "合并成员自愿提供的匿名用量打卡，核对月度电水气目标、缺报和异常用量。"
    when_to_use = "家庭能源预算 / 水电气预算 / 家庭协作打卡 / 用电预算 / 家庭用量复盘"
    calculator = HouseholdEnergyBudgetTool
    allowed_tools = [calculator.name]
    inputs = "统计月份、截止日期、家庭电水气目标及成员匿名增量打卡"


SKILLS = [LowCarbonDietConsumptionSkill, EvAndSmartHomeSchedulerSkill, HouseholdEnergyBudgetSkill]
