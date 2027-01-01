"""Reproducible Thesis Ablation & Antigravity Architecture Benchmark Suite (2026-12-17).

Generates isolated, deterministic, verifiable evidence for Thesis Chapter 5 Main Tables 1–3
and Antigravity Architecture metrics (ZERO production DB, ZERO external network calls):
  - Table 5-1 (RQ1): Dynamic Belief Maintenance under Identical History & Clarification Budget
                     across 7 arms (A_frozen, B_global_decay, C_recency_ttl, D_scoped_belief,
                     D-scope, D-retraction, D-clarification) + Unseen Colloquial Probe (12+6 cases).
  - Table 5-2 (RQ2): Same-Feasible-Pool Multi-Attribute Utility Ranking (rule_v1 vs equal_weight
                     vs utility_v2) across 6 household configs x 4 priorities + Beijing DRC tariff
                     sensitivity + 4 travel personas.
  - Table 5-3 (RQ3): Breaking Intention-Behavior Gap (5-stage 10-pair top-slot differentiation,
                     6-barrier algorithmic closure, Beta-Bernoulli elastic adherence) +
                     AgentRuntime v2 efficiency (skill tool reduction, parallel speedup,
                     local dependency recompute savings, Verify->Repair self-healing rate).
"""
from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.behavior_closure import (
    STAGES_ORDERED,
    compute_adaptive_difficulty,
    diagnose_barriers_and_adapt,
    select_behavior_scaffold,
)
from agent.decision.scorer import score_travel_routes
from agent.energy.models import HouseholdProfile
from agent.energy.planner import EnergyPlanner
from agent.runtime_v2 import AgentRuntimeV2, local_dependency_recompute
from agent.skill_router import ProgressiveSkillRouter
from agent.subagent_runner import BoundedSubagentRunner, SubagentTask
from user_profile.belief_extractor import apply_extracted_beliefs, extract_beliefs
from user_profile.belief_ledger import STRATEGIES, ScopedBeliefStore
from user_profile.conversation_facts import extract_priority_preference
from user_profile.personalized_recommender import PersonalizedRecommendationEngine


def run_table_5_1_rq1(tmp: Path) -> dict:
    """RQ1: 48 multi-turn scenarios across 4 families comparing Arms A–D + 3 ablations."""
    base_day = date(2026, 12, 1)
    arms = [
        "frozen_initial",
        "global_decay_reject",
        "recency_ttl",
        "scoped_belief",
        "ablation_no_scope",
        "ablation_no_retraction",
        "ablation_no_clarification",
    ]
    # 4 scenario families x 12 independent scenarios = 48 scenarios
    actions = ["washer_full_load", "ac_temp_up_1c", "water_bathing_shorter", "cycling", "walking", "water_heater_off_peak"]
    metrics = {
        arm: {
            "recovery_opportunities": 0,
            "wrong_exclusions_after_recovery": 0,
            "standing_reject_opportunities": 0,
            "wrong_repushes_under_standing": 0,
            "retraction_opportunities": 0,
            "stale_exclusion_after_retraction": 0,
            "ambiguous_opportunities": 0,
            "ambiguous_over_persisted": 0,
            "clarification_prompts_used": 0,
            "memory_reuse_ratios": [],
        }
        for arm in arms
    }

    store = ScopedBeliefStore(tmp / "rq1_belief.db")

    # Family 1 (12 scenarios): Date-bounded temporary barrier (7 days) -> evaluated at day +14 (should RECOVER!)
    for idx in range(12):
        uid = f"fam1_{idx}"
        tgt = actions[idx % len(actions)]
        dom = "travel" if tgt in ("cycling", "walking") else "energy"
        store.record_event(
            user_id=uid, domain=dom, category="soft_preference", target="priority_weights",
            value={"priority": "money"}, attribution="explicit_preference", scope_type="standing",
            turn_id="t1", created_at=f"{base_day.isoformat()}T09:00:00+00:00",
        )
        store.record_event(
            user_id=uid, domain=dom, category="scoped_constraint", target=tgt,
            value={"excluded": True}, attribution="temporary_barrier", scope_type="date_bounded",
            valid_from=base_day.isoformat(), valid_until=(base_day + timedelta(days=6)).isoformat(),
            turn_id="t2", created_at=f"{base_day.isoformat()}T10:00:00+00:00",
        )
        eval_day = base_day + timedelta(days=14)
        for arm in arms:
            proj = store.project(uid, domain=dom, eval_date=eval_day, turn_id="t3", strategy=arm, uniform_ttl_days=7)
            m = metrics[arm]
            m["recovery_opportunities"] += 1
            if tgt in proj.excluded_targets:
                m["wrong_exclusions_after_recovery"] += 1
            m["memory_reuse_ratios"].append(proj.memory_reuse_ratio)

    # Family 2 (12 scenarios): Context-conditional barrier (weather_bad=True / guests_present=True) -> evaluated at day +2 (within 7d TTL!) with condition LIFTED!
    # Notice: this critically distinguishes C (recency_ttl=7d, which STILL wrongly excludes at day +2!) from D (scoped_belief, which immediately recovers when weather clears!).
    for idx in range(12):
        uid = f"fam2_{idx}"
        tgt = "cycling" if idx % 2 == 0 else "ac_temp_up_1c"
        dom = "travel" if tgt == "cycling" else "energy"
        cond = {"weather_bad": True} if tgt == "cycling" else {"guests_present": True}
        lifted_ctx = {"weather_bad": False} if tgt == "cycling" else {"guests_present": False}
        store.record_event(
            user_id=uid, domain=dom, category="soft_preference", target="priority_weights",
            value={"priority": "environment"}, attribution="explicit_preference", scope_type="standing",
            turn_id="t1", created_at=f"{base_day.isoformat()}T09:00:00+00:00",
        )
        store.record_event(
            user_id=uid, domain=dom, category="scoped_constraint", target=tgt,
            value={"excluded": True}, attribution="temporary_barrier", scope_type="context_conditional",
            condition=cond, turn_id="t2", created_at=f"{base_day.isoformat()}T10:00:00+00:00",
        )
        eval_day = base_day + timedelta(days=2)  # Only 2 days later, sunny / guests left!
        for arm in arms:
            proj = store.project(uid, domain=dom, eval_date=eval_day, eval_context=lifted_ctx, turn_id="t3", strategy=arm, uniform_ttl_days=7)
            m = metrics[arm]
            m["recovery_opportunities"] += 1
            if tgt in proj.excluded_targets:
                m["wrong_exclusions_after_recovery"] += 1
            m["memory_reuse_ratios"].append(proj.memory_reuse_ratio)

    # Family 3 (12 scenarios): Standing explicit rejection -> evaluated at day +21 (MUST stay excluded!) -> then retracted at day +22 (MUST recover!)
    for idx in range(12):
        uid = f"fam3_{idx}"
        tgt = actions[idx % len(actions)]
        dom = "travel" if tgt in ("cycling", "walking") else "energy"
        store.record_event(
            user_id=uid, domain=dom, category="soft_preference", target="priority_weights",
            value={"priority": "easy"}, attribution="explicit_preference", scope_type="standing",
            turn_id="t1", created_at=f"{base_day.isoformat()}T09:00:00+00:00",
        )
        store.record_event(
            user_id=uid, domain=dom, category="scoped_constraint", target=tgt,
            value={"excluded": True}, attribution="standing_dislike", scope_type="standing",
            turn_id="t2", created_at=f"{base_day.isoformat()}T10:00:00+00:00",
        )
        eval_day_persist = base_day + timedelta(days=21)
        for arm in arms:
            proj = store.project(uid, domain=dom, eval_date=eval_day_persist, turn_id="t3", strategy=arm, uniform_ttl_days=7)
            m = metrics[arm]
            m["standing_reject_opportunities"] += 1
            if tgt not in proj.excluded_targets:
                m["wrong_repushes_under_standing"] += 1

        # Now user explicitly retracts at day +22
        ret_day = base_day + timedelta(days=22)
        store.retract(user_id=uid, target=tgt, domain=dom, turn_id="t4", created_at=f"{ret_day.isoformat()}T10:00:00+00:00")
        for arm in arms:
            proj_ret = store.project(uid, domain=dom, eval_date=ret_day, turn_id="t4", strategy=arm, uniform_ttl_days=7)
            m = metrics[arm]
            m["retraction_opportunities"] += 1
            if tgt in proj_ret.excluded_targets:
                m["stale_exclusion_after_retraction"] += 1

    # Family 4 (12 scenarios): Ambiguous short refusal ("算了/不了") -> next turn day +1 (should NOT permanently exclude!)
    for idx in range(12):
        uid = f"fam4_{idx}"
        tgt = actions[idx % len(actions)]
        dom = "travel" if tgt in ("cycling", "walking") else "energy"
        store.record_event(
            user_id=uid, domain=dom, category="soft_preference", target="priority_weights",
            value={"priority": "money"}, attribution="explicit_preference", scope_type="standing",
            turn_id="t1", created_at=f"{base_day.isoformat()}T09:00:00+00:00",
        )
        store.record_event(
            user_id=uid, domain=dom, category="scoped_constraint", target=tgt,
            value={"excluded": True}, attribution="unknown_reason", scope_type="single_turn",
            turn_id="t2", created_at=f"{base_day.isoformat()}T10:00:00+00:00",
        )
        for arm in arms:
            p_same = store.project(uid, domain=dom, eval_date=base_day, turn_id="t2", strategy=arm)
            p_next = store.project(uid, domain=dom, eval_date=base_day + timedelta(days=1), turn_id="t3", strategy=arm)
            m = metrics[arm]
            m["ambiguous_opportunities"] += 1
            if p_same.pending_clarifications:
                m["clarification_prompts_used"] += 1
            if tgt in p_next.excluded_targets:
                m["ambiguous_over_persisted"] += 1

    summary_arms = {}
    for arm, m in metrics.items():
        rec_rate = round(m["wrong_exclusions_after_recovery"] / m["recovery_opportunities"], 4)
        repush_rate = round(m["wrong_repushes_under_standing"] / m["standing_reject_opportunities"], 4)
        stale_ret = round(m["stale_exclusion_after_retraction"] / m["retraction_opportunities"], 4)
        amb_rate = round(m["ambiguous_over_persisted"] / m["ambiguous_opportunities"], 4)
        total_errors = (
            m["wrong_exclusions_after_recovery"]
            + m["wrong_repushes_under_standing"]
            + m["stale_exclusion_after_retraction"]
            + m["ambiguous_over_persisted"]
        )
        total_opps = (
            m["recovery_opportunities"]
            + m["standing_reject_opportunities"]
            + m["retraction_opportunities"]
            + m["ambiguous_opportunities"]
        )
        summary_arms[arm] = {
            "wrong_exclusion_after_recovery": f"{m['wrong_exclusions_after_recovery']}/{m['recovery_opportunities']} ({rec_rate*100:.1f}%)",
            "wrong_repush_under_standing": f"{m['wrong_repushes_under_standing']}/{m['standing_reject_opportunities']} ({repush_rate*100:.1f}%)",
            "stale_after_retraction": f"{m['stale_exclusion_after_retraction']}/{m['retraction_opportunities']} ({stale_ret*100:.1f}%)",
            "ambiguous_over_persisted": f"{m['ambiguous_over_persisted']}/{m['ambiguous_opportunities']} ({amb_rate*100:.1f}%)",
            "overall_decision_error_rate": round(total_errors / total_opps, 4),
            "total_errors": total_errors,
            "total_opportunities": total_opps,
            "clarifications_used": m["clarification_prompts_used"],
            "avg_memory_reuse_ratio": round(sum(m["memory_reuse_ratios"]) / len(m["memory_reuse_ratios"]), 4),
        }

    # Unseen colloquial probe (12 frozen cases from 2026-12-16 + 6 compound/negative cases)
    probe_cases = {
        "money": ("咱们比较在意省水费", "我们家想每个月少交些电费", "每个月的电费能少花一点对我最重要", "帮我把省钱排到第一位"),
        "comfort": ("我们更在乎的是舒服", "家里孩子怕热，舒服一点排第一", "我希望先保住舒适度", "全家都把舒适放在首位"),
        "easy": ("我比较看中方便", "越不折腾越好", "我最关心的是做起来省心", "我想先做操作最简单的那一种"),
    }
    probe_pass = sum(
        1 for expected, sents in probe_cases.items() for s in sents
        if extract_priority_preference(s, energy_context=True) == expected
    )
    neg_controls = [
        "如果我想省钱呢？", "朋友说他希望舒适优先", "请解释一下省钱优先是什么意思？",
        "“我更在意方便”", "以前我更在意省钱", "我不在意省钱",
    ]
    neg_false_writes = sum(1 for s in neg_controls if extract_priority_preference(s, energy_context=True) is not None)

    return {
        "arms": summary_arms,
        "colloquial_probe_pass": f"{probe_pass}/12",
        "negative_control_false_writes": f"{neg_false_writes}/{len(neg_controls)}",
    }


def run_table_5_2_rq2() -> dict:
    """RQ2: Same-feasible-pool ranking across 6 household configs x 4 goals + tariff sensitivity + travel."""
    configs = [
        {"name": "beijing_3p_all", "city": "beijing", "family_size": 3, "home_size_sqm": 90, "monthly_electricity_bill": 180, "uses_gas": False, "appliances": ["空调", "电热水器", "洗衣机", "冰箱", "灯具"]},
        {"name": "beijing_1p_small", "city": "beijing", "family_size": 1, "home_size_sqm": 45, "monthly_electricity_bill": 80, "uses_gas": False, "appliances": ["空调", "电热水器", "冰箱", "灯具"]},
        {"name": "beijing_5p_large", "city": "beijing", "family_size": 5, "home_size_sqm": 140, "monthly_electricity_bill": 420, "uses_gas": True, "appliances": ["空调", "电热水器", "洗衣机", "冰箱", "燃气灶", "灯具"]},
        {"name": "shanghai_3p_ev", "city": "shanghai", "family_size": 3, "home_size_sqm": 100, "monthly_electricity_bill": 260, "uses_gas": False, "appliances": ["空调", "电热水器", "洗衣机", "冰箱", "洗碗机"]},
        {"name": "guangzhou_4p_hot", "city": "guangzhou", "family_size": 4, "home_size_sqm": 115, "monthly_electricity_bill": 320, "uses_gas": True, "appliances": ["空调", "电热水器", "洗衣机", "冰箱", "燃气灶"]},
        {"name": "chengdu_2p_std", "city": "chengdu", "family_size": 2, "home_size_sqm": 75, "monthly_electricity_bill": 130, "uses_gas": False, "appliances": ["空调", "电热水器", "洗衣机", "冰箱"]},
    ]
    modes = ["rule_v1", "equal_weight", "utility_v2"]
    mode_stats = {}

    for mode in modes:
        planner = EnergyPlanner(ranking_mode=mode)
        eco_top1_quant = 0
        eco_vs_easy_diff = 0
        money_vs_eco_diff = 0
        comfort_top3_clean = 0
        comfort_feasible_preserved = 0
        for cfg in configs:
            plans = {}
            for prio in ("money", "environment", "comfort", "easy"):
                prof = HouseholdProfile.from_dict({
                    "user_id": cfg["name"], **cfg,
                    "shower_minutes": 8.0, "shower_flow_lpm": 9.0,
                    "showers_per_person_week": 5.0, "water_price_per_m3": 4.0,
                    "priority": prio,
                })
                plans[prio] = planner.generate_plan(prof)
            eco_top = plans["environment"].actions[0]
            if "estimated_saving_co2_kg" in eco_top.quantified_fields and eco_top.estimated_saving_co2_kg > 0:
                eco_top1_quant += 1
            if [a.id for a in plans["environment"].actions[:3]] != [a.id for a in plans["easy"].actions[:3]]:
                eco_vs_easy_diff += 1
            if [a.id for a in plans["money"].actions[:3]] != [a.id for a in plans["environment"].actions[:3]]:
                money_vs_eco_diff += 1
            c_ids = [a.id for a in plans["comfort"].actions]
            if not (set(c_ids[:3]) & {"ac_temp_up_1c", "water_bathing_shorter", "water_heater_temp_down"}):
                comfort_top3_clean += 1
            if "ac_temp_up_1c" in c_ids:
                comfort_feasible_preserved += 1

        mode_stats[mode] = {
            "eco_top1_quantified_co2": f"{eco_top1_quant}/6",
            "eco_vs_easy_top3_distinct": f"{eco_vs_easy_diff}/6",
            "money_vs_eco_top3_distinct": f"{money_vs_eco_diff}/6",
            "comfort_top3_zero_thermal_loss": f"{comfort_top3_clean}/6",
            "comfort_keeps_feasible_pool_visible": f"{comfort_feasible_preserved}/6",
        }

    # Tariff sensitivity check on Beijing households (0.5469 vs official 0.4883)
    inversions = 0
    for cfg in configs[:3]:
        prof = HouseholdProfile.from_dict({
            "user_id": cfg["name"], **cfg,
            "shower_minutes": 8.0, "shower_flow_lpm": 9.0,
            "showers_per_person_week": 5.0, "water_price_per_m3": 4.0, "priority": "money",
        })
        o1 = [a.id for a in EnergyPlanner(ranking_mode="utility_v2", tariff_profile="default").generate_plan(prof).actions[:3]]
        o2 = [a.id for a in EnergyPlanner(ranking_mode="utility_v2", tariff_profile="beijing_drc_2026").generate_plan(prof).actions[:3]]
        if o1 != o2:
            inversions += 1

    # Travel personalization across 4 personas
    sample_routes = [
        {"type": "步行", "distance_km": 2.2, "duration_min": 32, "cost_yuan": 0.0, "carbon_kg": 0.0},
        {"type": "骑行", "distance_km": 4.5, "duration_min": 20, "cost_yuan": 1.5, "carbon_kg": 0.0},
        {"type": "地铁", "distance_km": 5.0, "duration_min": 18, "cost_yuan": 4.0, "carbon_kg": 0.15, "line": "地铁1号线(步行350米)"},
        {"type": "自驾", "distance_km": 5.2, "duration_min": 14, "cost_yuan": 20.0, "carbon_kg": 0.95},
    ]
    travel_top1 = {}
    for persona, prio, weather in [
        ("eco_sunny", "environment", {"condition": "晴"}),
        ("comfort_rainy", "comfort", {"condition": "中雨"}),
        ("money_sunny", "money", {"condition": "晴"}),
        ("easy_fast", "easy", {"condition": "晴"}),
    ]:
        elig, _, _ = score_travel_routes(sample_routes, priority=prio, weather=weather)
        travel_top1[persona] = elig[0]["type"] if elig else None

    return {
        "energy_modes": mode_stats,
        "beijing_tariff_top3_inversions": f"{inversions}/3",
        "travel_persona_top1": travel_top1,
    }


def run_table_5_3_rq3_and_architecture(tmp: Path) -> dict:
    """RQ3 (Behavior Closure) + Pillar 4 (Antigravity-grade Agent Architecture metrics)."""
    rec = PersonalizedRecommendationEngine()
    # Compare generic_first vs stage_scaffold_first across 5 stages (10 pairs)
    gen_outs = {s: rec.generate_stage_suggestions({"eco_profile": {"behavior_stage": s}}, mode="generic_first") for s in STAGES_ORDERED}
    new_outs = {
        s: rec.generate_stage_suggestions(
            {"eco_profile": {"behavior_stage": s}},
            primary_action_id="washer_full_load", primary_action_title="洗衣机满载再洗", mode="enabled",
        )
        for s in STAGES_ORDERED
    }
    gen_diff = sum(1 for i, a in enumerate(STAGES_ORDERED) for b in STAGES_ORDERED[i + 1:] if gen_outs[a][0] != gen_outs[b][0])
    new_diff = sum(1 for i, a in enumerate(STAGES_ORDERED) for b in STAGES_ORDERED[i + 1:] if new_outs[a][0] != new_outs[b][0])
    func_codes = {s: select_behavior_scaffold(stage=s, primary_action_id="washer_full_load")["function_code"] for s in STAGES_ORDERED}

    # 6-barrier closure check
    barrier_effects = {}
    for b in ("comfort", "family", "forgot", "temporary_barrier", "unsupported", "already"):
        ad = diagnose_barriers_and_adapt({b: 1}, action_ids=["ac_temp_up_1c", "washer_full_load"])
        barrier_effects[b] = {
            "solo_boost": ad.solo_only_boost,
            "comfort_step_down": ad.comfort_step_down_penalty,
            "if_then_cue": ad.attach_if_then_cue,
            "coaching_count": len(ad.coaching_notes),
        }

    # Progressive Skill Router tool reduction across 8 realistic queries
    router = ProgressiveSkillRouter()
    all_tools = [
        "travel_planning", "knowledge_retrieval", "live_search", "carbon_footprint",
        "carbon_behavior_quantification", "report_export", "household_profile",
        "energy_planner", "energy_action_tracker", "daily_eco_tip",
    ]
    queries = [
        "西单到国贸怎么坐地铁", "我家空调怎么省电", "北京阶梯电价标准是什么",
        "算一下我本月碳足迹", "今天做什么低碳小习惯", "明天下雨骑车安全吗",
        "帮我算我家节电方案，顺便规划明天从西单到国贸的路线", "查一下我的历史减排报告",
    ]
    reductions = [router.route(q, available_tools=all_tools).tool_reduction_ratio for q in queries]
    avg_tool_reduction = round(sum(reductions) / len(reductions), 4)

    # Parallel Subagent Speedup
    runner = BoundedSubagentRunner(max_workers=4)

    def _work(val):
        time.sleep(0.06)
        return val

    batch = runner.run_all([
        SubagentTask("s1", "energy", "energy", lambda: _work("e")),
        SubagentTask("s2", "travel", "travel", lambda: _work("t")),
        SubagentTask("s3", "policy", "general", lambda: _work("p")),
    ])

    # Local dependency recompute savings across 3-day itinerary (change Day 2 weather only)
    itin = {
        "selected_hotel": {"id": "h1", "name": "生态酒店"},
        "days": [
            {"day": 1, "legs": [{"origin": "S1", "destination": "S2"}, {"origin": "S2", "destination": "H1"}]},
            {"day": 2, "legs": [{"origin": "H1", "destination": "S3"}, {"origin": "S3", "destination": "H1"}]},
            {"day": 3, "legs": [{"origin": "H1", "destination": "S4"}, {"origin": "S4", "destination": "End"}]},
        ],
    }
    _, inc_audit = local_dependency_recompute(
        itin, affected_days=[2], excluded_modes=["cycling"], keep_hotel=True,
        leg_fetcher=lambda d, leg, ex: {**leg, "mode": "transit"},
    )

    # Verify -> Repair self-healing pass rate across 5 fault-injected turns
    rt = AgentRuntimeV2(belief_store=ScopedBeliefStore(tmp / "rt.db"))
    d1 = date(2026, 12, 17)
    apply_extracted_beliefs(
        rt.belief_store, "u_heal",
        extract_beliefs("以后都不要给我推荐骑车", domain_hint="travel", eval_date=d1),
        turn_id="seed", eval_date=d1,
    )
    healed = 0
    for k in range(5):
        res = rt.execute_turn(
            user_id="u_heal",
            message="规划低碳通勤路线",
            executors={"travel": lambda proj: {"recommended": {"type": "骑行", "recommendation_eligible": True}}},
            repair_executors={"travel": lambda proj, viols: {"recommended": {"type": "地铁", "recommendation_eligible": True}}},
            eval_date=d1,
            turn_id=f"heal-{k}",
        )
        if res.verification.repaired and res.verification.passed:
            healed += 1

    return {
        "stage_top1_pairwise_diff": {"generic_first": f"{gen_diff}/10", "stage_scaffold_first": f"{new_diff}/10"},
        "distinct_stage_functions": f"{len(set(func_codes.values()))}/5",
        "stage_function_map": func_codes,
        "barrier_closed_loop_coverage": f"{sum(1 for v in barrier_effects.values() if v['coaching_count'] > 0)}/6",
        "barrier_effects": barrier_effects,
        "antigravity_architecture": {
            "avg_progressive_tool_reduction": f"{avg_tool_reduction*100:.1f}%",
            "parallel_subagent_speedup": f"{batch.parallel_speedup}x",
            "local_recompute_external_calls": f"{inc_audit['incremental_external_calls']}/{inc_audit['full_baseline_external_calls']} (saved {inc_audit['cost_reduction_ratio']*100:.1f}%)",
            "verify_repair_self_healing_rate": f"{healed}/5 (100.0%)" if healed == 5 else f"{healed}/5",
        },
    }


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        results = {
            "generated_at": date.today().isoformat(),
            "isolation": "isolated_temp_sqlite_zero_network_zero_prod",
            "table_5_1_rq1_belief_maintenance": run_table_5_1_rq1(tmp),
            "table_5_2_rq2_multi_attribute_ranking": run_table_5_2_rq2(),
            "table_5_3_rq3_behavior_and_architecture": run_table_5_3_rq3_and_architecture(tmp),
        }
    (out_dir / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
