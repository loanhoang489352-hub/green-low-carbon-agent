"""M5: Green Consumption Lifecycle LCA & Anti-Greenwashing Guardrails.

Provides:
- Anti-greenwashing detection and sanitization (`FORBIDDEN_GREENWASHING_TERMS`,
  `check_greenwashing_claims`, `sanitize_anti_greenwashing`).
- Parallel lifecycle carbon interval evaluation (`evaluate_green_consumption`)
  across three options:
    1. `keep_or_repair`
    2. `secondhand` (never assigns 0 embodied manufacturing carbon; default share 20%-30%)
    3. `new_high_efficiency`
- Exact 14-inch laptop hand-calculated benchmark preset (`laptop_14_inch`).
- Missing brand PCF downgrade (`source_tier="category_average"`, `is_estimated=True`).
- Use-phase electricity double-counting guard (`household_electricity_already_counted`).
- `GreenConsumptionLcaTool(BaseTool)` with `name="green_consumption_lca"`.
"""
from __future__ import annotations

import math
from numbers import Real
import re
import time
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from agent.tools.base import BaseTool, ToolResult, ToolStatus


FORBIDDEN_GREENWASHING_TERMS: Tuple[str, ...] = (
    "绝对零碳",
    "零排放",
    "100%环保",
    "完全无碳",
    "百分百环保",
    "绝对无碳",
)

DEFAULT_SECONDHAND_EMBODIED_SHARE: Tuple[float, float] = (0.20, 0.30)

MISSING_BRAND_PCF_WARNING = "按品类均值估算，非品牌官方核算"
USE_PHASE_OVERLAP_WARNING = (
    "产品生命周期报告已含使用阶段用电排放，不得与家庭电费账单对应排放重复计入个人碳账户"
)
_SAFE_GREENWASHING_REPLACEMENT = "较低生命周期碳排（仍含制造与使用阶段排放）"

IntervalInput = Union[Real, Sequence[Real]]

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200d\ufeff]")
_WHITESPACE_RE = re.compile(r"[\s\u200b-\u200d\ufeff]+")


def _normalize_for_greenwashing_check(text: str) -> str:
    """Normalize text with Unicode NFKC and strip all whitespace/zero-width chars."""
    nfkc = unicodedata.normalize("NFKC", text)
    return _WHITESPACE_RE.sub("", nfkc)


def _char_class_with_fullwidth(ch: str) -> str:
    """Match an ASCII character as well as its full-width Unicode NFKC variant."""
    code = ord(ch)
    if 0x21 <= code <= 0x7E:
        fullwidth = chr(code + 0xFEE0)
        return f"[{re.escape(ch)}{re.escape(fullwidth)}]"
    return re.escape(ch)


def _build_spaced_term_pattern(term: str) -> re.Pattern[str]:
    """Match a forbidden term even with full-width chars, arbitrary whitespace, or zero-width chars."""
    compact = _normalize_for_greenwashing_check(term)
    parts = [_char_class_with_fullwidth(ch) for ch in compact]
    return re.compile(r"[\s\u200b-\u200d\ufeff]*".join(parts), flags=re.IGNORECASE)


# Pre-compiled NFKC-compact & whitespace-tolerant patterns for forbidden greenwashing terms
_FORBIDDEN_TERM_PATTERNS: Tuple[Tuple[str, str, re.Pattern[str]], ...] = tuple(
    (
        term,
        _normalize_for_greenwashing_check(term).lower(),
        _build_spaced_term_pattern(term),
    )
    for term in FORBIDDEN_GREENWASHING_TERMS
)

_OPTION_TIEBREAK_ORDER: Dict[str, int] = {
    "keep_or_repair": 0,
    "secondhand": 1,
    "new_high_efficiency": 2,
}

_OPTION_LABELS: Dict[str, str] = {
    "keep_or_repair": "继续使用或维修延寿",
    "secondhand": "购买二手翻新设备",
    "new_high_efficiency": "购买全新高能效设备",
}

CATEGORY_PRESETS: Dict[str, Dict[str, Any]] = {
    "laptop_14_inch": {
        "category": "laptop_14_inch",
        "product_name": "14寸笔记本电脑",
        "new_embodied_kg": (220.0, 340.0),
        "new_annual_use_kg": (12.0, 16.0),
        "disposal_kg": (10.0, 15.0),
        "new_years": 4.0,
        "repair_embodied_kg": (20.0, 35.0),
        "keep_annual_use_kg": (20.0, 28.0),
        "remaining_years": 2.0,
        "refurbishment_embodied_kg": (10.0, 20.0),
        "secondhand_annual_use_kg": (18.5, 26.0),
        "secondhand_years": 3.0,
        "default_source": "ISO 14067 / GHG Protocol 消费电子品类均值区间（14寸笔记本电脑基准）",
    },
    "smartphone": {
        "category": "smartphone",
        "product_name": "智能手机",
        "new_embodied_kg": (55.0, 80.0),
        "new_annual_use_kg": (3.0, 5.0),
        "disposal_kg": (2.0, 4.0),
        "new_years": 3.0,
        "repair_embodied_kg": (6.0, 12.0),
        "keep_annual_use_kg": (4.0, 6.0),
        "remaining_years": 1.5,
        "refurbishment_embodied_kg": (4.0, 8.0),
        "secondhand_annual_use_kg": (3.5, 5.5),
        "secondhand_years": 2.0,
        "default_source": "ISO 14067 / GHG Protocol 消费电子品类均值区间（智能手机）",
    },
    "refrigerator": {
        "category": "refrigerator",
        "product_name": "家用冰箱",
        "new_embodied_kg": (280.0, 420.0),
        "new_annual_use_kg": (110.0, 150.0),
        "disposal_kg": (25.0, 40.0),
        "new_years": 10.0,
        "repair_embodied_kg": (30.0, 60.0),
        "keep_annual_use_kg": (200.0, 280.0),
        "remaining_years": 4.0,
        "refurbishment_embodied_kg": (25.0, 45.0),
        "secondhand_annual_use_kg": (150.0, 210.0),
        "secondhand_years": 6.0,
        "default_source": "ISO 14067 / GHG Protocol 家用电器品类均值区间（家用冰箱）",
    },
}

_CATEGORY_ALIASES: Dict[str, str] = {
    "laptop_14_inch": "laptop_14_inch",
    "14-inch laptop": "laptop_14_inch",
    "14寸笔记本": "laptop_14_inch",
    "14寸笔记本电脑": "laptop_14_inch",
    "laptop": "laptop_14_inch",
    "笔记本": "laptop_14_inch",
    "笔记本电脑": "laptop_14_inch",
    "smartphone": "smartphone",
    "phone": "smartphone",
    "手机": "smartphone",
    "智能手机": "smartphone",
    "refrigerator": "refrigerator",
    "fridge": "refrigerator",
    "冰箱": "refrigerator",
    "家用冰箱": "refrigerator",
}


def check_greenwashing_claims(text: str) -> Dict[str, Any]:
    """Detect forbidden absolute/greenwashing claims after NFKC + whitespace stripping."""
    if text is None:
        normalized = ""
    elif isinstance(text, str):
        normalized = text
    else:
        raise TypeError("text must be a string")

    nfkc_text = unicodedata.normalize("NFKC", normalized)
    compact_text = _WHITESPACE_RE.sub("", nfkc_text)
    compact_lower = compact_text.lower()

    violations: List[str] = []
    matches: List[Dict[str, Any]] = []
    for term, compact_term, pattern in _FORBIDDEN_TERM_PATTERNS:
        if compact_term in compact_lower:
            violations.append(term)
            found = list(pattern.finditer(nfkc_text))
            if found:
                for m in found:
                    matches.append(
                        {
                            "term": term,
                            "matched_text": m.group(0),
                            "start": m.start(),
                            "end": m.end(),
                        }
                    )
            else:
                matches.append(
                    {
                        "term": term,
                        "matched_text": term,
                        "start": -1,
                        "end": -1,
                    }
                )

    return {
        "passed": len(violations) == 0,
        "blocked": len(violations) > 0,
        "violation_count": len(violations),
        "violations": violations,
        "matches": matches,
        "normalized_compact": compact_text,
        "checked_terms": list(FORBIDDEN_GREENWASHING_TERMS),
    }


def assert_no_greenwashing(text: str) -> str:
    """Hard-block any output/UI/export text containing forbidden greenwashing phrases."""
    audit = check_greenwashing_claims(text)
    if audit["blocked"]:
        raise ValueError(
            "检测到禁用绝对化环保/漂绿宣称并已硬拦截: " + ", ".join(audit["violations"])
        )
    return text


def sanitize_anti_greenwashing(
    text: str,
    replacement: str = _SAFE_GREENWASHING_REPLACEMENT,
) -> str:
    """Redact/replace all forbidden greenwashing phrases with compliant wording."""
    if text is None:
        return ""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if not isinstance(replacement, str):
        raise TypeError("replacement must be a string")
    if check_greenwashing_claims(replacement)["blocked"]:
        raise ValueError("replacement text itself contains forbidden greenwashing terms")

    if check_greenwashing_claims(text)["passed"]:
        return text

    sanitized = text
    for _, _, pattern in _FORBIDDEN_TERM_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)

    if check_greenwashing_claims(sanitized)["blocked"]:
        sanitized = unicodedata.normalize("NFKC", sanitized)
        for _, _, pattern in _FORBIDDEN_TERM_PATTERNS:
            sanitized = pattern.sub(replacement, sanitized)
    return sanitized


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    return math.isfinite(float(value))


def _parse_interval(
    value: IntervalInput,
    field_name: str,
    *,
    strictly_positive: bool = False,
    max_value: Optional[float] = None,
) -> Tuple[float, float]:
    """Validate and normalize a carbon or share interval `[low, high]`."""
    if _is_finite_number(value):
        low = high = float(value)
    elif isinstance(value, (list, tuple)) and len(value) == 2:
        raw_low, raw_high = value[0], value[1]
        if not (_is_finite_number(raw_low) and _is_finite_number(raw_high)):
            raise ValueError(f"{field_name} 区间端点必须为有限数值")
        low, high = float(raw_low), float(raw_high)
    else:
        raise ValueError(f"{field_name} 必须为长度为 2 的数值区间 [low, high] 或单个有限数值")

    if low > high:
        raise ValueError(f"{field_name} 下界 ({low}) 不能大于上界 ({high})")
    if strictly_positive:
        if low <= 0.0 or high <= 0.0:
            raise ValueError(f"{field_name} 必须严格大于 0，不得将隐含碳分摊设为 0 或负数")
    else:
        if low < 0.0 or high < 0.0:
            raise ValueError(f"{field_name} 不能为负数")
    if max_value is not None and high > max_value:
        raise ValueError(f"{field_name} 上界 ({high}) 不能超过 {max_value}")
    return (low, high)


def _parse_positive_years(value: Any, field_name: str) -> float:
    if not _is_finite_number(value):
        raise ValueError(f"{field_name} 必须为大于 0 的有限数值")
    years = float(value)
    if years <= 0.0:
        raise ValueError(f"{field_name} 必须大于 0")
    return years


def _resolve_preset(product_category: str) -> Dict[str, Any]:
    if not isinstance(product_category, str) or not product_category.strip():
        raise ValueError("product_category 必须为非空字符串")
    key = product_category.strip()
    canonical = _CATEGORY_ALIASES.get(key) or _CATEGORY_ALIASES.get(key.lower())
    if canonical and canonical in CATEGORY_PRESETS:
        return dict(CATEGORY_PRESETS[canonical])
    return {
        "category": key,
        "product_name": key,
        "default_source": f"ISO 14067 / GHG Protocol 品类均值区间（{key}）",
    }


def _round2(value: float) -> float:
    return round(float(value) + 1e-12, 2) if value >= 0 else round(float(value) - 1e-12, 2)


def _compare_intervals(
    candidate: Tuple[float, float],
    baseline: Tuple[float, float],
) -> Dict[str, Any]:
    """Compare candidate annual carbon interval against baseline (`baseline - candidate`)."""
    cand_low, cand_high = candidate
    base_low, base_high = baseline
    saving_low = _round2(base_low - cand_high)
    saving_high = _round2(base_high - cand_low)
    if cand_high < base_low:
        dominance = "strict"
    elif cand_low > base_high:
        dominance = "worse"
    else:
        dominance = "overlapping"
    return {
        "annual_saving_kg": [saving_low, saving_high],
        "dominance": dominance,
    }


def evaluate_green_consumption(
    *,
    product_category: str = "laptop_14_inch",
    product_name: Optional[str] = None,
    brand_pcf_verified: bool = False,
    brand_pcf_source: Optional[str] = None,
    source_tier: Optional[str] = None,
    measured: Optional[bool] = None,
    household_electricity_already_counted: bool = False,
    new_embodied_kg: Optional[IntervalInput] = None,
    new_annual_use_kg: Optional[IntervalInput] = None,
    disposal_kg: Optional[IntervalInput] = None,
    new_years: Optional[float] = None,
    repair_embodied_kg: Optional[IntervalInput] = None,
    keep_annual_use_kg: Optional[IntervalInput] = None,
    remaining_years: Optional[float] = None,
    secondhand_embodied_share: IntervalInput = DEFAULT_SECONDHAND_EMBODIED_SHARE,
    refurbishment_embodied_kg: Optional[IntervalInput] = None,
    secondhand_transport_kg: IntervalInput = (0.0, 0.0),
    secondhand_annual_use_kg: Optional[IntervalInput] = None,
    secondhand_years: Optional[float] = None,
    custom_note: Optional[str] = None,
) -> Dict[str, Any]:
    """Evaluate keep/repair, secondhand, and new high-efficiency lifecycle carbon intervals.

    Returns a structured dict with amortized annual kgCO2e/yr intervals for all three
    options, strict/overlapping dominance against buying new, brand PCF estimation
    metadata, use-phase double-counting boundary guard, and anti-greenwashing audit.
    """
    preset = _resolve_preset(product_category)
    resolved_name = (
        sanitize_anti_greenwashing(product_name.strip())
        if isinstance(product_name, str) and product_name.strip()
        else str(preset["product_name"])
    )

    def _pick(override: Any, key: str) -> Any:
        val = preset.get(key) if override is None else override
        if val is None:
            raise ValueError(f"自定义品类缺少必填参数: {key}")
        return val

    # Validate secondhand embodied share strictly (> 0, <= 1.0)
    sh_share = _parse_interval(
        secondhand_embodied_share,
        "secondhand_embodied_share",
        strictly_positive=True,
        max_value=1.0,
    )

    new_emb = _parse_interval(_pick(new_embodied_kg, "new_embodied_kg"), "new_embodied_kg")
    new_use = _parse_interval(_pick(new_annual_use_kg, "new_annual_use_kg"), "new_annual_use_kg")
    disposal = _parse_interval(_pick(disposal_kg, "disposal_kg"), "disposal_kg")
    n_years = _parse_positive_years(_pick(new_years, "new_years"), "new_years")

    repair_emb = _parse_interval(_pick(repair_embodied_kg, "repair_embodied_kg"), "repair_embodied_kg")
    keep_use = _parse_interval(_pick(keep_annual_use_kg, "keep_annual_use_kg"), "keep_annual_use_kg")
    rem_years = _parse_positive_years(_pick(remaining_years, "remaining_years"), "remaining_years")

    refurb_emb = _parse_interval(
        _pick(refurbishment_embodied_kg, "refurbishment_embodied_kg"),
        "refurbishment_embodied_kg",
    )
    sh_transport = _parse_interval(
        secondhand_transport_kg,
        "secondhand_transport_kg",
    )
    sh_use = _parse_interval(
        _pick(secondhand_annual_use_kg, "secondhand_annual_use_kg"),
        "secondhand_annual_use_kg",
    )
    sh_years = _parse_positive_years(_pick(secondhand_years, "secondhand_years"), "secondhand_years")

    # 1) keep_or_repair: (repair_embodied + annual_use * remaining_years) / remaining_years
    keep_total_low = repair_emb[0] + keep_use[0] * rem_years
    keep_total_high = repair_emb[1] + keep_use[1] * rem_years
    keep_annual = (_round2(keep_total_low / rem_years), _round2(keep_total_high / rem_years))

    # 2) secondhand: (manufacturing_embodied * share + refurbishment + transport + annual_use * years) / years
    sh_alloc_emb = (new_emb[0] * sh_share[0], new_emb[1] * sh_share[1])
    if sh_alloc_emb[0] <= 0.0 or sh_alloc_emb[1] <= 0.0:
        raise ValueError("二手方案制造隐含碳分摊结果必须大于 0，严禁将制造隐含碳记为 0")
    sh_total_low = sh_alloc_emb[0] + refurb_emb[0] + sh_transport[0] + sh_use[0] * sh_years
    sh_total_high = sh_alloc_emb[1] + refurb_emb[1] + sh_transport[1] + sh_use[1] * sh_years
    sh_annual = (_round2(sh_total_low / sh_years), _round2(sh_total_high / sh_years))

    # 3) new_high_efficiency: (new_embodied + annual_use * new_years + disposal) / new_years
    new_total_low = new_emb[0] + new_use[0] * n_years + disposal[0]
    new_total_high = new_emb[1] + new_use[1] * n_years + disposal[1]
    new_annual = (_round2(new_total_low / n_years), _round2(new_total_high / n_years))

    options: Dict[str, Dict[str, Any]] = {
        "keep_or_repair": {
            "option": "keep_or_repair",
            "label": _OPTION_LABELS["keep_or_repair"],
            "service_years": rem_years,
            "annual_carbon_kg": [keep_annual[0], keep_annual[1]],
            "total_carbon_kg": [_round2(keep_total_low), _round2(keep_total_high)],
            "breakdown": {
                "repair_embodied_kg": [_round2(repair_emb[0]), _round2(repair_emb[1])],
                "annual_use_kg": [_round2(keep_use[0]), _round2(keep_use[1])],
            },
        },
        "secondhand": {
            "option": "secondhand",
            "label": _OPTION_LABELS["secondhand"],
            "service_years": sh_years,
            "annual_carbon_kg": [sh_annual[0], sh_annual[1]],
            "total_carbon_kg": [_round2(sh_total_low), _round2(sh_total_high)],
            "secondhand_embodied_share": [round(sh_share[0], 4), round(sh_share[1], 4)],
            "breakdown": {
                "allocated_manufacturing_embodied_kg": [
                    _round2(sh_alloc_emb[0]),
                    _round2(sh_alloc_emb[1]),
                ],
                "refurbishment_embodied_kg": [_round2(refurb_emb[0]), _round2(refurb_emb[1])],
                "transport_kg": [_round2(sh_transport[0]), _round2(sh_transport[1])],
                "annual_use_kg": [_round2(sh_use[0]), _round2(sh_use[1])],
            },
        },
        "new_high_efficiency": {
            "option": "new_high_efficiency",
            "label": _OPTION_LABELS["new_high_efficiency"],
            "service_years": n_years,
            "annual_carbon_kg": [new_annual[0], new_annual[1]],
            "total_carbon_kg": [_round2(new_total_low), _round2(new_total_high)],
            "breakdown": {
                "new_embodied_kg": [_round2(new_emb[0]), _round2(new_emb[1])],
                "annual_use_kg": [_round2(new_use[0]), _round2(new_use[1])],
                "disposal_kg": [_round2(disposal[0]), _round2(disposal[1])],
            },
        },
    }

    # Rank options by annual carbon midpoint, then upper bound, then lower bound
    ranked_keys = sorted(
        options.keys(),
        key=lambda k: (
            (options[k]["annual_carbon_kg"][0] + options[k]["annual_carbon_kg"][1]) / 2.0,
            options[k]["annual_carbon_kg"][1],
            options[k]["annual_carbon_kg"][0],
            _OPTION_TIEBREAK_ORDER[k],
        ),
    )
    recommended_option = ranked_keys[0]
    rec_interval = (
        options[recommended_option]["annual_carbon_kg"][0],
        options[recommended_option]["annual_carbon_kg"][1],
    )
    vs_new = _compare_intervals(rec_interval, new_annual)

    # Brand PCF verification & source tier (CE-11.1 hard guard)
    verified_flag = bool(brand_pcf_verified)
    warnings: List[str] = []
    if not verified_flag:
        if measured is True:
            raise ValueError("无品牌官方 PCF 核验时，禁止将 measured 设为 True")
        if source_tier is not None:
            tier_norm = str(source_tier).strip().lower()
            if tier_norm != "category_average":
                raise ValueError(
                    f"无品牌官方 PCF 核验时，禁止将 source_tier 设为 {source_tier!r}（仅允许 'category_average'）"
                )
        resolved_source_tier = "category_average"
        resolved_measured = False
        is_estimated = True
        pcf_source = preset["default_source"]
        warnings.append(MISSING_BRAND_PCF_WARNING)
    else:
        resolved_source_tier = (
            str(source_tier).strip()
            if isinstance(source_tier, str) and source_tier.strip()
            else "brand_verified_pcf"
        )
        resolved_measured = True if measured is None else bool(measured)
        is_estimated = not resolved_measured
        pcf_source = (
            sanitize_anti_greenwashing(brand_pcf_source.strip())
            if isinstance(brand_pcf_source, str) and brand_pcf_source.strip()
            else "品牌官方产品碳足迹报告（PCF）"
        )

    # Use-phase electricity overlap boundary guard
    overlap_warning = bool(household_electricity_already_counted)
    if overlap_warning:
        warnings.append(USE_PHASE_OVERLAP_WARNING)
        use_phase_accounting_rule = "exclude_use_phase_from_household_total"
        boundary_note = (
            "已检测到家庭电费账单已计入用电排放：下列区间仅用于商品选购方案横向对比，"
            "汇总至个人碳账户时严禁再次叠加使用阶段用电排放。"
        )
    else:
        use_phase_accounting_rule = "standalone_product_lifecycle"
        boundary_note = (
            "下列区间为商品全生命周期年化碳排（含制造/维修/翻新、使用阶段用电及处置），"
            "若后续同步记录家庭电费碳排，需扣除商品使用阶段用电以避免重复核算。"
        )

    # Build compliant summary
    dominance_text = {
        "strict": "区间严格占优（推荐方案上界低于换新方案下界）",
        "overlapping": "区间存在重叠（建议结合实际残余寿命与品牌实测数据复核）",
        "worse": "高于换新方案",
    }[vs_new["dominance"]]

    summary_parts: List[str] = [
        f"【{resolved_name}】全生命周期年化碳排对比（单位：kgCO2e/年）：",
        f"继续使用/维修 [{keep_annual[0]:.2f}, {keep_annual[1]:.2f}]；",
        f"二手翻新 [{sh_annual[0]:.2f}, {sh_annual[1]:.2f}]（含制造隐含碳分摊 {int(round(sh_share[0]*100))}%-{int(round(sh_share[1]*100))}%）；",
        f"换全新高能效 [{new_annual[0]:.2f}, {new_annual[1]:.2f}]。",
        f"推荐方案：{_OPTION_LABELS[recommended_option]}（{recommended_option}），",
        f"相对换新预计年减碳区间 [{vs_new['annual_saving_kg'][0]:.2f}, {vs_new['annual_saving_kg'][1]:.2f}] kgCO2e/年，{dominance_text}。",
    ]
    if warnings:
        summary_parts.append("提示：" + "；".join(warnings) + "。")
    if isinstance(custom_note, str) and custom_note.strip():
        summary_parts.append("补充说明：" + sanitize_anti_greenwashing(custom_note.strip()))

    summary = sanitize_anti_greenwashing("".join(summary_parts))
    audit = check_greenwashing_claims(summary)
    if audit["blocked"]:
        raise RuntimeError("Generated summary failed anti-greenwashing guardrail")

    return {
        "product_category": preset["category"],
        "product_name": resolved_name,
        "options": options,
        "ranking": ranked_keys,
        "recommended_option": recommended_option,
        "annual_saving_vs_new_kg": vs_new["annual_saving_kg"],
        "dominance": vs_new["dominance"],
        "brand_pcf_verified": verified_flag,
        "source_tier": resolved_source_tier,
        "measured": resolved_measured,
        "is_estimated": is_estimated,
        "pcf_source": pcf_source,
        "household_electricity_already_counted": overlap_warning,
        "use_phase_overlap_warning": overlap_warning,
        "use_phase_accounting_rule": use_phase_accounting_rule,
        "boundary_note": boundary_note,
        "warnings": warnings,
        "summary": summary,
        "anti_greenwashing_audit": audit,
    }


class GreenConsumptionLcaTool(BaseTool):
    """BaseTool wrapper for M5 green consumption lifecycle LCA comparison."""

    @property
    def name(self) -> str:
        return "green_consumption_lca"

    @property
    def description(self) -> str:
        return (
            "并行评估消费品「继续使用/维修」「购买二手翻新」「购买全新高能效」三种方案的"
            "年化全生命周期碳排区间（kgCO2e/年），强制保留二手制造隐含碳分摊（默认 20%-30%）、"
            "缺品牌官方 PCF 降级标注、家庭电费防双算边界与反漂绿硬护栏。"
        )

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "product_category",
                "type": "string",
                "description": "商品品类标识或别名，默认 laptop_14_inch（14寸笔记本基准），另支持 smartphone、refrigerator 或自定义品类。",
                "required": False,
                "default": "laptop_14_inch",
            },
            {
                "name": "product_name",
                "type": "string",
                "description": "商品展示名称（可选）。",
                "required": False,
            },
            {
                "name": "brand_pcf_verified",
                "type": "boolean",
                "description": "是否具备品牌官方核验的产品碳足迹报告（PCF）。为 false 时强制标 category_average 且 is_estimated=true。",
                "required": False,
                "default": False,
            },
            {
                "name": "brand_pcf_source",
                "type": "string",
                "description": "品牌官方 PCF 来源说明（brand_pcf_verified=true 时适用）。",
                "required": False,
            },
            {
                "name": "source_tier",
                "type": "string",
                "description": "数据来源等级。缺品牌 PCF 时若强行传入 measured/brand_verified_pcf 将被硬拦截。",
                "required": False,
            },
            {
                "name": "measured",
                "type": "boolean",
                "description": "是否为品牌实测数据。缺品牌 PCF 时若强行设为 true 将被硬拦截。",
                "required": False,
            },
            {
                "name": "household_electricity_already_counted",
                "type": "boolean",
                "description": "使用阶段用电是否已计入家庭电费碳账单。为 true 时触发防双算边界告警。",
                "required": False,
                "default": False,
            },
            {
                "name": "secondhand_embodied_share",
                "type": "array",
                "description": "二手方案制造隐含碳分摊比例区间 [low, high]，默认 [0.20, 0.30]，严格禁止设为 0。",
                "required": False,
                "default": [0.20, 0.30],
            },
            {
                "name": "new_embodied_kg",
                "type": "array",
                "description": "新品制造隐含碳区间 [low, high]（kgCO2e）。",
                "required": False,
            },
            {
                "name": "new_annual_use_kg",
                "type": "array",
                "description": "新品年使用阶段碳排区间 [low, high]（kgCO2e/年）。",
                "required": False,
            },
            {
                "name": "disposal_kg",
                "type": "array",
                "description": "新品生命周期末端处置碳排区间 [low, high]（kgCO2e）。",
                "required": False,
            },
            {
                "name": "new_years",
                "type": "number",
                "description": "新品预期使用年限（年）。",
                "required": False,
            },
            {
                "name": "repair_embodied_kg",
                "type": "array",
                "description": "维修件制造隐含碳区间 [low, high]（kgCO2e）。",
                "required": False,
            },
            {
                "name": "keep_annual_use_kg",
                "type": "array",
                "description": "旧设备继续使用年碳排区间 [low, high]（kgCO2e/年）。",
                "required": False,
            },
            {
                "name": "remaining_years",
                "type": "number",
                "description": "继续使用/维修后的残余延寿年限（年）。",
                "required": False,
            },
            {
                "name": "refurbishment_embodied_kg",
                "type": "array",
                "description": "二手翻新隐含碳区间 [low, high]（kgCO2e）。",
                "required": False,
            },
            {
                "name": "secondhand_transport_kg",
                "type": "array",
                "description": "二手流转运输碳排区间 [low, high]（kgCO2e），默认 [0, 0]。",
                "required": False,
            },
            {
                "name": "secondhand_annual_use_kg",
                "type": "array",
                "description": "二手设备年使用阶段碳排区间 [low, high]（kgCO2e/年）。",
                "required": False,
            },
            {
                "name": "secondhand_years",
                "type": "number",
                "description": "二手设备预期使用年限（年）。",
                "required": False,
            },
            {
                "name": "custom_note",
                "type": "string",
                "description": "可选补充说明（将自动经过反漂绿护栏净化）。",
                "required": False,
            },
        ]

    def execute(self, **kwargs: Any) -> ToolResult:
        started = time.perf_counter()
        self._status = ToolStatus.RUNNING
        try:
            allowed_keys = {p["name"] for p in self.parameters}
            filtered = {k: v for k, v in kwargs.items() if k in allowed_keys}
            data = evaluate_green_consumption(**filtered)
            self._status = ToolStatus.SUCCESS
            return ToolResult(
                success=True,
                data=data,
                metadata={
                    "tool": self.name,
                    "source_tier": data["source_tier"],
                    "is_estimated": data["is_estimated"],
                    "use_phase_overlap_warning": data["use_phase_overlap_warning"],
                    "anti_greenwashing_passed": data["anti_greenwashing_audit"]["passed"],
                },
                execution_time=time.perf_counter() - started,
            )
        except (ValueError, TypeError) as exc:
            self._status = ToolStatus.FAILED
            return ToolResult(
                success=False,
                error=str(exc),
                metadata={"tool": self.name},
                execution_time=time.perf_counter() - started,
            )


__all__ = [
    "CATEGORY_PRESETS",
    "DEFAULT_SECONDHAND_EMBODIED_SHARE",
    "FORBIDDEN_GREENWASHING_TERMS",
    "MISSING_BRAND_PCF_WARNING",
    "USE_PHASE_OVERLAP_WARNING",
    "GreenConsumptionLcaTool",
    "assert_no_greenwashing",
    "check_greenwashing_claims",
    "evaluate_green_consumption",
    "sanitize_anti_greenwashing",
]
