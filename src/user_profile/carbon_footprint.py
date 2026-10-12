"""Compatibility calculator backed by evidence-aware, shared carbon accounting.

Unknown activities remain recorded without invented quantities. Actual emissions
and avoided emissions are different metrics and are never netted or graded.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from carbon.accounting import (
    ELECTRICITY_CO2_BOUNDARY,
    calculate_electricity_emission as shared_electricity_emission,
    quantify_behavior,
)


@dataclass
class CarbonEmission:
    category: str
    action: str
    amount: Optional[float]
    unit: str
    date: str
    details: Dict[str, Any]
    quantification: Dict[str, Any] = field(default_factory=dict)


class CarbonFootprintCalculator:
    """Preserve legacy entry points while separating accounting boundaries."""

    # Action names are retained for compatibility; these are not factor tables.
    EMISSION_FACTORS = {
        "出行": dict.fromkeys(("私家车(汽油)", "私家车(柴油)", "私家车(电动车)",
                             "出租车", "网约车", "摩托车", "公交车", "地铁",
                             "高铁", "飞机(国内)", "飞机(国际)", "步行", "骑行")),
        "用电": dict.fromkeys(("照明", "空调", "电视", "冰箱", "洗衣机", "厨房电器", "其他")),
        "饮食": dict.fromkeys(("牛肉", "羊肉", "猪肉", "禽肉", "鱼类", "蛋类",
                             "奶制品", "大米", "面粉", "蔬菜", "水果", "坚果")),
        "消费": dict.fromkeys(("服装", "电子产品", "日用品", "书籍", "家具")),
    }
    REDUCTION_ACTIONS = {
        "公共交通": {"替代": "需确认实际替代方式"},
        "步行/骑行": {"替代": "需确认实际替代方式"},
        "拼车": {"替代": "需确认人数与原出行方式"},
        "素食一天": {"替代": "需确认食物种类、重量与基线"},
        "空调调低1度": {"替代": "需确认季节、设备与实际能耗"},
        "空调调高1度": {"替代": "需确认季节、设备与实际能耗"},
        "随手关灯": {"替代": "需确认节电量"},
        "自带水杯": {"替代": "需确认使用和替代产品"},
        "自带购物袋": {"替代": "需确认使用和替代产品"},
        "双面打印": {"替代": "需确认纸张与基线"},
        "electricity": {"替代": "明确的同周期用电基线"},
        "省电": {"替代": "明确的同周期用电基线"},
        "节电": {"替代": "明确的同周期用电基线"},
    }

    def __init__(self):
        self.records: List[CarbonEmission] = []
        self.reduction_records: List[Dict[str, Any]] = []

    def calculate_travel_emission(
        self, distance: float, vehicle_type: str, details: Dict = None,
    ) -> Optional[float]:
        return quantify_behavior(vehicle_type, distance, details)["actual_emission_kg"]

    def calculate_electricity_emission(
        self, kwh: float, city_or_province: Optional[str] = None,
        boundary: str = ELECTRICITY_CO2_BOUNDARY,
    ) -> float:
        return shared_electricity_emission(kwh, city_or_province, boundary)

    def calculate_diet_emission(
        self, food_type: str, weight: float, details: Dict = None,
    ) -> Optional[float]:
        return quantify_behavior("food", weight, details)["actual_emission_kg"]

    def calculate_consumption_emission(
        self, category: str, cost: float, details: Dict = None,
    ) -> Optional[float]:
        return quantify_behavior("purchase", cost, details)["actual_emission_kg"]

    def record_action(
        self, category: str, action: str, value: float, unit: str = "次", details: Dict = None,
    ) -> CarbonEmission:
        behavior = {"用电": "electricity_consumption", "饮食": "food",
                    "消费": "purchase"}.get(category, action)
        quantification = quantify_behavior(behavior, value, details)
        record = CarbonEmission(
            category=category, action=action, amount=quantification["actual_emission_kg"],
            unit=unit, date=datetime.now().strftime("%Y-%m-%d"),
            details=dict(details or {}), quantification=quantification,
        )
        self.records.append(record)
        return record

    def record_reduction(self, action: str, value: float = 1.0, details: Dict = None) -> Dict:
        quantification = quantify_behavior(action, value, details)
        record = {
            "action": action, "value": value,
            "减排量": quantification["avoided_emission_kg"],
            "date": datetime.now().strftime("%Y-%m-%d"),
            "替代行为": self.REDUCTION_ACTIONS.get(action, {}).get("替代", ""),
            "quantification": quantification,
        }
        self.reduction_records.append(record)
        return record

    @staticmethod
    def _cutoff(days: int) -> str:
        return (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")

    @staticmethod
    def _known_total(values) -> Optional[float]:
        known = [value for value in values if value is not None]
        return round(sum(known), 8) if known else None

    def get_total_emission(self, days: int = 30) -> Optional[float]:
        """Completed CO2 estimates for one boundary; mixed scopes remain unknown."""
        cutoff = self._cutoff(days)
        return self._single_boundary_total(self._completed(self._assessments(cutoff)), "actual_emission_kg", "CO2")

    def get_total_reduction(self, days: int = 30) -> Optional[float]:
        """Estimated avoided CO2, including negative values when usage increases."""
        cutoff = self._cutoff(days)
        return self._single_boundary_total(self._completed(self._assessments(cutoff)), "avoided_emission_kg", "CO2")

    def _assessments(self, cutoff: str) -> List[Dict[str, Any]]:
        return [record.quantification for record in self.records if record.date >= cutoff] + [
            record["quantification"] for record in self.reduction_records if record["date"] >= cutoff
        ]

    @staticmethod
    def _completed(assessments):
        return [assessment for assessment in assessments if assessment.get("evidence_level") != "planned"]

    @classmethod
    def _single_boundary_total(cls, assessments, metric: str, gas: str) -> Optional[float]:
        scopes = {}
        for assessment in assessments:
            amount = assessment.get(metric)
            boundary = assessment.get("boundary")
            if assessment.get("gas") != gas or amount is None or not boundary:
                continue
            scopes.setdefault(boundary, []).append(amount)
        if len(scopes) != 1:
            return None
        return cls._known_total(next(iter(scopes.values())))

    @classmethod
    def _boundary_totals(cls, assessments):
        totals = {}
        for assessment in assessments:
            boundary = assessment.get("boundary")
            if not boundary:
                continue
            key = f"{assessment['gas']}:{boundary}"
            bucket = totals.setdefault(key, {
                "gas": assessment["gas"], "unit": assessment["unit"], "boundary": boundary,
                "actual_emission_kg": [], "avoided_emission_kg": [],
            })
            for metric in ("actual_emission_kg", "avoided_emission_kg"):
                bucket[metric].append(assessment.get(metric))
        for bucket in totals.values():
            for metric in ("actual_emission_kg", "avoided_emission_kg"):
                bucket[metric] = cls._known_total(bucket[metric])
        return totals

    def get_category_breakdown(self, days: int = 30) -> Dict[str, Optional[float]]:
        cutoff = self._cutoff(days)
        categories: Dict[str, List[Dict[str, Any]]] = {}
        for record in self.records:
            if (record.date >= cutoff and record.quantification.get("gas") == "CO2"
                    and record.quantification.get("evidence_level") != "planned"):
                categories.setdefault(record.category, []).append(record.quantification)
        return {category: self._single_boundary_total(values, "actual_emission_kg", "CO2")
                for category, values in categories.items()}

    def get_monthly_report(self) -> Dict[str, Any]:
        """Separate quantities by gas/boundary; no unsupported national rankings."""
        cutoff = self._cutoff(30)
        assessments = self._assessments(cutoff)
        completed = self._completed(assessments)
        planned = [assessment for assessment in assessments if assessment.get("evidence_level") == "planned"]
        by_boundary = self._boundary_totals(completed)
        planned_by_boundary = self._boundary_totals(planned)
        return {
            "period": "近30天",
            "总排放_kg_CO2": self.get_total_emission(30),
            "总减排_kg_CO2": self.get_total_reduction(30),
            "分类排放": self.get_category_breakdown(30),
            "totals_by_boundary": by_boundary,
            "planned_totals_by_boundary": planned_by_boundary,
            "planned_emission_kg": {gas: self._single_boundary_total(planned, "actual_emission_kg", gas)
                                    for gas in ("CO2", "CO2e")},
            "planned_avoided_emission_kg": {gas: self._single_boundary_total(planned, "avoided_emission_kg", gas)
                                            for gas in ("CO2", "CO2e")},
            "planned_record_count": len(planned),
            "record_count": len(assessments),
            "unquantified_count": sum(a["status"] == "unquantified" for a in assessments),
            "status": "estimated" if any(a["status"] == "estimated" for a in completed) else "unquantified",
            "note": "计划单列，排放和相对基线的避免排放分别展示；同气体多边界不给出混合合计；估算不代表核证减排或碳信用。",
        }

    def get_suggestions(self) -> List[Dict[str, str]]:
        """Qualitative suggestions without fabricated reduction potentials."""
        recommendations = {
            "出行": "确认出行距离、方式和替代方式，再核对适用交通方法学。",
            "饮食": "记录食物类型与重量，核对适用生命周期数据后再估算。",
            "用电": "记录同周期基线和实际用电量，查看适用区域与年份的电力因子。",
            "消费": "优先减少不必要消费；产品减排需要可追溯生命周期数据。",
        }
        return [
            {"category": category, "action": recommendations[category], "difficulty": "easy"}
            for category in self.get_category_breakdown() if category in recommendations
        ]

    @classmethod
    def get_available_actions(cls) -> Dict[str, List[str]]:
        return {category: list(actions) for category, actions in cls.EMISSION_FACTORS.items()}

    @classmethod
    def get_reduction_actions(cls) -> Dict[str, str]:
        return {action: info["替代"] for action, info in cls.REDUCTION_ACTIONS.items()}
