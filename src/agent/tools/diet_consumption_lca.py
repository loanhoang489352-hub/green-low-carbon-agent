"""Consumption scenarios. Keep reported product factors separate from food proxies."""
from decimal import Decimal

from ._lifestyle_inputs import LifestyleCalculator, fields, label, number, rows


_FOOD_SOURCE = "https://doi.org/10.3389/fsufs.2025.1502264"  # Table 1, CFLCAD groups
_FOOD_METHOD = "https://doi.org/10.17632/37jnjbt454.4"
_APPLE_SOURCE = "https://www.apple.com/environment/pdf/Apple_Environmental_Progress_Report_2026.pdf#page=78"
_GROUPS = {
    "谷物": ("1.016", "米饭 面条 馒头"),
    "薯类": ("0.291", "土豆 红薯"),
    "豆类": ("0.832", "黄豆 大豆 红豆"),
    "蔬菜": ("0.266", "白菜 番茄 西红柿 青菜"),
    "水果": ("0.353", "苹果 香蕉"),
    "畜肉": ("5.134", "猪肉 牛肉 羊肉"),
    "禽肉": ("3.784", "鸡肉 鸭肉"),
    "奶类": ("1.297", "牛奶 酸奶"),
    "蛋类": ("2.890", "鸡蛋 鸭蛋"),
    "水产品": ("7.029", "鱼肉 虾"),
}
_FOODS = {alias: group for group, (_, aliases) in _GROUPS.items() for alias in [group, *aliases.split()]}
_PRODUCTS = {
    "iPhone 16 128GB": 56, "iPhone 16 256GB": 61, "iPhone 16 512GB": 74,
    "iPhone 16 Plus 128GB": 60, "iPhone 16 Plus 256GB": 64, "iPhone 16 Plus 512GB": 77,
}
_ITEM = "每项 name、quantity、unit（g/kg/台/件）。自定义需每 kg 或每件的 factor_kgco2e、source、boundary"


def _line(row):
    fields(row, {"name", "quantity", "unit", "factor_kgco2e", "source", "boundary"})
    name = label(row.get("name"), "name")
    quantity = number(row.get("quantity"), "quantity", positive=True)
    unit = label(row.get("unit"), "unit")
    if unit not in ("kg", "g", "台", "件"):
        raise ValueError("请用食用重量 g/kg 或数量 台/件，不能直接使用金额、体积或份数")
    if unit == "g":
        quantity, unit = quantity / 1000, "kg"
    if unit != "kg" and quantity != int(quantity):
        raise ValueError("消费品数量需为整件")

    if {"factor_kgco2e", "source", "boundary"}.intersection(row):
        factor = number(row.get("factor_kgco2e"), "factor_kgco2e", positive=True)
        source = label(row.get("source"), "source", 240)
        boundary = label(row.get("boundary"), "boundary", 120)
        basis = "用户提供，未独立核验"
    elif name in _FOODS and unit == "kg":
        group = _FOODS[name]
        factor = Decimal(_GROUPS[group][0])
        source = _FOOD_SOURCE
        boundary = "中国食物从生产到食用，含损耗及制备"
        basis = f"{group}组均值代理，具体食物可能偏离"
    elif name in _PRODUCTS and unit == "台":
        factor = Decimal(_PRODUCTS[name])
        source = _APPLE_SOURCE
        boundary = "厂商全球产品生命周期，含使用及报废"
        basis = "Apple 2026 环境进展报告第 78 页，按型号容量"
    else:
        raise ValueError("名称或单位无匹配。请核实食材或具体型号，或提供同单位因子、来源与边界")

    total = quantity * factor
    return total, {
        "name": name, "quantity": float(quantity), "unit": unit, "factor_kgco2e": float(factor),
        "source": source, "boundary": boundary, "basis": basis, "kgco2e": float(total),
    }


def _scenario(records):
    if not records:
        raise ValueError("请提供至少一项有明确单位的食材或商品")
    totals, lines = zip(*(_line(row) for row in records))
    units = {(line["unit"], line["boundary"]) for line in lines}
    return sum(totals), units, list(lines)


class DietConsumptionLcaTool(LifestyleCalculator):
    name = "diet_consumption_lca"
    description = "估算饮食和商品生命周期碳足迹，比较两组消费情景。内置中国食物组均值与指定型号手机因子。"
    parameters = [
        rows("items", _ITEM, limit=40),
        rows("alternatives", "完整替代清单。" + _ITEM, required=False, limit=40),
    ]

    def calculate(self, items, alternatives=None):
        total, units, lines = _scenario(items)
        result = {
            "items": lines, "total_kgco2e": float(total),
            "scope": "情景估算。合计不代表实测减排，等重替换不代表营养等价。",
        }
        if alternatives is not None:
            other, other_units, replacements = _scenario(alternatives)
            comparable = units == other_units and len(units) == 1
            result.update(alternatives=replacements, alternative_kgco2e=float(other),
                          difference_kgco2e=float(total - other) if comparable else None,
                          comparison="原方案减替代方案，仅比较所列用量" if comparable
                          else "单位或系统边界混杂，请拆分为同口径方案后比较")
        if any(line["source"] == _FOOD_SOURCE for line in lines + result.get("alternatives", [])):
            result["food_method"] = _FOOD_METHOD
        return result
