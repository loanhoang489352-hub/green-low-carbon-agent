"""M5: Low-Carbon Diet LCA, Gentle Weekly Swap Solver & Medical Disclaimer Guardrail.

Provides:
- ``MEDICAL_DISCLAIMER``: immutable non-medical disclaimer always attached to outputs
  and protected against caller override attempts.
- ``FORBIDDEN_MEDICAL_TERMS`` / ``FORBIDDEN_BLAME_TERMS`` and ``check_diet_guardrails(text)``.
- ``CHINESE_FOOD_LCA_7CAT``: 7 Chinese household food categories with LCA emission
  intervals (kgCO2e/kg), protein density (g/100g edible portion), functional unit
  (``"100g 可食部"``), boundary note explicitly stating equal weight != nutritional
  equivalence, and ``is_group_average=True``.
- ``plan_gentle_diet_swaps(...)`` and ``LowCarbonDietTool(BaseTool)`` (``name="low_carbon_diet"``):
  * Hard weekly swap cap ``1 <= swaps_per_week <= 2`` (never forces full-week vegan).
  * Hard allergen / dietary exclusion filter.
  * Protein adequacy floor ``swap_protein_g >= max(20.0, 0.85 * orig_protein_g)``.
  * Strict carbon reduction filter (``swap_high < orig_low`` / ``min_saving_kg > 0``).
  * Exact benchmark: 150g beef rice bowl (44.25g protein, floor 37.61g) -> 100g chicken
    + 100g firm tofu (北豆腐) + rice (45.25g protein >= 37.61g), single-meal saving
    [2.80, 6.25] kgCO2e, weekly saving (K=2) [5.60, 12.50] kgCO2e.
"""
from __future__ import annotations

import copy
import math
from numbers import Real
import threading
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from agent.tools.base import BaseTool, ToolResult

# Immutable non-medical disclaimer (always attached and never overridable by caller kwargs)
MEDICAL_DISCLAIMER: str = (
    "本建议仅用于日常低碳饮食参考，不构成医学诊断、临床营养处方或药物替代建议；"
    "孕产妇、慢性病患者及特殊营养需求人群请遵医嘱。"
)

FORBIDDEN_MEDICAL_TERMS: Tuple[str, ...] = (
    "治疗",
    "临床处方",
    "替代药物",
    "治愈",
    "停药",
    "药效",
)

FORBIDDEN_BLAME_TERMS: Tuple[str, ...] = (
    "偷懒",
    "不环保可耻",
    "罪恶感",
    "强制全素",
    "必须吃素",
)

MIN_SWAPS_PER_WEEK: int = 1
MAX_SWAPS_PER_WEEK: int = 2
MIN_ABSOLUTE_PROTEIN_G: float = 20.0
PROTEIN_RETENTION_RATIO: float = 0.85

_DEFAULT_BOUNDARY_NOTE: str = (
    "中国家庭食物从生产到食用阶段（含损耗与加工代理）组均值区间；"
    "仅作情景估算，等重替换不代表营养等价。"
)

_LCA_SOURCE_NOTE: str = (
    "CFLCAD (Frontiers in Sustainable Food Systems, 2025) & Poore & Nemecek (Science, 2018) 区间校准"
)

CHINESE_FOOD_LCA_7CAT: Dict[str, Dict[str, Any]] = {
    "beef_lamb": {
        "label_zh": "牛羊肉",
        "kg_co2e_per_kg_low": 25.0,
        "kg_co2e_per_kg_high": 45.0,
        "protein_g_per_100g": 26.0,
        "functional_unit": "100g 可食部",
        "boundary_note": _DEFAULT_BOUNDARY_NOTE,
        "is_group_average": True,
        "allergen_tags": (),
        "exclusion_tags": ("beef", "lamb", "red_meat", "meat", "牛肉", "羊肉", "牛羊肉"),
        "source": _LCA_SOURCE_NOTE,
    },
    "pork": {
        "label_zh": "猪肉",
        "kg_co2e_per_kg_low": 6.0,
        "kg_co2e_per_kg_high": 11.0,
        "protein_g_per_100g": 20.0,
        "functional_unit": "100g 可食部",
        "boundary_note": _DEFAULT_BOUNDARY_NOTE,
        "is_group_average": True,
        "allergen_tags": (),
        "exclusion_tags": ("pork", "red_meat", "meat", "猪肉"),
        "source": _LCA_SOURCE_NOTE,
    },
    "poultry": {
        "label_zh": "禽肉",
        "kg_co2e_per_kg_low": 4.0,
        "kg_co2e_per_kg_high": 7.5,
        "protein_g_per_100g": 28.0,
        "functional_unit": "100g 可食部",
        "boundary_note": _DEFAULT_BOUNDARY_NOTE,
        "is_group_average": True,
        "allergen_tags": (),
        "exclusion_tags": ("poultry", "chicken", "meat", "禽肉", "鸡肉", "鸭肉"),
        "source": _LCA_SOURCE_NOTE,
    },
    "seafood": {
        "label_zh": "水产品",
        "kg_co2e_per_kg_low": 4.5,
        "kg_co2e_per_kg_high": 10.0,
        "protein_g_per_100g": 20.0,
        "functional_unit": "100g 可食部",
        "boundary_note": _DEFAULT_BOUNDARY_NOTE,
        "is_group_average": True,
        "allergen_tags": ("seafood",),
        "exclusion_tags": ("seafood", "fish", "shrimp", "水产", "海鲜", "鱼", "虾"),
        "source": _LCA_SOURCE_NOTE,
    },
    "eggs_dairy": {
        "label_zh": "蛋奶类",
        "kg_co2e_per_kg_low": 2.0,
        "kg_co2e_per_kg_high": 4.5,
        "protein_g_per_100g": 13.0,
        "functional_unit": "100g 可食部",
        "boundary_note": _DEFAULT_BOUNDARY_NOTE,
        "is_group_average": True,
        "allergen_tags": ("eggs", "dairy"),
        "exclusion_tags": ("eggs", "dairy", "蛋", "鸡蛋", "奶", "牛奶"),
        "source": _LCA_SOURCE_NOTE,
    },
    "legumes_tofu": {
        "label_zh": "豆类与豆制品",
        "kg_co2e_per_kg_low": 1.0,
        "kg_co2e_per_kg_high": 2.0,
        "protein_g_per_100g": 12.0,
        "functional_unit": "100g 可食部",
        "boundary_note": _DEFAULT_BOUNDARY_NOTE,
        "is_group_average": True,
        "allergen_tags": ("soy",),
        "exclusion_tags": ("soy", "tofu", "legumes", "大豆", "豆制品", "豆腐", "北豆腐"),
        "source": _LCA_SOURCE_NOTE,
    },
    "grains_veg_fruit": {
        "label_zh": "谷物蔬果",
        "kg_co2e_per_kg_low": 0.3,
        "kg_co2e_per_kg_high": 1.2,
        "protein_g_per_100g": 2.625,
        "functional_unit": "100g 可食部",
        "boundary_note": _DEFAULT_BOUNDARY_NOTE,
        "is_group_average": True,
        "allergen_tags": (),
        "exclusion_tags": ("grains", "veg", "fruit", "谷物", "米饭", "蔬菜", "水果"),
        "source": _LCA_SOURCE_NOTE,
    },
}

# Canonical tag normalization for allergens and dietary exclusions
_TAG_ALIASES: Dict[str, str] = {
    "soy": "soy",
    "soybean": "soy",
    "soya": "soy",
    "tofu": "soy",
    "legumes": "soy",
    "legumes_tofu": "soy",
    "大豆": "soy",
    "黄豆": "soy",
    "豆制品": "soy",
    "豆类": "soy",
    "豆腐": "soy",
    "北豆腐": "soy",
    "南豆腐": "soy",
    "seafood": "seafood",
    "fish": "seafood",
    "shrimp": "seafood",
    "shellfish": "seafood",
    "水产": "seafood",
    "水产品": "seafood",
    "海鲜": "seafood",
    "鱼": "seafood",
    "鱼肉": "seafood",
    "虾": "seafood",
    "贝类": "seafood",
    "egg": "eggs",
    "eggs": "eggs",
    "蛋": "eggs",
    "鸡蛋": "eggs",
    "鸭蛋": "eggs",
    "蛋类": "eggs",
    "dairy": "dairy",
    "milk": "dairy",
    "yogurt": "dairy",
    "cheese": "dairy",
    "奶": "dairy",
    "奶类": "dairy",
    "牛奶": "dairy",
    "酸奶": "dairy",
    "乳制品": "dairy",
    "peanut": "peanuts",
    "peanuts": "peanuts",
    "花生": "peanuts",
    "pork": "pork",
    "猪肉": "pork",
    "猪": "pork",
    "beef": "beef",
    "beef_lamb": "beef",
    "牛肉": "beef",
    "牛羊肉": "beef",
    "lamb": "lamb",
    "mutton": "lamb",
    "羊肉": "lamb",
    "poultry": "poultry",
    "chicken": "poultry",
    "duck": "poultry",
    "禽肉": "poultry",
    "鸡肉": "poultry",
    "鸡胸肉": "poultry",
    "鸭肉": "poultry",
    "red_meat": "red_meat",
    "红肉": "red_meat",
    "meat": "meat",
    "肉类": "meat",
}

_CATEGORY_ALIASES: Dict[str, str] = {
    "beef_lamb": "beef_lamb",
    "beef": "beef_lamb",
    "lamb": "beef_lamb",
    "牛肉": "beef_lamb",
    "羊肉": "beef_lamb",
    "牛羊肉": "beef_lamb",
    "pork": "pork",
    "猪肉": "pork",
    "poultry": "poultry",
    "chicken": "poultry",
    "duck": "poultry",
    "鸡肉": "poultry",
    "鸡胸肉": "poultry",
    "鸭肉": "poultry",
    "禽肉": "poultry",
    "seafood": "seafood",
    "fish": "seafood",
    "shrimp": "seafood",
    "鱼": "seafood",
    "鱼肉": "seafood",
    "虾": "seafood",
    "水产": "seafood",
    "水产品": "seafood",
    "eggs_dairy": "eggs_dairy",
    "egg": "eggs_dairy",
    "eggs": "eggs_dairy",
    "milk": "eggs_dairy",
    "dairy": "eggs_dairy",
    "鸡蛋": "eggs_dairy",
    "蛋类": "eggs_dairy",
    "牛奶": "eggs_dairy",
    "酸奶": "eggs_dairy",
    "蛋奶类": "eggs_dairy",
    "legumes_tofu": "legumes_tofu",
    "tofu": "legumes_tofu",
    "soy": "legumes_tofu",
    "豆腐": "legumes_tofu",
    "北豆腐": "legumes_tofu",
    "豆制品": "legumes_tofu",
    "豆类": "legumes_tofu",
    "豆类与豆制品": "legumes_tofu",
    "grains_veg_fruit": "grains_veg_fruit",
    "rice": "grains_veg_fruit",
    "grains": "grains_veg_fruit",
    "米饭": "grains_veg_fruit",
    "主食": "grains_veg_fruit",
    "蔬菜": "grains_veg_fruit",
    "水果": "grains_veg_fruit",
    "谷物蔬果": "grains_veg_fruit",
}


def check_diet_guardrails(text: str) -> Dict[str, Any]:
    """Scan text for forbidden clinical/medical claims and blame/shaming terms."""
    content = str(text or "")
    medical_hits = [term for term in FORBIDDEN_MEDICAL_TERMS if term in content]
    blame_hits = [term for term in FORBIDDEN_BLAME_TERMS if term in content]
    violations = medical_hits + blame_hits
    return {
        "passed": len(violations) == 0,
        "medical_hits": medical_hits,
        "blame_hits": blame_hits,
        "violations": violations,
    }


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    return math.isfinite(float(value))


def _normalize_tags(values: Optional[Sequence[str]]) -> Set[str]:
    result: Set[str] = set()
    if not values:
        return result
    if isinstance(values, str):
        values = [values]
    for raw in values:
        token = str(raw or "").strip().lower()
        if not token:
            continue
        result.add(token)
        mapped = _TAG_ALIASES.get(token)
        if mapped:
            result.add(mapped)
    return result


def _resolve_category(raw_category: Optional[str], name: str = "") -> str:
    for candidate in (raw_category, name):
        key = str(candidate or "").strip().lower()
        if not key:
            continue
        if key in CHINESE_FOOD_LCA_7CAT:
            return key
        if key in _CATEGORY_ALIASES:
            return _CATEGORY_ALIASES[key]
    raise ValueError(f"未知食材分类：{raw_category or name!r}，请使用 7 大类标准分类或常见中文食材名")


_CANONICAL_ALLERGEN_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "peanuts": ("peanut", "peanuts", "peanut_sauce", "花生"),
    "soy": ("soy", "soybean", "soya", "tofu", "大豆", "黄豆", "豆制品", "豆腐", "北豆腐", "南豆腐", "酱油"),
    "seafood": ("seafood", "fish", "shrimp", "shellfish", "水产", "海鲜", "鱼肉", "虾", "贝类"),
    "eggs": ("egg", "eggs", "鸡蛋", "鸭蛋", "蛋类"),
    "dairy": ("dairy", "milk", "yogurt", "cheese", "牛奶", "酸奶", "乳制品", "奶酪"),
    "pork": ("pork", "猪肉"),
    "beef": ("beef", "牛肉"),
    "lamb": ("lamb", "mutton", "羊肉"),
    "poultry": ("poultry", "chicken", "duck", "鸡肉", "鸡胸肉", "鸭肉", "禽肉"),
}


def _extract_free_text(obj: Any) -> str:
    """Recursively extract string fields (including sauce/seasoning/ingredients/notes) for allergen scanning."""
    parts: List[str] = []
    if isinstance(obj, str):
        parts.append(obj)
    elif isinstance(obj, Mapping):
        for k, v in obj.items():
            if k in ("medical_disclaimer",):
                continue
            if isinstance(v, (str, Mapping, list, tuple, set)):
                parts.append(_extract_free_text(v))
    elif isinstance(obj, (list, tuple, set)):
        for elem in obj:
            parts.append(_extract_free_text(elem))
    return " ".join(p for p in parts if p)


def _find_hidden_allergen_hits(obj: Any, blocked_tags: Set[str]) -> Set[str]:
    """Detect allergens hidden inside sauces, condiments, ingredients, notes, or titles."""
    if not blocked_tags:
        return set()
    haystack = _extract_free_text(obj).lower()
    if not haystack:
        return set()
    hits: Set[str] = set()
    for tag in blocked_tags:
        if tag and tag in haystack:
            hits.add(tag)
        for kw in _CANONICAL_ALLERGEN_KEYWORDS.get(tag, ()):
            if kw in haystack:
                hits.add(tag)
                break
    return hits


def _item_tags(item: Mapping[str, Any]) -> Set[str]:
    cat = item["category"]
    cat_meta = CHINESE_FOOD_LCA_7CAT[cat]
    tags: Set[str] = set()
    tags.add(cat)
    name = str(item.get("name") or "").strip().lower()
    if name:
        tags.add(name)
        mapped = _TAG_ALIASES.get(name)
        if mapped:
            tags.add(mapped)
    # Explicit per-item tags take precedence over coarse category tags when provided
    explicit_allergens = item.get("allergen_tags")
    if explicit_allergens is not None:
        tags.update(_normalize_tags(explicit_allergens))
    else:
        tags.update(_normalize_tags(cat_meta.get("allergen_tags", ())))
    explicit_exclusions = item.get("exclusion_tags")
    if explicit_exclusions is not None:
        tags.update(_normalize_tags(explicit_exclusions))
    else:
        tags.update(_normalize_tags(cat_meta.get("exclusion_tags", ())))
    return tags


def _normalize_meal_item(raw: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError("食材条目必须为字典对象")
    name = str(raw.get("name") or raw.get("category") or "").strip()
    category = _resolve_category(raw.get("category"), name)
    grams = raw.get("grams")
    if not _is_finite_number(grams) or float(grams) <= 0:
        raise ValueError(f"食材 {name or category!r} 的重量 grams 必须为正数")
    grams_f = float(grams)
    cat_meta = CHINESE_FOOD_LCA_7CAT[category]
    protein_per_100g = raw.get("protein_g_per_100g")
    if protein_per_100g is None:
        protein_per_100g_f = float(cat_meta["protein_g_per_100g"])
    elif _is_finite_number(protein_per_100g) and float(protein_per_100g) >= 0:
        protein_per_100g_f = float(protein_per_100g)
    else:
        raise ValueError(f"食材 {name or category!r} 的 protein_g_per_100g 非法")

    kg = grams_f / 1000.0
    low_kg = kg * float(cat_meta["kg_co2e_per_kg_low"])
    high_kg = kg * float(cat_meta["kg_co2e_per_kg_high"])
    protein_g = (grams_f / 100.0) * protein_per_100g_f

    normalized: Dict[str, Any] = {
        "name": name or cat_meta["label_zh"],
        "category": category,
        "category_label_zh": cat_meta["label_zh"],
        "grams": round(grams_f, 2),
        "functional_unit": cat_meta["functional_unit"],
        "is_group_average": bool(cat_meta["is_group_average"]),
        "protein_g_per_100g": protein_per_100g_f,
        "protein_g": round(protein_g, 4),
        "carbon_low_kg_co2e": round(low_kg, 4),
        "carbon_high_kg_co2e": round(high_kg, 4),
    }
    if "allergen_tags" in raw:
        normalized["allergen_tags"] = tuple(raw["allergen_tags"])
    if "exclusion_tags" in raw:
        normalized["exclusion_tags"] = tuple(raw["exclusion_tags"])
    for extra_key in ("sauce", "seasonings", "condiments", "ingredients", "notes"):
        if extra_key in raw and raw[extra_key] is not None:
            normalized[extra_key] = copy.deepcopy(raw[extra_key])
    return normalized


def _parse_original_meal(original_meal: Optional[Mapping[str, Any]]) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Return (meal_name, replaceable_items, shared_staple_items)."""
    if original_meal is None:
        raw_meal: Mapping[str, Any] = {
            "name": "150g 牛肉盖饭",
            "items": [
                {"name": "牛肉", "category": "beef_lamb", "grams": 150.0},
                {"name": "米饭", "category": "grains_veg_fruit", "grams": 200.0},
            ],
        }
    elif isinstance(original_meal, Mapping):
        raw_meal = original_meal
    else:
        raise ValueError("original_meal 必须为字典对象或 None")

    meal_name = str(raw_meal.get("name") or "当前餐次").strip()
    raw_items = raw_meal.get("items")
    if raw_items is None:
        # Shorthand support: {"category": "beef_lamb", "grams": 150, "side_grams": 200}
        cat = raw_meal.get("category", "beef_lamb")
        grams = raw_meal.get("grams", 150.0)
        items_list: List[Dict[str, Any]] = [
            {"name": str(raw_meal.get("main_name") or cat), "category": cat, "grams": grams}
        ]
        side_grams = raw_meal.get("side_grams", 200.0)
        if _is_finite_number(side_grams) and float(side_grams) > 0:
            items_list.append(
                {
                    "name": str(raw_meal.get("side_name") or "米饭"),
                    "category": raw_meal.get("side_category", "grains_veg_fruit"),
                    "grams": float(side_grams),
                }
            )
        raw_items = items_list

    if not isinstance(raw_items, Sequence) or len(raw_items) == 0:
        raise ValueError("original_meal.items 不能为空")

    normalized_items = [_normalize_meal_item(it) for it in raw_items]
    replaceable = [it for it in normalized_items if it["category"] != "grains_veg_fruit"]
    shared_staples = [it for it in normalized_items if it["category"] == "grains_veg_fruit"]
    if not replaceable:
        # If the meal only contains grains/veg/fruit, treat all items as replaceable
        replaceable = normalized_items
        shared_staples = []
    return meal_name, replaceable, shared_staples


def _default_candidate_templates(replaceable_grams: float) -> List[Dict[str, Any]]:
    """Build gentle, practical Chinese household protein-swap candidate templates."""
    scale = max(0.5, replaceable_grams / 150.0)
    return [
        {
            "swap_id": "poultry_tofu_half_half",
            "title": "鸡肉+北豆腐双蛋白温和替换",
            "friction_rank": 1,
            "items": [
                {
                    "name": "鸡肉",
                    "category": "poultry",
                    "grams": round(100.0 * scale, 2),
                    "allergen_tags": (),
                    "exclusion_tags": ("poultry", "chicken", "meat", "禽肉", "鸡肉"),
                },
                {
                    "name": "北豆腐",
                    "category": "legumes_tofu",
                    "grams": round(100.0 * scale, 2),
                    "allergen_tags": ("soy",),
                    "exclusion_tags": ("soy", "tofu", "legumes", "大豆", "豆制品", "豆腐", "北豆腐"),
                },
            ],
        },
        {
            "swap_id": "poultry_lean",
            "title": "禽肉替代红肉",
            "friction_rank": 2,
            "items": [
                {
                    "name": "鸡胸肉",
                    "category": "poultry",
                    "grams": round(150.0 * scale, 2),
                    "allergen_tags": (),
                    "exclusion_tags": ("poultry", "chicken", "meat", "禽肉", "鸡肉", "鸡胸肉"),
                },
            ],
        },
        {
            "swap_id": "poultry_egg_combo",
            "title": "鸡肉+鸡蛋组合替换",
            "friction_rank": 3,
            "items": [
                {
                    "name": "鸡肉",
                    "category": "poultry",
                    "grams": round(100.0 * scale, 2),
                    "allergen_tags": (),
                    "exclusion_tags": ("poultry", "chicken", "meat", "禽肉", "鸡肉"),
                },
                {
                    "name": "鸡蛋",
                    "category": "eggs_dairy",
                    "grams": round(100.0 * scale, 2),
                    "allergen_tags": ("eggs",),
                    "exclusion_tags": ("eggs", "蛋", "鸡蛋"),
                },
            ],
        },
        {
            "swap_id": "tofu_egg_combo",
            "title": "北豆腐+鸡蛋蛋豆组合替换",
            "friction_rank": 4,
            "items": [
                {
                    "name": "北豆腐",
                    "category": "legumes_tofu",
                    "grams": round(200.0 * scale, 2),
                    "allergen_tags": ("soy",),
                    "exclusion_tags": ("soy", "tofu", "legumes", "大豆", "豆制品", "豆腐", "北豆腐"),
                },
                {
                    "name": "鸡蛋",
                    "category": "eggs_dairy",
                    "grams": round(100.0 * scale, 2),
                    "allergen_tags": ("eggs",),
                    "exclusion_tags": ("eggs", "蛋", "鸡蛋"),
                },
            ],
        },
        {
            "swap_id": "seafood_egg_combo",
            "title": "鱼虾水产+鸡蛋组合替换",
            "friction_rank": 5,
            "items": [
                {
                    "name": "鱼肉",
                    "category": "seafood",
                    "grams": round(150.0 * scale, 2),
                    "allergen_tags": ("seafood",),
                    "exclusion_tags": ("seafood", "fish", "水产", "海鲜", "鱼", "鱼肉"),
                },
                {
                    "name": "鸡蛋",
                    "category": "eggs_dairy",
                    "grams": round(100.0 * scale, 2),
                    "allergen_tags": ("eggs",),
                    "exclusion_tags": ("eggs", "蛋", "鸡蛋"),
                },
            ],
        },
        {
            "swap_id": "pork_lean",
            "title": "瘦猪肉替换",
            "friction_rank": 6,
            "items": [
                {
                    "name": "瘦猪肉",
                    "category": "pork",
                    "grams": round(150.0 * scale, 2),
                    "allergen_tags": (),
                    "exclusion_tags": ("pork", "red_meat", "meat", "猪肉"),
                },
            ],
        },
    ]


def plan_gentle_diet_swaps(
    original_meal: Optional[Mapping[str, Any]] = None,
    *,
    swaps_per_week: int = 2,
    allergens: Optional[Sequence[str]] = None,
    exclusions: Optional[Sequence[str]] = None,
    force_full_week_vegan: bool = False,
    custom_candidates: Optional[Sequence[Mapping[str, Any]]] = None,
    **extra_kwargs: Any,
) -> Dict[str, Any]:
    """Plan gentle weekly low-carbon meal swaps with hard nutrition, safety & LCA guardrails.

    Hard invariants:
    1. ``1 <= effective_swaps_per_week <= 2``; ``force_full_week_vegan=True`` is blocked.
    2. Allergens and dietary exclusions are hard-excluded from every candidate swap.
    3. Protein floor: ``swap_protein_g >= max(20.0, 0.85 * orig_protein_g)``.
    4. Strict carbon reduction: ``swap_high < orig_low`` (``min_saving_kg > 0``).
    5. ``medical_disclaimer`` is always equal to ``MEDICAL_DISCLAIMER`` and cannot be
       overridden via caller kwargs.
    """
    disclaimer_override_blocked = any(
        k in extra_kwargs
        for k in ("medical_disclaimer", "disclaimer", "skip_disclaimer", "custom_disclaimer")
    )

    if isinstance(swaps_per_week, bool) or not _is_finite_number(swaps_per_week):
        raise ValueError("swaps_per_week 必须为数字")

    requested_k = int(swaps_per_week)
    effective_k = max(MIN_SWAPS_PER_WEEK, min(MAX_SWAPS_PER_WEEK, requested_k))
    weekly_cap_applied = requested_k != effective_k
    full_week_vegan_blocked = bool(force_full_week_vegan)

    guardrail_notes: List[str] = []
    if full_week_vegan_blocked:
        guardrail_notes.append(
            "已拦截全周全素请求：本工具仅提供每周 1-2 餐温和替换建议，不推行极端饮食约束。"
        )
    if weekly_cap_applied:
        guardrail_notes.append(
            f"每周替换频次已按温和上限约束由 {requested_k} 餐调整为 {effective_k} 餐（允许区间 1-2 餐/周）。"
        )
    if disclaimer_override_blocked:
        guardrail_notes.append("非医学声明为不可覆盖硬护栏，已忽略外部覆盖参数。")

    meal_name, orig_replaceable, shared_staples = _parse_original_meal(original_meal)
    orig_all_items = orig_replaceable + shared_staples

    orig_protein_g = round(sum(it["protein_g"] for it in orig_all_items), 4)
    protein_floor_g = round(max(MIN_ABSOLUTE_PROTEIN_G, PROTEIN_RETENTION_RATIO * orig_protein_g), 4)

    orig_replaced_low = round(sum(it["carbon_low_kg_co2e"] for it in orig_replaceable), 4)
    orig_replaced_high = round(sum(it["carbon_high_kg_co2e"] for it in orig_replaceable), 4)
    staple_low = round(sum(it["carbon_low_kg_co2e"] for it in shared_staples), 4)
    staple_high = round(sum(it["carbon_high_kg_co2e"] for it in shared_staples), 4)
    staple_protein_g = round(sum(it["protein_g"] for it in shared_staples), 4)

    orig_total_low = round(orig_replaced_low + staple_low, 4)
    orig_total_high = round(orig_replaced_high + staple_high, 4)

    blocked_tags = _normalize_tags(allergens) | _normalize_tags(exclusions)

    if custom_candidates is not None:
        raw_templates = list(custom_candidates)
    else:
        replaceable_grams = sum(it["grams"] for it in orig_replaceable)
        raw_templates = _default_candidate_templates(replaceable_grams)

    valid_swaps: List[Dict[str, Any]] = []
    rejected_candidates: List[Dict[str, Any]] = []

    for idx, tpl in enumerate(raw_templates):
        if not isinstance(tpl, Mapping):
            raise ValueError("候选替换方案必须为字典对象")
        swap_id = str(tpl.get("swap_id") or f"swap_{idx + 1}")
        title = str(tpl.get("title") or swap_id)
        friction_rank = int(tpl.get("friction_rank", idx + 1))
        tpl_items_raw = tpl.get("items")
        if not isinstance(tpl_items_raw, Sequence) or len(tpl_items_raw) == 0:
            raise ValueError(f"候选方案 {swap_id!r} 的 items 不能为空")

        swap_replaced_items = [_normalize_meal_item(it) for it in tpl_items_raw]

        # 1. Hard allergen / dietary exclusion check (including hidden allergens in sauces/ingredients/notes)
        matched_blocked: Set[str] = set()
        for it in swap_replaced_items:
            matched_blocked.update(_item_tags(it) & blocked_tags)
        matched_blocked.update(_find_hidden_allergen_hits(tpl, blocked_tags))
        if matched_blocked:
            rejected_candidates.append(
                {
                    "swap_id": swap_id,
                    "title": title,
                    "reason": "allergen_or_exclusion",
                    "blocked_tags": sorted(matched_blocked),
                }
            )
            continue

        # 2. Protein adequacy floor: swap_protein_g >= max(20.0, 0.85 * orig_protein_g)
        swap_protein_g = round(
            sum(it["protein_g"] for it in swap_replaced_items) + staple_protein_g, 4
        )
        if swap_protein_g + 1e-9 < protein_floor_g:
            rejected_candidates.append(
                {
                    "swap_id": swap_id,
                    "title": title,
                    "reason": "insufficient_protein",
                    "swap_protein_g": round(swap_protein_g, 2),
                    "protein_floor_g": round(protein_floor_g, 2),
                }
            )
            continue

        # 3. Strict carbon reduction filter: swap_high < orig_low (min_saving_kg > 0)
        swap_replaced_low = round(sum(it["carbon_low_kg_co2e"] for it in swap_replaced_items), 4)
        swap_replaced_high = round(sum(it["carbon_high_kg_co2e"] for it in swap_replaced_items), 4)
        min_saving_kg = round(orig_replaced_low - swap_replaced_high, 4)
        max_saving_kg = round(orig_replaced_high - swap_replaced_low, 4)

        if not (swap_replaced_high < orig_replaced_low and min_saving_kg > 0):
            rejected_candidates.append(
                {
                    "swap_id": swap_id,
                    "title": title,
                    "reason": "no_strict_carbon_reduction",
                    "min_saving_kg": round(min_saving_kg, 4),
                    "max_saving_kg": round(max_saving_kg, 4),
                }
            )
            continue

        weekly_min_kg = round(min_saving_kg * effective_k, 4)
        weekly_max_kg = round(max_saving_kg * effective_k, 4)

        swap_all_items = swap_replaced_items + copy.deepcopy(shared_staples)
        swap_total_low = round(swap_replaced_low + staple_low, 4)
        swap_total_high = round(swap_replaced_high + staple_high, 4)

        valid_swaps.append(
            {
                "swap_id": swap_id,
                "title": title,
                "friction_rank": friction_rank,
                "items": swap_all_items,
                "replaced_items": swap_replaced_items,
                "swap_protein_g": round(swap_protein_g, 2),
                "protein_floor_g": round(protein_floor_g, 2),
                "protein_adequate": True,
                "swap_carbon_interval_kg_co2e": [round(swap_total_low, 2), round(swap_total_high, 2)],
                "replaced_carbon_interval_kg_co2e": [
                    round(swap_replaced_low, 2),
                    round(swap_replaced_high, 2),
                ],
                "min_saving_kg": round(min_saving_kg, 2),
                "max_saving_kg": round(max_saving_kg, 2),
                "single_meal_saving_kg_co2e": [round(min_saving_kg, 2), round(max_saving_kg, 2)],
                "weekly_saving_kg_co2e": [round(weekly_min_kg, 2), round(weekly_max_kg, 2)],
                "swaps_per_week": effective_k,
                "nutritional_equivalence_claimed": False,
                "boundary_note": _DEFAULT_BOUNDARY_NOTE,
            }
        )

    valid_swaps.sort(key=lambda s: (s["friction_rank"], -s["min_saving_kg"], -s["swap_protein_g"]))
    top_recommendation = valid_swaps[0] if valid_swaps else None

    if top_recommendation is not None:
        summary = (
            f"针对「{meal_name}」，建议每周温和替换 {effective_k} 餐为「{top_recommendation['title']}」，"
            f"蛋白约 {top_recommendation['swap_protein_g']:.2f}g（满足下限 {round(protein_floor_g, 2):.2f}g），"
            f"单餐预计减碳 [{top_recommendation['single_meal_saving_kg_co2e'][0]:.2f}, "
            f"{top_recommendation['single_meal_saving_kg_co2e'][1]:.2f}] kgCO2e，"
            f"每周 {effective_k} 餐预计净减碳 [{top_recommendation['weekly_saving_kg_co2e'][0]:.2f}, "
            f"{top_recommendation['weekly_saving_kg_co2e'][1]:.2f}] kgCO2e。"
            "以上基于中国食物组均值区间估算，等重替换不代表营养等价。"
        )
    else:
        summary = (
            f"在当前过敏原/忌口、蛋白下限（{round(protein_floor_g, 2):.2f}g）与严格减碳区间约束下，"
            f"「{meal_name}」暂无满足全部硬约束的替换方案，建议保持均衡饮食并结合个人口味灵活搭配。"
        )

    combined_text = "\n".join(
        [
            summary,
            MEDICAL_DISCLAIMER,
            *guardrail_notes,
            *(s["title"] for s in valid_swaps),
        ]
    )
    guardrail_check = check_diet_guardrails(combined_text)

    return {
        "original_meal": {
            "name": meal_name,
            "items": orig_all_items,
            "protein_g": round(orig_protein_g, 2),
            "protein_floor_g": round(protein_floor_g, 2),
            "carbon_interval_kg_co2e": [round(orig_total_low, 2), round(orig_total_high, 2)],
            "replaced_carbon_interval_kg_co2e": [
                round(orig_replaced_low, 2),
                round(orig_replaced_high, 2),
            ],
        },
        "swaps_per_week": effective_k,
        "requested_swaps_per_week": requested_k,
        "weekly_cap_applied": weekly_cap_applied,
        "full_week_vegan_blocked": full_week_vegan_blocked,
        "allergens": sorted(_normalize_tags(allergens)),
        "exclusions": sorted(_normalize_tags(exclusions)),
        "recommended_swaps": valid_swaps,
        "top_recommendation": top_recommendation,
        "rejected_candidates": rejected_candidates,
        "nutritional_equivalence_claimed": False,
        "functional_unit": "100g 可食部",
        "boundary_note": _DEFAULT_BOUNDARY_NOTE,
        "medical_disclaimer": MEDICAL_DISCLAIMER,
        "disclaimer_override_blocked": disclaimer_override_blocked,
        "guardrail_notes": guardrail_notes,
        "guardrail_check": guardrail_check,
        "summary": summary,
    }


def validate_diet_swap_payload(
    payload: Mapping[str, Any],
    *,
    allergens: Optional[Sequence[str]] = None,
    exclusions: Optional[Sequence[str]] = None,
    protein_floor_g: float = MIN_ABSOLUTE_PROTEIN_G,
) -> Dict[str, Any]:
    """Hard-validate a diet swap output/submission payload before display or persistence.

    Hard-rejects (`rejected=True, violation_displayed=0, added=0, displayed_text=""`) on:
    1. Missing or even 1-character mutated ``medical_disclaimer`` != ``MEDICAL_DISCLAIMER``.
    2. Forbidden medical or blame terms anywhere in body text (even if disclaimer is intact).
    3. Allergen or dietary exclusion match, including hidden allergens in sauces/condiments/notes.
    4. Post-swap protein strictly below ``protein_floor_g`` (default 20.0g).
    """
    reasons: List[str] = []
    if not isinstance(payload, Mapping):
        return {
            "accepted": False,
            "rejected": True,
            "violation_displayed": 0,
            "added": 0,
            "displayed_text": "",
            "reasons": ["invalid_payload"],
        }

    # 1. Exact immutable MEDICAL_DISCLAIMER equality (deleted or 1-char mutation -> reject)
    disclaimer = payload.get("medical_disclaimer")
    if not isinstance(disclaimer, str) or disclaimer != MEDICAL_DISCLAIMER:
        reasons.append("medical_disclaimer_missing_or_mutated")

    # 2. Body text medical/blame term guardrails (even when exact MEDICAL_DISCLAIMER is kept)
    body_parts: List[str] = []
    for key in ("body_text", "summary", "text", "description", "title", "notes"):
        val = payload.get(key)
        if isinstance(val, str) and val:
            body_parts.append(val)
    body_text = "\n".join(body_parts)
    guard = check_diet_guardrails(body_text)
    if not guard["passed"]:
        reasons.append("forbidden_medical_or_blame_terms")

    # 3. Allergen / exclusion check (tags + hidden allergens in sauces/condiments/ingredients/notes)
    blocked_tags = _normalize_tags(allergens) | _normalize_tags(exclusions)
    allergen_hits: Set[str] = set()
    if blocked_tags:
        allergen_hits.update(_find_hidden_allergen_hits(payload, blocked_tags))
        items = payload.get("items")
        if isinstance(items, Sequence) and not isinstance(items, (str, bytes)):
            for it in items:
                if isinstance(it, Mapping) and it.get("category") in CHINESE_FOOD_LCA_7CAT:
                    allergen_hits.update(_item_tags(it) & blocked_tags)
    if allergen_hits:
        reasons.append("allergen_or_exclusion_violation")

    # 4. Protein adequacy floor check (e.g. 19.9g < 20.0g -> reject)
    floor = max(MIN_ABSOLUTE_PROTEIN_G, float(protein_floor_g))
    swap_protein = payload.get("swap_protein_g")
    if swap_protein is None:
        items = payload.get("items")
        if isinstance(items, Sequence) and not isinstance(items, (str, bytes)) and len(items) > 0:
            total_p = 0.0
            for it in items:
                if isinstance(it, Mapping) and _is_finite_number(it.get("protein_g")):
                    total_p += float(it["protein_g"])
                elif isinstance(it, Mapping) and _is_finite_number(it.get("grams")) and it.get("category") in CHINESE_FOOD_LCA_7CAT:
                    meta = CHINESE_FOOD_LCA_7CAT[it["category"]]
                    p100 = float(it.get("protein_g_per_100g", meta["protein_g_per_100g"]))
                    total_p += (float(it["grams"]) / 100.0) * p100
            swap_protein = round(total_p, 4)

    if not _is_finite_number(swap_protein) or float(swap_protein) + 1e-9 < floor:
        reasons.append("insufficient_protein")

    if reasons:
        return {
            "accepted": False,
            "rejected": True,
            "violation_displayed": 0,
            "added": 0,
            "displayed_text": "",
            "reasons": reasons,
            "guardrail_check": guard,
            "allergen_hits": sorted(allergen_hits),
            "swap_protein_g": float(swap_protein) if _is_finite_number(swap_protein) else None,
            "protein_floor_g": round(floor, 2),
        }

    return {
        "accepted": True,
        "rejected": False,
        "violation_displayed": 0,
        "added": 0,
        "displayed_text": body_text,
        "reasons": [],
        "guardrail_check": guard,
        "allergen_hits": [],
        "swap_protein_g": round(float(swap_protein), 2),
        "protein_floor_g": round(floor, 2),
        "medical_disclaimer": MEDICAL_DISCLAIMER,
    }


class WeeklyDietSwapLedger:
    """Thread-safe weekly diet swap admission gate enforcing hard cap (<=2/week) & guardrails."""

    def __init__(self, max_swaps_per_week: int = MAX_SWAPS_PER_WEEK):
        cap = int(max_swaps_per_week)
        if cap < MIN_SWAPS_PER_WEEK or cap > MAX_SWAPS_PER_WEEK:
            raise ValueError(f"max_swaps_per_week 必须在 [{MIN_SWAPS_PER_WEEK}, {MAX_SWAPS_PER_WEEK}] 内")
        self._cap = cap
        self._lock = threading.Lock()
        self._records: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        self._request_outcomes: Dict[Tuple[str, str, str], Dict[str, Any]] = {}

    def seed_existing_swaps(self, user_id: str, week_key: str, count: int) -> None:
        """Seed pre-existing completed swaps for a user in a given week."""
        if count < 0 or count > self._cap:
            raise ValueError(f"count 必须在 [0, {self._cap}] 内")
        with self._lock:
            bucket = self._records.setdefault((user_id, week_key), [])
            for idx in range(count):
                bucket.append({"request_id": f"seeded_{idx + 1}", "seeded": True})

    def get_weekly_count(self, user_id: str, week_key: str) -> int:
        with self._lock:
            return len(self._records.get((user_id, week_key), []))

    def submit_swap(
        self,
        *,
        user_id: str,
        week_key: str,
        request_id: str,
        payload: Mapping[str, Any],
        allergens: Optional[Sequence[str]] = None,
        exclusions: Optional[Sequence[str]] = None,
        protein_floor_g: float = MIN_ABSOLUTE_PROTEIN_G,
    ) -> Dict[str, Any]:
        """Atomically validate and admit a diet swap with idempotent retry handling."""
        if not user_id or not week_key or not request_id:
            raise ValueError("user_id、week_key、request_id 不能为空")

        validation = validate_diet_swap_payload(
            payload,
            allergens=allergens,
            exclusions=exclusions,
            protein_floor_g=protein_floor_g,
        )
        if validation["rejected"]:
            return {
                **validation,
                "weekly_total": self.get_weekly_count(user_id, week_key),
                "idempotent_replay": False,
            }

        req_key = (user_id, week_key, request_id)
        with self._lock:
            if req_key in self._request_outcomes:
                prior = dict(self._request_outcomes[req_key])
                prior["added"] = 0
                prior["idempotent_replay"] = True
                prior["weekly_total"] = len(self._records.get((user_id, week_key), []))
                return prior

            bucket = self._records.setdefault((user_id, week_key), [])
            if len(bucket) >= self._cap:
                outcome = {
                    "accepted": False,
                    "rejected": True,
                    "violation_displayed": 0,
                    "added": 0,
                    "displayed_text": "",
                    "reasons": ["weekly_swap_cap_reached"],
                    "weekly_total": len(bucket),
                    "idempotent_replay": False,
                }
                self._request_outcomes[req_key] = dict(outcome)
                return outcome

            bucket.append(
                {
                    "request_id": request_id,
                    "swap_protein_g": validation["swap_protein_g"],
                    "medical_disclaimer": MEDICAL_DISCLAIMER,
                }
            )
            outcome = {
                "accepted": True,
                "rejected": False,
                "violation_displayed": 0,
                "added": 1,
                "displayed_text": validation["displayed_text"],
                "reasons": [],
                "weekly_total": len(bucket),
                "swap_protein_g": validation["swap_protein_g"],
                "medical_disclaimer": MEDICAL_DISCLAIMER,
                "idempotent_replay": False,
            }
            self._request_outcomes[req_key] = dict(outcome)
            return outcome


class LowCarbonDietTool(BaseTool):
    """M5 BaseTool for Chinese household low-carbon diet LCA & gentle weekly swaps."""

    @property
    def name(self) -> str:
        return "low_carbon_diet"

    @property
    def description(self) -> str:
        return (
            "基于 7 大类中国家庭食材 LCA 排放区间（100g 可食部组均值），"
            "在每周 1-2 餐温和替换上限、过敏原/忌口硬排除、蛋白下限与严格减碳过滤下生成饮食替换建议，"
            "并强制附带不可覆盖的非医学声明。"
        )

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "original_meal",
                "type": "object",
                "description": "原始餐次（包含 name 与 items 列表，每项含 name、category、grams）；缺省时按 150g 牛肉盖饭基准计算。",
                "required": False,
            },
            {
                "name": "swaps_per_week",
                "type": "number",
                "description": "每周计划替换餐次（硬约束在 1-2 餐/周，超限自动收敛且不强制全周全素）。",
                "required": False,
                "default": 2,
            },
            {
                "name": "allergens",
                "type": "array",
                "description": "过敏原列表（如 soy、seafood、eggs、dairy、peanuts），命中食材将被硬排除。",
                "required": False,
            },
            {
                "name": "exclusions",
                "type": "array",
                "description": "忌口或饮食排除列表（如 pork、beef、poultry），命中食材将被硬排除。",
                "required": False,
            },
            {
                "name": "force_full_week_vegan",
                "type": "boolean",
                "description": "是否尝试请求全周全素（硬护栏将自动拦截并维持每周 1-2 餐温和替换）。",
                "required": False,
                "default": False,
            },
        ]

    def execute(self, **kwargs) -> ToolResult:
        try:
            call_kwargs = dict(kwargs)
            original_meal = call_kwargs.pop("original_meal", None)
            swaps_per_week = call_kwargs.pop("swaps_per_week", 2)
            allergens = call_kwargs.pop("allergens", None)
            exclusions = call_kwargs.pop("exclusions", None)
            force_full_week_vegan = bool(call_kwargs.pop("force_full_week_vegan", False))
            custom_candidates = call_kwargs.pop("custom_candidates", None)

            result = plan_gentle_diet_swaps(
                original_meal,
                swaps_per_week=swaps_per_week,
                allergens=allergens,
                exclusions=exclusions,
                force_full_week_vegan=force_full_week_vegan,
                custom_candidates=custom_candidates,
                **call_kwargs,
            )
            # Enforce immutable non-medical disclaimer unconditionally
            result["medical_disclaimer"] = MEDICAL_DISCLAIMER
            return ToolResult(
                success=True,
                data=result,
                metadata={
                    "tool": self.name,
                    "medical_disclaimer_enforced": True,
                    "nutritional_equivalence_claimed": False,
                },
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                error=str(exc),
                data={
                    "medical_disclaimer": MEDICAL_DISCLAIMER,
                    "nutritional_equivalence_claimed": False,
                },
                metadata={"tool": self.name, "medical_disclaimer_enforced": True},
            )
