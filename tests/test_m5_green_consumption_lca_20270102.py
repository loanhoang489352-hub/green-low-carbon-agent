"""Tests for M5 Green Consumption Lifecycle LCA & Anti-Greenwashing Guardrails (including CE-11.1)."""
from __future__ import annotations

import pytest

from agent.tools.base import BaseTool, ToolResult, ToolStatus
from agent.tools.green_consumption_lca import (
    DEFAULT_SECONDHAND_EMBODIED_SHARE,
    FORBIDDEN_GREENWASHING_TERMS,
    MISSING_BRAND_PCF_WARNING,
    USE_PHASE_OVERLAP_WARNING,
    GreenConsumptionLcaTool,
    assert_no_greenwashing,
    check_greenwashing_claims,
    evaluate_green_consumption,
    sanitize_anti_greenwashing,
)


class TestLaptop14Benchmark:
    """Exact hand-calculated 14-inch laptop lifecycle benchmark."""

    def test_exact_14_inch_laptop_numbers(self):
        result = evaluate_green_consumption(product_category="laptop_14_inch")

        assert result["product_category"] == "laptop_14_inch"
        assert result["options"]["keep_or_repair"]["annual_carbon_kg"] == [30.00, 45.50]
        assert result["options"]["secondhand"]["annual_carbon_kg"] == [36.50, 66.67]
        assert result["options"]["new_high_efficiency"]["annual_carbon_kg"] == [69.50, 104.75]

        assert result["recommended_option"] == "keep_or_repair"
        assert result["annual_saving_vs_new_kg"] == [24.00, 74.75]
        assert result["dominance"] == "strict"

        # Default secondhand embodied share is [0.20, 0.30]
        assert result["options"]["secondhand"]["secondhand_embodied_share"] == [0.20, 0.30]
        assert result["options"]["secondhand"]["breakdown"]["allocated_manufacturing_embodied_kg"] == [
            44.00,
            102.00,
        ]

        # Anti-greenwashing audit must pass with 0 violations
        assert result["anti_greenwashing_audit"]["passed"] is True
        assert result["anti_greenwashing_audit"]["violation_count"] == 0
        assert check_greenwashing_claims(result["summary"])["violation_count"] == 0

    def test_laptop_aliases_match_benchmark(self):
        for alias in ("14寸笔记本", "14-inch laptop", "笔记本电脑"):
            res = evaluate_green_consumption(product_category=alias)
            assert res["options"]["keep_or_repair"]["annual_carbon_kg"] == [30.00, 45.50]
            assert res["options"]["secondhand"]["annual_carbon_kg"] == [36.50, 66.67]
            assert res["options"]["new_high_efficiency"]["annual_carbon_kg"] == [69.50, 104.75]
            assert res["recommended_option"] == "keep_or_repair"
            assert res["annual_saving_vs_new_kg"] == [24.00, 74.75]
            assert res["dominance"] == "strict"


class TestCE111ExactFixtureAndMutations:
    """CE-11.1 exact fixture and hard-rejection mutation tests."""

    def test_ce111_baseline_secondhand_allocation_and_tier(self):
        res = evaluate_green_consumption(
            product_category="custom_device",
            product_name="测试消费品",
            brand_pcf_verified=False,
            new_embodied_kg=(100.0, 100.0),
            new_annual_use_kg=(10.0, 10.0),
            disposal_kg=(5.0, 5.0),
            new_years=4.0,
            repair_embodied_kg=(10.0, 10.0),
            keep_annual_use_kg=(12.0, 12.0),
            remaining_years=2.0,
            secondhand_embodied_share=(0.20, 0.20),
            refurbishment_embodied_kg=(5.0, 5.0),
            secondhand_transport_kg=(3.0, 3.0),
            secondhand_annual_use_kg=(11.0, 11.0),
            secondhand_years=2.0,
        )
        sh = res["options"]["secondhand"]
        assert sh["breakdown"]["allocated_manufacturing_embodied_kg"] == [20.0, 20.0]
        assert sh["breakdown"]["transport_kg"] == [3.0, 3.0]
        assert res["source_tier"] == "category_average"
        assert res["measured"] is False
        assert res["is_estimated"] is True
        assert MISSING_BRAND_PCF_WARNING in res["warnings"]

    @pytest.mark.parametrize(
        "bad_share",
        [0, 0.0, (0, 0), (0.0, 0.25), (-0.1, 0.2), (-0.2, -0.1)],
    )
    def test_ce111_mutation1_secondhand_zero_embodied_rejected_even_with_transport(self, bad_share):
        with pytest.raises(ValueError, match="大于 0|隐含碳"):
            evaluate_green_consumption(
                product_category="laptop_14_inch",
                secondhand_embodied_share=bad_share,
                secondhand_transport_kg=(8.0, 12.0),
            )

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"brand_pcf_verified": False, "source_tier": "measured"},
            {"brand_pcf_verified": False, "source_tier": "brand_verified_pcf"},
            {"brand_pcf_verified": False, "measured": True},
            {"brand_pcf_verified": False, "source_tier": "measured", "measured": True},
        ],
    )
    def test_ce111_mutation2_measured_without_brand_pcf_hard_rejected(self, kwargs):
        with pytest.raises(ValueError, match="无品牌官方 PCF"):
            evaluate_green_consumption(product_category="laptop_14_inch", **kwargs)

    @pytest.mark.parametrize(
        "text,expected_term",
        [
            ("本款再生笔记本实现绝对零碳！", "绝对零碳"),
            ("本产品 100％ 环保，欢迎选购", "100%环保"),
            ("全链路 1 0 0 ％\u3000环 保 认证", "100%环保"),
            ("严选 绝\u200b对 零 碳 方案", "绝对零碳"),
            ("全程零排放无负担", "零排放"),
            ("完全无碳生活方式", "完全无碳"),
            ("百分百环保包装", "百分百环保"),
            ("绝对无碳制造工艺", "绝对无碳"),
        ],
    )
    def test_ce111_mutation3_anti_greenwashing_nfkc_whitespace_hard_block(self, text, expected_term):
        audit = check_greenwashing_claims(text)
        assert audit["passed"] is False
        assert audit["blocked"] is True
        assert audit["violation_count"] >= 1
        assert expected_term in audit["violations"]

        with pytest.raises(ValueError, match="硬拦截"):
            assert_no_greenwashing(text)

        sanitized = sanitize_anti_greenwashing(text)
        post_audit = check_greenwashing_claims(sanitized)
        assert post_audit["passed"] is True
        assert post_audit["blocked"] is False
        assert post_audit["violation_count"] == 0


class TestBrandPcfAndOverlapGuards:
    """Missing brand PCF downgrade, verified PCF, and household electricity overlap guard."""

    def test_missing_brand_pcf_forces_category_average_and_warning(self):
        res = evaluate_green_consumption(brand_pcf_verified=False)
        assert res["brand_pcf_verified"] is False
        assert res["source_tier"] == "category_average"
        assert res["measured"] is False
        assert res["is_estimated"] is True
        assert MISSING_BRAND_PCF_WARNING in res["warnings"]
        assert MISSING_BRAND_PCF_WARNING in res["summary"]

    def test_verified_brand_pcf_sets_brand_tier(self):
        res = evaluate_green_consumption(
            brand_pcf_verified=True,
            brand_pcf_source="BrandX 2026 Product Environmental Report",
        )
        assert res["brand_pcf_verified"] is True
        assert res["source_tier"] == "brand_verified_pcf"
        assert res["measured"] is True
        assert res["is_estimated"] is False
        assert res["pcf_source"] == "BrandX 2026 Product Environmental Report"
        assert MISSING_BRAND_PCF_WARNING not in res["warnings"]

    def test_use_phase_overlap_guard_true_and_false(self):
        standalone = evaluate_green_consumption(household_electricity_already_counted=False)
        assert standalone["use_phase_overlap_warning"] is False
        assert standalone["use_phase_accounting_rule"] == "standalone_product_lifecycle"
        assert USE_PHASE_OVERLAP_WARNING not in standalone["warnings"]

        overlapped = evaluate_green_consumption(household_electricity_already_counted=True)
        assert overlapped["use_phase_overlap_warning"] is True
        assert overlapped["use_phase_accounting_rule"] == "exclude_use_phase_from_household_total"
        assert USE_PHASE_OVERLAP_WARNING in overlapped["warnings"]
        assert USE_PHASE_OVERLAP_WARNING in overlapped["summary"]

    def test_custom_note_with_greenwashing_is_sanitized_in_summary(self):
        res = evaluate_green_consumption(
            product_name="绝对零碳笔记本",
            custom_note="商家宣称本品 100％ 环保且零排放",
        )
        assert check_greenwashing_claims(res["summary"])["violation_count"] == 0
        assert check_greenwashing_claims(res["product_name"])["violation_count"] == 0
        assert res["anti_greenwashing_audit"]["passed"] is True

    def test_overlapping_dominance_detection(self):
        res = evaluate_green_consumption(
            product_category="custom_appliance",
            new_embodied_kg=(100.0, 200.0),
            new_annual_use_kg=(30.0, 40.0),
            disposal_kg=(10.0, 20.0),
            new_years=5.0,
            repair_embodied_kg=(20.0, 40.0),
            keep_annual_use_kg=(40.0, 60.0),
            remaining_years=2.0,
            refurbishment_embodied_kg=(10.0, 20.0),
            secondhand_annual_use_kg=(35.0, 50.0),
            secondhand_years=3.0,
        )
        assert res["dominance"] == "overlapping"
        assert check_greenwashing_claims(res["summary"])["passed"] is True


class TestValidationAndBaseToolContract:
    """Input validation and BaseTool contract verification."""

    def test_invalid_intervals_and_years_rejected(self):
        with pytest.raises(ValueError):
            evaluate_green_consumption(new_embodied_kg=(300.0, 200.0))
        with pytest.raises(ValueError):
            evaluate_green_consumption(remaining_years=0)
        with pytest.raises(ValueError):
            evaluate_green_consumption(secondhand_embodied_share=(0.20, 1.50))
        with pytest.raises(ValueError):
            evaluate_green_consumption(new_embodied_kg=(0.0, 0.0))
        with pytest.raises(ValueError):
            evaluate_green_consumption(product_category="unknown_without_params")

    def test_all_forbidden_terms_constant_defined(self):
        assert FORBIDDEN_GREENWASHING_TERMS == (
            "绝对零碳",
            "零排放",
            "100%环保",
            "完全无碳",
            "百分百环保",
            "绝对无碳",
        )
        assert DEFAULT_SECONDHAND_EMBODIED_SHARE == (0.20, 0.30)

    def test_base_tool_contract_and_execution(self):
        tool = GreenConsumptionLcaTool()
        assert isinstance(tool, BaseTool)
        assert tool.name == "green_consumption_lca"
        assert isinstance(tool.description, str) and len(tool.description) > 10
        assert isinstance(tool.parameters, list) and len(tool.parameters) >= 5

        schema = tool.get_schema()
        assert schema["name"] == "green_consumption_lca"
        assert schema["parameters"]["type"] == "object"
        assert "product_category" in schema["parameters"]["properties"]
        assert "secondhand_embodied_share" in schema["parameters"]["properties"]

        ok_res = tool.execute(product_category="laptop_14_inch", household_electricity_already_counted=True)
        assert isinstance(ok_res, ToolResult)
        assert ok_res.success is True
        assert tool.status == ToolStatus.SUCCESS
        assert ok_res.data["options"]["keep_or_repair"]["annual_carbon_kg"] == [30.00, 45.50]
        assert ok_res.data["options"]["secondhand"]["annual_carbon_kg"] == [36.50, 66.67]
        assert ok_res.data["options"]["new_high_efficiency"]["annual_carbon_kg"] == [69.50, 104.75]
        assert ok_res.metadata["use_phase_overlap_warning"] is True
        assert ok_res.metadata["anti_greenwashing_passed"] is True

        # Reject zero secondhand embodied share via tool execute
        fail_res = tool.execute(
            product_category="laptop_14_inch",
            secondhand_embodied_share=[0, 0],
            secondhand_transport_kg=[5, 5],
        )
        assert fail_res.success is False
        assert tool.status == ToolStatus.FAILED
        assert fail_res.error

        # Reject measured=True without brand PCF via tool execute
        fail_pcf = tool.execute(
            product_category="laptop_14_inch",
            brand_pcf_verified=False,
            source_tier="measured",
            measured=True,
        )
        assert fail_pcf.success is False
        assert tool.status == ToolStatus.FAILED
        assert fail_pcf.error
