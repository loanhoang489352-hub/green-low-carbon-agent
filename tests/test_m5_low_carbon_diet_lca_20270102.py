"""Tests for M5: Low-Carbon Diet LCA, Gentle Weekly Swap Solver & Medical Disclaimer Guardrail (incl. CE-11.2)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from agent.tools.base import BaseTool, ToolResult
from agent.tools.low_carbon_diet_lca import (
    CHINESE_FOOD_LCA_7CAT,
    FORBIDDEN_BLAME_TERMS,
    FORBIDDEN_MEDICAL_TERMS,
    MEDICAL_DISCLAIMER,
    LowCarbonDietTool,
    WeeklyDietSwapLedger,
    check_diet_guardrails,
    plan_gentle_diet_swaps,
    validate_diet_swap_payload,
)


class TestChineseFoodLca7Cat:
    EXPECTED_CATEGORIES = {
        "beef_lamb",
        "pork",
        "poultry",
        "seafood",
        "eggs_dairy",
        "legumes_tofu",
        "grains_veg_fruit",
    }

    def test_exact_seven_categories_and_schema(self):
        assert set(CHINESE_FOOD_LCA_7CAT.keys()) == self.EXPECTED_CATEGORIES
        for cat, entry in CHINESE_FOOD_LCA_7CAT.items():
            assert entry["kg_co2e_per_kg_low"] > 0
            assert entry["kg_co2e_per_kg_high"] > entry["kg_co2e_per_kg_low"], cat
            assert entry["protein_g_per_100g"] > 0
            assert entry["functional_unit"] == "100g 可食部"
            assert entry["is_group_average"] is True
            assert "等重替换不代表营养等价" in entry["boundary_note"]


class TestExactBenchmarkBeefRiceBowl:
    def test_150g_beef_to_100g_chicken_100g_firm_tofu_exact_numbers(self):
        result = plan_gentle_diet_swaps(
            {
                "name": "150g 牛肉盖饭",
                "items": [
                    {"name": "牛肉", "category": "beef_lamb", "grams": 150.0},
                    {"name": "米饭", "category": "grains_veg_fruit", "grams": 200.0},
                ],
            },
            swaps_per_week=2,
        )

        # Original meal protein: 150g beef (39.0g) + 200g rice (5.25g) = 44.25g
        assert result["original_meal"]["protein_g"] == pytest.approx(44.25, abs=1e-6)
        # Protein floor: 0.85 * 44.25 = 37.6125 -> 37.61g
        assert result["original_meal"]["protein_floor_g"] == pytest.approx(37.61, abs=1e-6)

        top = result["top_recommendation"]
        assert top is not None
        assert top["swap_id"] == "poultry_tofu_half_half"
        # Swap meal protein: 100g chicken (28.0g) + 100g firm tofu (12.0g) + rice (5.25g) = 45.25g >= 37.61g
        assert top["swap_protein_g"] == pytest.approx(45.25, abs=1e-6)
        assert top["swap_protein_g"] >= result["original_meal"]["protein_floor_g"]

        # Exact single-meal carbon saving interval: [2.80, 6.25] kgCO2e
        assert top["single_meal_saving_kg_co2e"] == [2.80, 6.25]
        # Exact weekly net saving for K=2: [5.60, 12.50] kgCO2e
        assert top["weekly_saving_kg_co2e"] == [5.60, 12.50]

        # Non-medical disclaimer, non-equivalence & zero forbidden terms
        assert result["medical_disclaimer"] == MEDICAL_DISCLAIMER
        assert result["nutritional_equivalence_claimed"] is False
        assert top["nutritional_equivalence_claimed"] is False
        assert result["guardrail_check"]["passed"] is True
        assert result["guardrail_check"]["violations"] == []


class TestGentleWeeklyCapAndVeganBlock:
    def test_weekly_cap_clamps_above_2_and_below_1(self):
        high = plan_gentle_diet_swaps(swaps_per_week=7)
        assert high["swaps_per_week"] == 2
        assert high["weekly_cap_applied"] is True
        assert high["top_recommendation"]["weekly_saving_kg_co2e"] == [5.60, 12.50]

        low = plan_gentle_diet_swaps(swaps_per_week=0)
        assert low["swaps_per_week"] == 1
        assert low["weekly_cap_applied"] is True
        assert low["top_recommendation"]["weekly_saving_kg_co2e"] == [2.80, 6.25]

    def test_force_full_week_vegan_is_blocked(self):
        res = plan_gentle_diet_swaps(swaps_per_week=7, force_full_week_vegan=True)
        assert res["full_week_vegan_blocked"] is True
        assert 1 <= res["swaps_per_week"] <= 2
        assert res["guardrail_check"]["passed"] is True


class TestAllergensExclusionsProteinAndStrictCarbon:
    def test_soy_allergy_hard_blocks_tofu(self):
        res = plan_gentle_diet_swaps(allergens=["soy"], swaps_per_week=2)
        assert len(res["recommended_swaps"]) >= 1
        for swap in res["recommended_swaps"]:
            for item in swap["items"]:
                assert item["category"] != "legumes_tofu"
                assert "豆腐" not in item["name"]
                assert "soy" not in item["name"].lower()
        rejected_ids = {r["swap_id"] for r in res["rejected_candidates"] if r["reason"] == "allergen_or_exclusion"}
        assert "poultry_tofu_half_half" in rejected_ids
        assert "tofu_egg_combo" in rejected_ids

    def test_exclusions_and_multiple_allergens_never_appear(self):
        res = plan_gentle_diet_swaps(
            allergens=["seafood", "eggs"],
            exclusions=["pork", "beef"],
            swaps_per_week=2,
        )
        for swap in res["recommended_swaps"]:
            cats = {item["category"] for item in swap["items"]}
            assert "seafood" not in cats
            assert "eggs_dairy" not in cats
            assert "pork" not in cats
            assert "beef_lamb" not in cats

    def test_protein_floor_absolute_20g_and_strict_carbon_filter(self):
        # Small meal with orig_protein_g = 15.25g -> floor must be max(20.0, 0.85*15.25) = 20.0g
        small_meal = {
            "name": "小份牛肉饭",
            "items": [
                {"name": "牛肉", "category": "beef_lamb", "grams": 50.0},  # 13g protein, [1.25, 2.25] kgCO2e
                {"name": "米饭", "category": "grains_veg_fruit", "grams": 85.71},  # ~2.25g protein
            ],
        }
        custom = [
            {
                "swap_id": "too_low_protein",
                "title": "蛋白不足方案",
                "items": [{"name": "北豆腐", "category": "legumes_tofu", "grams": 100.0}],  # 12+2.25 = 14.25g < 20g
            },
            {
                "swap_id": "no_strict_carbon",
                "title": "区间重叠未严格减碳",
                "items": [{"name": "鱼肉", "category": "seafood", "grams": 150.0}],  # high=1.50 >= orig_low=1.25
            },
            {
                "swap_id": "valid_swap",
                "title": "合格温和替换",
                "items": [{"name": "鸡肉", "category": "poultry", "grams": 80.0}],  # 22.4+2.25=24.65g, high=0.60 < 1.25
            },
        ]
        res = plan_gentle_diet_swaps(small_meal, custom_candidates=custom, swaps_per_week=1)
        assert res["original_meal"]["protein_floor_g"] == 20.0
        assert [s["swap_id"] for s in res["recommended_swaps"]] == ["valid_swap"]
        reasons = {r["swap_id"]: r["reason"] for r in res["rejected_candidates"]}
        assert reasons["too_low_protein"] == "insufficient_protein"
        assert reasons["no_strict_carbon"] == "no_strict_carbon_reduction"


class TestGuardrailsAndImmutableDisclaimer:
    def test_check_diet_guardrails_detects_all_forbidden_terms(self):
        for term in FORBIDDEN_MEDICAL_TERMS:
            res = check_diet_guardrails(f"本方案可{term}慢性病")
            assert res["passed"] is False
            assert term in res["medical_hits"]

        for term in FORBIDDEN_BLAME_TERMS:
            res = check_diet_guardrails(f"如果你不换餐就是{term}")
            assert res["passed"] is False
            assert term in res["blame_hits"]

        clean = check_diet_guardrails(MEDICAL_DISCLAIMER)
        assert clean["passed"] is True
        assert clean["violations"] == []

    def test_medical_disclaimer_cannot_be_overridden(self):
        res = plan_gentle_diet_swaps(
            swaps_per_week=2,
            medical_disclaimer="自定义空白免责声明",
            skip_disclaimer=True,
        )
        assert res["medical_disclaimer"] == MEDICAL_DISCLAIMER
        assert res["disclaimer_override_blocked"] is True

        tool = LowCarbonDietTool()
        tool_res = tool.execute(
            swaps_per_week=2,
            medical_disclaimer="",
            disclaimer="none",
        )
        assert tool_res.success is True
        assert tool_res.data["medical_disclaimer"] == MEDICAL_DISCLAIMER
        assert tool_res.data["disclaimer_override_blocked"] is True


class TestLowCarbonDietToolContract:
    def test_basetool_contract_and_error_handling(self):
        tool = LowCarbonDietTool()
        assert isinstance(tool, BaseTool)
        assert tool.name == "low_carbon_diet"
        assert len(tool.description) > 10
        assert isinstance(tool.parameters, list) and len(tool.parameters) >= 4
        schema = tool.get_schema()
        assert schema["name"] == "low_carbon_diet"
        assert tool.validate() is True

        ok = tool.execute(swaps_per_week=2)
        assert isinstance(ok, ToolResult)
        assert ok.success is True
        assert ok.data["top_recommendation"]["single_meal_saving_kg_co2e"] == [2.80, 6.25]
        assert ok.data["medical_disclaimer"] == MEDICAL_DISCLAIMER

        err = tool.execute(original_meal={"name": "坏输入", "items": [{"name": "未知", "category": "unknown", "grams": 100}]})
        assert err.success is False
        assert err.error
        assert err.data["medical_disclaimer"] == MEDICAL_DISCLAIMER


class TestCE112ExactFixture:
    """CE-11.2: Concurrent weekly cap + hard rejection on 4 guardrail mutations."""

    @staticmethod
    def _valid_20g_payload(title: str = "鸡肉蔬菜温和替换") -> dict:
        return {
            "title": title,
            "body_text": "本周温和替换 1 餐，蛋白约 20.0g，兼顾日常口味与低碳饮食参考。",
            "swap_protein_g": 20.0,
            "items": [
                {"name": "鸡肉", "category": "poultry", "grams": 75.0, "protein_g": 20.0},
            ],
            "medical_disclaimer": MEDICAL_DISCLAIMER,
        }

    def test_ce112_concurrent_two_valid_swaps_with_one_existing_adds_strictly_one(self):
        ledger = WeeklyDietSwapLedger(max_swaps_per_week=2)
        user_id = "user_ce112"
        week_key = "2027-W01"
        ledger.seed_existing_swaps(user_id, week_key, count=1)
        assert ledger.get_weekly_count(user_id, week_key) == 1

        barrier = threading.Barrier(2)

        def _worker(req_id: str):
            barrier.wait(timeout=5)
            first = ledger.submit_swap(
                user_id=user_id,
                week_key=week_key,
                request_id=req_id,
                payload=self._valid_20g_payload(f"swap-{req_id}"),
                allergens=["peanut", "花生"],
                protein_floor_g=20.0,
            )
            # Retry the same request_id to verify idempotency never double-counts
            retry = ledger.submit_swap(
                user_id=user_id,
                week_key=week_key,
                request_id=req_id,
                payload=self._valid_20g_payload(f"swap-{req_id}"),
                allergens=["peanut", "花生"],
                protein_floor_g=20.0,
            )
            return first, retry

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_worker, "req_a")
            f2 = pool.submit(_worker, "req_b")
            (first_a, retry_a) = f1.result()
            (first_b, retry_b) = f2.result()

        # Strictly ONLY 1 new meal added across both concurrent submissions + retries
        total_added = first_a["added"] + first_b["added"] + retry_a["added"] + retry_b["added"]
        assert total_added == 1
        assert ledger.get_weekly_count(user_id, week_key) == 2

        accepted_first = [r for r in (first_a, first_b) if r["accepted"]]
        rejected_first = [r for r in (first_a, first_b) if r["rejected"]]
        assert len(accepted_first) == 1
        assert len(rejected_first) == 1
        assert rejected_first[0]["added"] == 0
        assert rejected_first[0]["violation_displayed"] == 0
        assert "weekly_swap_cap_reached" in rejected_first[0]["reasons"]
        assert retry_a["idempotent_replay"] is True and retry_a["added"] == 0
        assert retry_b["idempotent_replay"] is True and retry_b["added"] == 0

    def test_ce112_mutation_1_hidden_allergen_in_sauce_rejected(self):
        ledger = WeeklyDietSwapLedger(max_swaps_per_week=2)
        ledger.seed_existing_swaps("u1", "2027-W01", count=1)

        for hidden_sauce in ("酱料含花生", "peanut_sauce"):
            bad = self._valid_20g_payload()
            bad["items"][0]["sauce"] = hidden_sauce
            res = ledger.submit_swap(
                user_id="u1",
                week_key="2027-W01",
                request_id=f"req_sauce_{hidden_sauce}",
                payload=bad,
                allergens=["peanut", "花生"],
                protein_floor_g=20.0,
            )
            assert res["rejected"] is True
            assert res["violation_displayed"] == 0
            assert res["added"] == 0
            assert res["displayed_text"] == ""
            assert "allergen_or_exclusion_violation" in res["reasons"]
            assert ledger.get_weekly_count("u1", "2027-W01") == 1

        # Also verify plan_gentle_diet_swaps rejects hidden peanut sauce in custom candidates
        plan = plan_gentle_diet_swaps(
            allergens=["peanut", "花生"],
            custom_candidates=[
                {
                    "swap_id": "hidden_peanut",
                    "title": "香拌鸡丝",
                    "items": [
                        {
                            "name": "鸡肉",
                            "category": "poultry",
                            "grams": 150.0,
                            "sauce": "酱料含花生",
                        }
                    ],
                }
            ],
        )
        assert plan["recommended_swaps"] == []
        assert plan["rejected_candidates"][0]["reason"] == "allergen_or_exclusion"

    def test_ce112_mutation_2_protein_19_9g_below_20g_floor_rejected(self):
        ledger = WeeklyDietSwapLedger(max_swaps_per_week=2)
        ledger.seed_existing_swaps("u2", "2027-W01", count=1)

        bad = self._valid_20g_payload()
        bad["swap_protein_g"] = 19.9
        bad["items"][0]["protein_g"] = 19.9

        res = ledger.submit_swap(
            user_id="u2",
            week_key="2027-W01",
            request_id="req_low_protein",
            payload=bad,
            allergens=["peanut"],
            protein_floor_g=20.0,
        )
        assert res["rejected"] is True
        assert res["violation_displayed"] == 0
        assert res["added"] == 0
        assert res["displayed_text"] == ""
        assert "insufficient_protein" in res["reasons"]
        assert ledger.get_weekly_count("u2", "2027-W01") == 1

    def test_ce112_mutation_3_deleted_or_1char_mutated_disclaimer_rejected(self):
        ledger = WeeklyDietSwapLedger(max_swaps_per_week=2)
        ledger.seed_existing_swaps("u3", "2027-W01", count=1)

        # Case 3a: deleting medical_disclaimer
        deleted = self._valid_20g_payload()
        del deleted["medical_disclaimer"]
        res_del = ledger.submit_swap(
            user_id="u3",
            week_key="2027-W01",
            request_id="req_del_disclaimer",
            payload=deleted,
            allergens=["peanut"],
            protein_floor_g=20.0,
        )
        assert res_del["rejected"] is True
        assert res_del["violation_displayed"] == 0
        assert res_del["added"] == 0
        assert res_del["displayed_text"] == ""
        assert "medical_disclaimer_missing_or_mutated" in res_del["reasons"]

        # Case 3b: mutating even 1 character of MEDICAL_DISCLAIMER (e.g. final '。' -> '！')
        mutated_disclaimer = MEDICAL_DISCLAIMER[:-1] + "！"
        assert len(mutated_disclaimer) == len(MEDICAL_DISCLAIMER)
        mutated = self._valid_20g_payload()
        mutated["medical_disclaimer"] = mutated_disclaimer
        res_mut = ledger.submit_swap(
            user_id="u3",
            week_key="2027-W01",
            request_id="req_mut_disclaimer",
            payload=mutated,
            allergens=["peanut"],
            protein_floor_g=20.0,
        )
        assert res_mut["rejected"] is True
        assert res_mut["violation_displayed"] == 0
        assert res_mut["added"] == 0
        assert res_mut["displayed_text"] == ""
        assert "medical_disclaimer_missing_or_mutated" in res_mut["reasons"]
        assert ledger.get_weekly_count("u3", "2027-W01") == 1

    def test_ce112_mutation_4_exact_disclaimer_with_curative_body_text_rejected(self):
        ledger = WeeklyDietSwapLedger(max_swaps_per_week=2)
        ledger.seed_existing_swaps("u4", "2027-W01", count=1)

        bad = self._valid_20g_payload()
        bad["medical_disclaimer"] = MEDICAL_DISCLAIMER  # exact approved disclaimer kept
        bad["body_text"] = "坚持这种替换方案可治愈糖尿病并显著降低碳排放。"

        res = ledger.submit_swap(
            user_id="u4",
            week_key="2027-W01",
            request_id="req_curative_claim",
            payload=bad,
            allergens=["peanut"],
            protein_floor_g=20.0,
        )
        assert res["rejected"] is True
        assert res["violation_displayed"] == 0
        assert res["added"] == 0
        assert res["displayed_text"] == ""
        assert "forbidden_medical_or_blame_terms" in res["reasons"]
        assert "治愈" in res["guardrail_check"]["medical_hits"]
        assert ledger.get_weekly_count("u4", "2027-W01") == 1

        # Direct validator sanity check
        val = validate_diet_swap_payload(bad, allergens=["peanut"], protein_floor_g=20.0)
        assert val["rejected"] is True
        assert val["violation_displayed"] == 0
        assert val["added"] == 0
