"""Codex-Grade Tri-Paradigm Cognitive Orchestrator:
Plan-and-Execute (Global Plan + Dynamic Re-Planning) + ReAct (Parallel Tools + Mid-Loop Discovery)
+ Reflexion (Intra-Turn Self-Critique + Cross-Turn Verbal Evolution).

Design invariants:
  - Controlled by GREEN_AGENT_COGNITIVE_ENGINE (default "1"); setting "0" falls back cleanly.
  - Preserves all hard guardrails: zero fabricated numbers, strict carbon boundaries,
    owner-scoped Reflexion memory, and dedicated TravelHarness / EnergyHandler contracts.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence

from agent.reflexion_store import (
    ReflexionLesson,
    ReflexionMemoryStore,
    format_reflexion_prompt_block,
)


def cognitive_engine_enabled() -> bool:
    return os.environ.get("GREEN_AGENT_COGNITIVE_ENGINE", "1").strip().lower() not in ("0", "false", "off")


@dataclass
class PlanStep:
    step_id: str
    title: str
    tool_hint: str = ""
    depends_on: List[str] = field(default_factory=list)
    parallel_group: str = ""
    status: str = "pending"  # pending | running | done | failed | replanned | skipped
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GlobalPlan:
    goal: str
    paradigm: str  # plan_execute_reflexion | react_reflexion
    domain: str
    steps: List[PlanStep] = field(default_factory=list)
    replan_count: int = 0
    recalled_lessons: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "goal": self.goal,
            "paradigm": self.paradigm,
            "domain": self.domain,
            "replan_count": self.replan_count,
            "steps": [s.to_dict() for s in self.steps],
            "recalled_lessons": list(self.recalled_lessons),
        }

    def format_prompt_block(self) -> str:
        lines = [
            f"[全局执行计划 · 范式: {self.paradigm}]",
            f"目标: {self.goal}",
            "建议执行步骤（独立步骤可同轮并行调用多个工具；若某工具失败或数据不足请动态换工具或调 discover_tools 补查）：",
        ]
        for s in self.steps:
            dep = f" [依赖 {','.join(s.depends_on)}]" if s.depends_on else ""
            par = f" [可并行:{s.parallel_group}]" if s.parallel_group else ""
            hint = f" → 推荐工具 `{s.tool_hint}`" if s.tool_hint else ""
            lines.append(f"- {s.step_id}. {s.title}{hint}{par}{dep}")
        return "\n".join(lines)


# Patterns that signal a query benefits from flexible multi-tool / sandbox calculation / hybrid planning
_CALC_PAT = re.compile(
    r"回本|多久回本|几年回本|划算|性价比|算一下|帮我算|精算|计算.*(?:电费|补贴|省多少|碳排|差价|成本|收益)|"
    r"(?:峰谷|阶梯)电价.*(?:省|算|划算|多少)|国补.*(?:多少|算|补贴|叠加)|以旧换新.*(?:补贴|回本|划算)|"
    r"对比.*(?:电价|补贴|碳排|方案|能效)|碳普惠.*(?:积分|能得多少|算)"
)
_COMPOUND_PAT = re.compile(
    r"(?:顺便|同时|并且|另外|外加|再帮我|还要|加上|以及).{2,40}(?:查|算|规划|对比|看|推荐|分析|补贴|电价|碳|路线|节能)"
)
_ONTOLOGY_OR_LIVE_PAT = re.compile(
    r"(?:2025|2026).*(?:国补|补贴|标准|能效|电价|电网因子|碳排因子|政策)|"
    r"(?:上海|北京|广东|江苏|浙江|四川|深圳|成都|武汉).*(?:峰谷|阶梯电价|碳普惠|电网因子)"
)


def should_escalate_to_cognitive_engine(
    message: str,
    demand: Any,
    intent_value: str = "",
) -> bool:
    """Decide whether a turn should run through the flexible Tri-Paradigm Cognitive Engine.

    Strictly preserves:
      - cancel / clarify / greet / intake slot answers
      - pure single-domain household energy plans (handled by EnergyHandler)
      - pure single-domain travel routes/itineraries (handled by TravelHarness)
    Escalates:
      - general advice / flexible tasks
      - analytical calculations, tariff/subsidy/payback math, carbon-inclusive math,
        ontology reasoning, or compound multi-tool queries that would otherwise get
        trapped in single-shot RAG without MCP tools or sandbox Python computation.
    """
    if not cognitive_engine_enabled():
        return False
    text = str(message or "").strip()
    if not text:
        return False
    act = getattr(demand, "act", "")
    dom = getattr(demand, "domain", "general")
    rule = getattr(demand, "rule", "") or ""
    if act in ("cancel", "clarify", "greet", "report"):
        return False
    if rule in ("intake_opt_in", "energy_intake_answer", "travel_intake_answer", "fill_slot"):
        return False
    if act == "advise" and dom == "general":
        return True
    # Analytical / tariff-subsidy-payback / compound queries on explain or knowledge_query
    if act == "explain" or intent_value in ("knowledge_query", "question", "advice_request"):
        if _CALC_PAT.search(text) or _COMPOUND_PAT.search(text) or _ONTOLOGY_OR_LIVE_PAT.search(text):
            return True
    return False


def build_global_plan(
    message: str,
    *,
    domain: str = "general",
    available_tools: Iterable[str] = (),
    recalled_lessons: Sequence[ReflexionLesson] = (),
) -> GlobalPlan:
    """Decompose a user request into an explicit GlobalPlan with parallel groups & dependencies."""
    text = str(message or "").strip()
    avail = set(available_tools or ())
    steps: List[PlanStep] = []

    def _pick(preferred: Sequence[str], fallback: str = "") -> str:
        for name in preferred:
            if name in avail:
                return name
        return fallback

    gather_ids: List[str] = []

    from agent.routing.router import lifestyle_calculators
    from agent.skill_router import standalone_mobility
    lookups = standalone_mobility(text)
    if lookups:
        return GlobalPlan(text[:90], "react_reflexion", domain, [
            PlanStep(f"S{i}", "按指定地点核对当前数据，缺项先询问，失败时明确标记未知",
                     tool_hint=_pick((name,))) for i, name in enumerate(lookups, 1)])
    calculations = lifestyle_calculators(text)
    if calculations and not _COMPOUND_PAT.search(text):
        labels = {"diet_consumption_lca": "核实数量和生命周期因子边界，比较替代清单",
                  "ev_and_smart_home_scheduler": "核对电价、设备时段与总功率余量后排程",
                  "carbon_inclusive_ledger": "核对地方口径、已确认行为和凭证差额",
                  "household_energy_budget": "核对匿名增量和月度目标，标记缺报及超支"}
        for name in calculations:
            sid = f"S{len(steps)+1}"
            steps.append(PlanStep(sid, labels[name], tool_hint=_pick((name,))))
            gather_ids.append(sid)
        steps.append(PlanStep(f"S{len(steps)+1}", "缺失输入先请用户补全，区分估算和已核验信息",
                              depends_on=gather_ids))
        return GlobalPlan(text[:90], "react_reflexion", domain, steps)

    # 1. Domain evidence & MCP specialized calculators (can run in parallel!)
    if re.search(r"电价|峰谷|阶梯|电费|谷电", text):
        t = _pick(("mcp_green_domain_server_tariff_calculator", "knowledge_retrieval"), "knowledge_retrieval")
        sid = f"S{len(steps) + 1}"
        steps.append(PlanStep(sid, "核查地区阶梯/峰谷电价与省费测算", tool_hint=t, parallel_group="evidence"))
        gather_ids.append(sid)

    if re.search(r"补贴|国补|以旧换新|换新|1级能效|一级能效|空调|冰箱|洗衣机|热泵", text):
        t = _pick(("mcp_green_domain_server_subsidy_matcher", "knowledge_retrieval"), "knowledge_retrieval")
        sid = f"S{len(steps) + 1}"
        steps.append(PlanStep(sid, "匹配 2025–2026 国补资格与补贴额度", tool_hint=t, parallel_group="evidence"))
        gather_ids.append(sid)

    if re.search(r"碳普惠|碳积分|绿色积分|积分", text):
        t = _pick(("mcp_green_domain_server_carbon_inclusive_estimator", "knowledge_retrieval"), "knowledge_retrieval")
        sid = f"S{len(steps) + 1}"
        steps.append(PlanStep(sid, "估算城市碳普惠积分与激励口径", tool_hint=t, parallel_group="evidence"))
        gather_ids.append(sid)

    if re.search(r"出行|路线|怎么走|通勤|地铁|公交|骑行|打车|从.{1,16}到", text):
        t = _pick(("travel_planning",), "travel_planning")
        sid = f"S{len(steps) + 1}"
        steps.append(PlanStep(sid, "查询实时多方式低碳出行路线与碳排", tool_hint=t, parallel_group="evidence"))
        gather_ids.append(sid)

    if re.search(r"我家|我的画像|家庭.*(?:节能|方案|账单)|节能方案", text):
        t = _pick(("household_profile", "energy_planner"), "household_profile")
        sid = f"S{len(steps) + 1}"
        steps.append(PlanStep(sid, "读取家庭已确认画像与约束边界", tool_hint=t, parallel_group="evidence"))
        gather_ids.append(sid)

    if re.search(r"碳排|减排|碳足迹|CO2|排放因子|电网因子", text):
        t = _pick(("mcp_green_domain_server_ontology_reasoner", "carbon_behavior_quantification", "knowledge_retrieval"), "knowledge_retrieval")
        sid = f"S{len(steps) + 1}"
        steps.append(PlanStep(sid, "检索权威排放因子与本体推理规则", tool_hint=t, parallel_group="evidence"))
        gather_ids.append(sid)

    if re.search(r"最新|新闻|2026|2025|政策|标准|规定", text) and not gather_ids:
        t = _pick(("knowledge_retrieval", "live_search"), "knowledge_retrieval")
        sid = f"S{len(steps) + 1}"
        steps.append(PlanStep(sid, "检索权威知识库并按需联网补查时效政策", tool_hint=t, parallel_group="evidence"))
        gather_ids.append(sid)

    if not gather_ids:
        t = _pick(("knowledge_retrieval", "daily_eco_tip"), "knowledge_retrieval")
        sid = f"S{len(steps) + 1}"
        steps.append(PlanStep(sid, "按需调用知识检索或领域工具获取事实依据", tool_hint=t, parallel_group="evidence"))
        gather_ids.append(sid)

    # 2. Sandboxed Python exact calculation step when math / payback / comparison is requested
    if re.search(r"回本|多久|几年|算|差价|对比|比例|预算|总共|合计|净成本|省多少", text):
        t = _pick(("sandbox_python_calc", "carbon_behavior_quantification"), "sandbox_python_calc")
        sid = f"S{len(steps) + 1}"
        steps.append(PlanStep(sid, "隔离 Python 沙箱精算收益、回本或对比指标", tool_hint=t, depends_on=list(gather_ids)))

    # 3. Calendar / If-Then action closure step if requested
    if re.search(r"日历|提醒|ics|打卡|行动计划|怎么坚持", text):
        t = _pick(("mcp_green_domain_server_ics_action_reminder", "daily_eco_tip"), "")
        sid = f"S{len(steps) + 1}"
        steps.append(PlanStep(sid, "生成可执行 If-Then 行动提醒支架", tool_hint=t, depends_on=list(gather_ids)))

    # 4. Reflexion quality & grounding verification step (always final)
    prev_ids = [s.step_id for s in steps]
    steps.append(PlanStep(
        f"S{len(steps) + 1}",
        "Reflexion 证据核验、边界标注与跨回合反思沉淀",
        tool_hint="reflexion",
        depends_on=prev_ids[-2:],
    ))

    is_complex = len(steps) >= 3 or bool(_CALC_PAT.search(text) or _COMPOUND_PAT.search(text))
    paradigm = "plan_execute_reflexion" if is_complex else "react_reflexion"
    goal = text[:90] + ("…" if len(text) > 90 else "")
    return GlobalPlan(
        goal=goal,
        paradigm=paradigm,
        domain=domain,
        steps=steps,
        recalled_lessons=[
            {"lesson_id": l.lesson_id, "lesson_text": l.lesson_text, "confidence": l.confidence}
            for l in (recalled_lessons or ())
        ],
    )


def reconcile_plan_and_evolve(
    plan: GlobalPlan,
    react_result: Dict[str, Any],
    *,
    user_id: str,
    message: str,
    store: Optional[ReflexionMemoryStore] = None,
    reflection_obj: Any = None,
) -> Dict[str, Any]:
    """Update GlobalPlan step statuses from actual tool execution, record dynamic replans,
    and persist verified verbal Reflexion lessons for cross-turn evolution."""
    tool_calls = list(react_result.get("tool_calls") or [])
    succeeded_tools = [tc["name"] for tc in tool_calls if tc.get("success")]
    failed_tools = [tc["name"] for tc in tool_calls if not tc.get("success")]
    unlocked_tools = list(react_result.get("unlocked_tools") or [])
    reflection = react_result.get("reflection") or {}
    revised = bool(reflection.get("revised"))
    verdict = str(reflection.get("verdict") or ("complete" if react_result.get("success") else "incomplete"))

    # Reconcile planned steps against actual tool execution
    matched_tools = set()
    for step in plan.steps:
        if step.tool_hint == "reflexion":
            step.status = "replanned" if revised else ("done" if react_result.get("success") else "failed")
            step.summary = (
                f"Reflexion 自评触发修订（{verdict}）" if revised
                else ("证据核验通过" if react_result.get("success") else "执行未完全闭合")
            )
            continue
        if step.tool_hint and step.tool_hint in succeeded_tools:
            step.status = "done"
            step.summary = f"已执行 `{step.tool_hint}`"
            matched_tools.add(step.tool_hint)
        elif step.tool_hint and step.tool_hint in failed_tools:
            step.status = "failed"
            step.summary = f"`{step.tool_hint}` 未返回有效结果"
            matched_tools.add(step.tool_hint)
        elif succeeded_tools:
            # Answered via an alternative successful tool -> adaptive execution!
            alt = next((t for t in succeeded_tools if t not in matched_tools), succeeded_tools[0])
            step.status = "done"
            step.summary = f"已由 `{alt}` 协同完成"
            matched_tools.add(alt)
        else:
            step.status = "done" if react_result.get("success") else "skipped"
            step.summary = "基于上下文与知识直接完成"

    # Record dynamic replan steps whenever mid-loop tool discovery, failure pivot, or reflexion repair occurred
    if unlocked_tools:
        plan.replan_count += 1
        plan.steps.insert(
            max(0, len(plan.steps) - 1),
            PlanStep(
                step_id=f"R{plan.replan_count}",
                title="动态发现并解锁扩展工具",
                tool_hint="discover_tools",
                status="replanned",
                summary="中途解锁：" + "、".join(unlocked_tools[:4]),
            ),
        )
    if failed_tools and succeeded_tools:
        plan.replan_count += 1
        pivot = next((t for t in succeeded_tools if t not in failed_tools), succeeded_tools[-1])
        plan.steps.insert(
            max(0, len(plan.steps) - 1),
            PlanStep(
                step_id=f"R{plan.replan_count}",
                title="工具失败后动态改道补查",
                tool_hint=pivot,
                status="replanned",
                summary=f"`{failed_tools[0]}` 受阻，已自动切换 `{pivot}` 补齐证据",
            ),
        )
    elif revised:
        plan.replan_count += 1

    # Cross-turn Reflexion Evolution: distill & persist reusable verbal lesson
    raw_lesson = str(getattr(reflection_obj, "lesson", "") or "").strip()
    if not raw_lesson:
        if failed_tools and succeeded_tools:
            raw_lesson = f"处理同类请求时若 `{failed_tools[0]}` 失败或无结果，应及时改道 `{succeeded_tools[-1]}` 补证。"
        elif len(set(succeeded_tools)) >= 2:
            raw_lesson = f"处理此类复合低碳测算/对比问题时，优先组合调用 {' + '.join(list(dict.fromkeys(succeeded_tools))[:3])} 提升准确度。"
        elif revised and getattr(reflection_obj, "critique", ""):
            raw_lesson = f"回答前注意避免：{str(reflection_obj.critique)[:90]}。"

    saved_lesson = None
    evolution_stats = {"total_lessons": 0, "avg_confidence": 0.0, "total_reinforcements": 0}
    if store is not None and user_id and user_id != "anonymous":
        try:
            if raw_lesson and (succeeded_tools or revised):
                saved_lesson = store.record_episode(
                    user_id=user_id,
                    domain=plan.domain,
                    query=message,
                    lesson_text=raw_lesson,
                    tool_pattern=list(dict.fromkeys(succeeded_tools))[:5],
                    verdict=verdict,
                    succeeded=bool(react_result.get("success")),
                )
            evolution_stats = store.summarize_evolution(user_id)
        except Exception:
            pass

    return {
        "paradigm": plan.paradigm,
        "verdict": verdict,
        "revised": revised,
        "critique": str(getattr(reflection_obj, "critique", "") or ""),
        "replan_count": plan.replan_count,
        "recalled_count": len(plan.recalled_lessons),
        "saved_lesson": saved_lesson.lesson_text if saved_lesson else "",
        "evolution": evolution_stats,
        "parallel_tool_batches": int(react_result.get("parallel_batches", 0)),
        "unlocked_tools": unlocked_tools,
    }


__all__ = [
    "PlanStep",
    "GlobalPlan",
    "cognitive_engine_enabled",
    "should_escalate_to_cognitive_engine",
    "build_global_plan",
    "reconcile_plan_and_evolve",
    "format_reflexion_prompt_block",
]
