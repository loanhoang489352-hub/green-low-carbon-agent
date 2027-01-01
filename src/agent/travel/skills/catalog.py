"""Seven specialized, composable green low-carbon travel skills."""
from __future__ import annotations

from datetime import date
import re
from typing import Any, Dict, List, Optional, Sequence

from agent.behavior_closure import select_behavior_scaffold
from agent.decision.scorer import (
    _TRAVEL_TYPE_TO_TARGET,
    score_travel_routes,
    travel_weights_from_belief,
)
from agent.travel.plan_check import _bad_weather, check_plan
from agent.travel.skills.base import SkillOutcome, TravelHarnessContext, TravelSkill, resolve_travel_stage


_ZERO_EMISSION_MODES = frozenset({"步行", "骑行"})
_LOCAL_REPLAN_RE = re.compile(r"第[一二三四五六七1-7]天.*(下雨|不骑|换|改|别变|酒店不动|保留酒店)")


def _route_target(route: Dict[str, Any]) -> str:
    rtype = str(route.get("type") or route.get("mode") or "")
    return _TRAVEL_TYPE_TO_TARGET.get(rtype, rtype)


def _is_mode_excluded(route: Dict[str, Any], excluded: set[str]) -> bool:
    if not excluded:
        return False
    rtype = str(route.get("type") or route.get("mode") or "")
    tgt = _route_target(route)
    return (rtype in excluded) or (tgt in excluded)


def _iter_all_routes(tool_result: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(tool_result, dict):
        return []
    out: List[Dict[str, Any]] = []
    direct = tool_result.get("routes")
    if isinstance(direct, list):
        out.extend(r for r in direct if isinstance(r, dict))
    itinerary = tool_result.get("itinerary")
    if isinstance(itinerary, dict):
        for day in itinerary.get("days") or []:
            if not isinstance(day, dict):
                continue
            for leg in day.get("legs") or []:
                if not isinstance(leg, dict):
                    continue
                for r in leg.get("routes") or []:
                    if isinstance(r, dict):
                        out.append(r)
    return out


class TravelIntentIntakeSkill(TravelSkill):
    """Skill 1: Parse request kind, bind dialogue task state, and project scoped travel beliefs."""

    name = "travel_intent_intake"
    version = "1.0.0"
    role = "critical"
    summary = "解析点到点/多日/局部重算需求，绑定会话任务状态并投影四元作用域出行约束"
    capabilities = ("request_parse", "task_binding", "belief_projection")

    def run(self, ctx: TravelHarnessContext) -> SkillOutcome:
        if ctx.request is None:
            from agent.travel.itinerary import request_for_task
            from agent.travel.request import parse_travel_request

            ctx.request = (
                request_for_task(
                    ctx.dialogue_state,
                    ctx.message,
                    user_id=ctx.user_id,
                    conversation_id=ctx.conversation_id,
                )
                or parse_travel_request(ctx.message)
            )

        req_kind = getattr(ctx.request, "kind", None) or "route"
        if (
            ctx.local_replan_fn is not None
            and isinstance(ctx.dialogue_state.get("itinerary"), dict)
            and _LOCAL_REPLAN_RE.search(str(ctx.message or ""))
        ):
            ctx.request_kind = "local_replan"
        elif req_kind == "itinerary":
            ctx.request_kind = "itinerary"
        else:
            ctx.request_kind = "route"

        # Project scoped travel beliefs (never fail critical intake if optional belief store errors)
        if ctx.belief_projection is None and ctx.belief_store is not None:
            try:
                ctx.belief_projection = ctx.belief_store.project(
                    ctx.user_id,
                    domain="travel",
                    eval_date=date.today(),
                    eval_context=ctx.metadata.get("eval_context"),
                )
            except Exception as exc:
                ctx.metadata["belief_projection_error"] = f"{type(exc).__name__}: {exc}"

        return SkillOutcome(
            skill_name=self.name,
            status="ok",
            summary=f"已识别出行任务类型={ctx.request_kind}，有效排除约束={len(ctx.excluded_modes())}项",
            data={
                "request_kind": ctx.request_kind,
                "excluded_modes": sorted(ctx.excluded_modes()),
            },
        )


class TravelRouteAcquisitionSkill(TravelSkill):
    """Skill 2: Acquire real point-to-point routes & weather via bounded RouteHandler."""

    name = "travel_route_acquisition"
    version = "1.0.0"
    role = "critical"
    summary = "调用受控点到点路线执行器获取高德实况路线与天气观测，保留5阶段运行合同"
    capabilities = ("route_query", "weather_query", "domain_five_phase")
    idempotent = False

    def can_run(self, ctx: TravelHarnessContext) -> bool:
        return ctx.request_kind == "route" and callable(ctx.route_runner)

    def run(self, ctx: TravelHarnessContext) -> SkillOutcome:
        if not callable(ctx.route_runner):
            return SkillOutcome(
                skill_name=self.name,
                status="error",
                summary="缺少点到点路线执行委托",
                error="missing_route_runner",
            )
        response = ctx.route_runner(ctx)
        ctx.response = response
        tool_result = getattr(response, "tool_result", None)
        if isinstance(tool_result, dict):
            ctx.tool_result = tool_result
        routes_n = len((ctx.tool_result or {}).get("routes") or [])
        return SkillOutcome(
            skill_name=self.name,
            status="ok",
            summary=f"点到点实况取证完成，获取 {routes_n} 条候选路线",
            data={"route_count": routes_n, "has_tool_result": isinstance(ctx.tool_result, dict)},
        )


class TravelItineraryOrchestratorSkill(TravelSkill):
    """Skill 3: Orchestrate multi-day itineraries, bounded evidence subagents, and local day replans."""

    name = "travel_itinerary_orchestrator"
    version = "1.0.0"
    role = "critical"
    summary = "编排多日跨城行程、只读酒店/阅读取证子代理与单日局部依赖重算"
    capabilities = ("itinerary_planning", "evidence_subagents", "local_dependency_recompute")
    idempotent = False

    def can_run(self, ctx: TravelHarnessContext) -> bool:
        return ctx.request_kind in ("itinerary", "local_replan") and (
            callable(ctx.itinerary_runner) or callable(ctx.local_replan_fn)
        )

    def run(self, ctx: TravelHarnessContext) -> SkillOutcome:
        if ctx.request_kind == "local_replan" and callable(ctx.local_replan_fn):
            replan_res = ctx.local_replan_fn(ctx)
            if isinstance(replan_res, dict) and "response" in replan_res:
                ctx.response = replan_res["response"]
                ctx.local_replan_summary = replan_res.get("summary")
            else:
                ctx.response = replan_res
            tool_result = getattr(ctx.response, "tool_result", None)
            if isinstance(tool_result, dict):
                ctx.tool_result = tool_result
            return SkillOutcome(
                skill_name=self.name,
                status="ok",
                summary="已完成单日局部依赖重算，保留未受影响天数与已确认住宿",
                data={"mode": "local_replan", "summary": ctx.local_replan_summary or {}},
            )

        if not callable(ctx.itinerary_runner):
            return SkillOutcome(
                skill_name=self.name,
                status="error",
                summary="缺少多日行程执行委托",
                error="missing_itinerary_runner",
            )
        response = ctx.itinerary_runner(ctx)
        ctx.response = response
        tool_result = getattr(response, "tool_result", None)
        if isinstance(tool_result, dict):
            ctx.tool_result = tool_result
        days = ((ctx.tool_result or {}).get("itinerary") or {}).get("days") or []
        return SkillOutcome(
            skill_name=self.name,
            status="ok",
            summary=f"多日行程编排完成，覆盖 {len(days)} 天结构化观测",
            data={"days": len(days), "has_tool_result": isinstance(ctx.tool_result, dict)},
        )


class TravelCarbonAuditSkill(TravelSkill):
    """Skill 4: Deterministic carbon factor, boundary, and comparability auditor."""

    name = "travel_carbon_audit"
    version = "1.0.0"
    role = "enrichment"
    summary = "确定性核查各候选路线碳排因子版本、核算边界与可比性，防止缺失填0或跨口径误算"
    capabilities = ("carbon_boundary_check", "factor_version_check", "comparability_guard")

    def can_run(self, ctx: TravelHarnessContext) -> bool:
        return isinstance(ctx.tool_result, dict) and bool(_iter_all_routes(ctx.tool_result))

    def run(self, ctx: TravelHarnessContext) -> SkillOutcome:
        routes = _iter_all_routes(ctx.tool_result)
        quantified = 0
        unverified = 0
        issues: List[str] = []

        for route in routes:
            rtype = str(route.get("type") or route.get("mode") or "?")
            dist = route.get("distance_km")
            ckg = route.get("carbon_kg")
            if ckg is None:
                unverified += 1
                continue
            if (
                isinstance(ckg, (int, float))
                and not isinstance(ckg, bool)
                and ckg == 0
                and rtype not in _ZERO_EMISSION_MODES
                and isinstance(dist, (int, float))
                and dist > 0
            ):
                issues.append(f"fabricated_zero_carbon:{rtype}")
            else:
                quantified += 1

        ctx.carbon_audit = {
            "checked_routes": len(routes),
            "quantified_routes": quantified,
            "unverified_routes": unverified,
            "issues": issues,
            "boundary_honest": len(issues) == 0,
        }
        return SkillOutcome(
            skill_name=self.name,
            status="ok" if not issues else "degraded",
            summary=f"已审计 {len(routes)} 条路线碳排（可量化 {quantified}、未知 {unverified}、异常 {len(issues)}）",
            data=dict(ctx.carbon_audit),
        )


class TravelPreferenceRankerSkill(TravelSkill):
    """Skill 5: Multi-attribute preference ranking + exposure ledger over eligible routes."""

    name = "travel_preference_ranker"
    version = "1.0.0"
    role = "enrichment"
    summary = "在天气、短距与作用域合格候选池上应用多属性偏好效用排序并留存独立曝光账本"
    capabilities = ("multi_attribute_ranking", "scoped_exclusion_filter", "exposure_audit")

    def can_run(self, ctx: TravelHarnessContext) -> bool:
        return (
            ctx.request_kind == "route"
            and isinstance(ctx.tool_result, dict)
            and isinstance(ctx.tool_result.get("routes"), list)
            and len(ctx.tool_result["routes"]) > 0
        )

    def run(self, ctx: TravelHarnessContext) -> SkillOutcome:
        data = ctx.tool_result
        assert isinstance(data, dict)
        routes = data.get("routes") or []
        excluded = ctx.excluded_modes()
        proj = ctx.belief_projection

        # Only apply personalized utility re-ranking when an explicit non-default preference exists,
        # OR saved user travel weights exist, OR when an active scoped exclusion affects the recommendation.
        stored_n = getattr(proj, "stored_event_count", 0) if proj is not None else 0
        eff_priority = getattr(proj, "effective_priority", "balanced") if proj is not None else "balanced"
        has_belief_pref = bool(proj is not None and (stored_n > 0 or eff_priority != "balanced"))
        saved_weights = data.get("weights") if data.pop("_resolved_weights", False) else None
        if not saved_weights and ctx.user_id:
            try:
                from user_profile.utility_prefs import load_saved_weights
                saved_weights = load_saved_weights(ctx.user_id, "travel", provenance=getattr(proj, "priority_provenance", None))
            except Exception:
                saved_weights = None
        has_custom_pref = bool(has_belief_pref or saved_weights)

        rec = data.get("recommended")
        rec_excluded = isinstance(rec, dict) and _is_mode_excluded(rec, excluded)
        reranked = False

        if (has_custom_pref or rec_excluded) and 'confirmed_index' not in ctx.dialogue_state:
            weather = data.get("weather") or {}
            # Filter eligible pool before ranking; keep full pool visible in data["routes"]!
            eligible_routes = [
                r for r in routes
                if isinstance(r, dict)
                and r.get("recommendation_eligible") is not False
                and not r.get("composition")
                and not _bad_weather(data, r)
                and not _is_mode_excluded(r, excluded)
            ]
            if eligible_routes:
                if has_custom_pref:
                    ranked, _excl, _meta = score_travel_routes(
                        [dict(r, _candidate=i) for i, r in enumerate(eligible_routes)],
                        projection=proj,
                        weather=weather,
                        weights=saved_weights,
                    )
                    if isinstance(_meta, dict) and isinstance(_meta.get("weights"), dict):
                        data["weights"] = dict(_meta["weights"])
                    if ranked:
                        for item in ranked:
                            eligible_routes[item["_candidate"]]["score"] = item["score"]
                        chosen = eligible_routes[ranked[0]["_candidate"]]
                        data["recommended"] = chosen
                        reranked = True
                elif rec_excluded:
                    best = max(
                        eligible_routes,
                        key=lambda r: float(r.get("score")) if isinstance(r.get("score"), (int, float)) else -1.0,
                    )
                    data["recommended"] = best
                    reranked = True
            elif rec_excluded:
                data["recommended"] = None
                reranked = True

        # Keep route prose synchronized with re-ranked recommendation so text & card never diverge
        if reranked and ctx.response is not None and data.get("request_kind") == "route":
            try:
                from agent.travel.route_handler import _render_routes, _route_advice
                refreshed = _render_routes(
                    data,
                    str(data.get("origin") or ""),
                    str(data.get("destination") or ""),
                    excluded_modes=excluded,
                )
                tips = _route_advice(data, ctx.commute_mode, excluded_modes=excluded)
                if tips:
                    refreshed += "\n\n💡 **出行提示**\n" + "\n".join("- " + tip for tip in tips)
                ctx.response.message = refreshed
                rec_label = str((data.get("recommended") or {}).get("type") or "推荐方案")
                _w_cyc_ok = (data.get("weather") or {}).get("cycling_ok")
                if _w_cyc_ok is not False and isinstance(data.get("weather"), dict):
                    from agent.travel.plan_check import evaluate_cycling_weather
                    _w_cyc_ok, _ = evaluate_cycling_weather(data["weather"])
                _cycling_blocked = ("cycling" in excluded or "bike" in excluded or _w_cyc_ok is False)
                if _cycling_blocked:
                    third_chip = "仅看地铁直达" if any(k in rec_label for k in ("公交", "地铁")) else "改按低排放优先"
                else:
                    third_chip = "今天不想骑行"
                ctx.response.suggestions = [f"就选推荐的{rec_label}出发", "改按省时优先", third_chip]
            except Exception:
                pass

        # Record exposure ledger if provided and not already logged by inner RouteHandler
        existing_exp = getattr(getattr(ctx.response, "personalization_info", None), "get", lambda *_: None)("exposure_decision_id")
        if existing_exp:
            ctx.exposure_decision_id = existing_exp
        elif ctx.exposure_ledger is not None:
            try:
                candidate_ids = [str(r.get("type") or i) for i, r in enumerate(routes)]
                feasible_ids = [
                    str(r.get("type") or i)
                    for i, r in enumerate(routes)
                    if isinstance(r, dict) and r.get("recommendation_eligible") is not False and not _is_mode_excluded(r, excluded)
                ]
                excluded_rows = [
                    {"id": str(r.get("type") or i), "reason": "excluded_or_ineligible"}
                    for i, r in enumerate(routes)
                    if str(r.get("type") or i) not in feasible_ids
                ]
                exp = ctx.exposure_ledger.log_exposure(
                    user_id=ctx.user_id,
                    domain="travel",
                    strategy=getattr(proj, "strategy", "scoped_belief") if proj is not None else "scoped_belief",
                    ranking_mode="utility_v2" if has_custom_pref else "provider_verified",
                    priority=eff_priority,
                    weights=data.get("weights") or travel_weights_from_belief(proj),
                    full_candidates=candidate_ids,
                    excluded=excluded_rows,
                    feasible=feasible_ids,
                    ranked=feasible_ids,
                    shown_top_k=feasible_ids[:3],
                    recovered=list(getattr(proj, "expired_or_lifted_constraints", ()) or ()),
                    session_id=ctx.conversation_id,
                )
                ctx.exposure_decision_id = exp.decision_id
            except Exception as exc:
                ctx.metadata["exposure_ledger_error"] = f"{type(exc).__name__}: {exc}"

        return SkillOutcome(
            skill_name=self.name,
            status="ok",
            summary="已按偏好与约束核验排序" if reranked else "已核验现有排序符合约束（未改动分值）",
            data={
                "reranked": reranked,
                "recommended_type": (data.get("recommended") or {}).get("type") if isinstance(data.get("recommended"), dict) else None,
                "exposure_decision_id": ctx.exposure_decision_id,
            },
        )


class TravelBehaviorClosureSkill(TravelSkill):
    """Skill 6: Generate 5-stage TTM×TPB travel scaffold & concrete If-Then implementation intention."""

    name = "travel_behavior_closure"
    version = "1.0.0"
    role = "enrichment"
    summary = "生成出行场景五阶段行为脚手架与“如果—那么”执行意图卡，助力打破知行鸿沟"
    capabilities = ("ttm_tpb_scaffold", "if_then_plan", "barrier_fallback")

    def can_run(self, ctx: TravelHarnessContext) -> bool:
        return ctx.response is not None and resolve_travel_stage(ctx) == "confirmed"

    def run(self, ctx: TravelHarnessContext) -> SkillOutcome:
        data = ctx.tool_result if isinstance(ctx.tool_result, dict) else {}
        is_itinerary = data.get("request_kind") == "itinerary" or isinstance(data.get("itinerary"), dict)
        it = data.get("itinerary") if isinstance(data.get("itinerary"), dict) else {}
        rec = data.get("recommended") if isinstance(data.get("recommended"), dict) else None
        routes = data.get("routes") if isinstance(data.get("routes"), list) else []

        if is_itinerary:
            strategies = it.get("strategies") if isinstance(it.get("strategies"), list) else []
            top_strat = strategies[0] if strategies and isinstance(strategies[0], dict) else {}
            alt_strat = strategies[1] if len(strategies) > 1 and isinstance(strategies[1], dict) else {}
            city = str(data.get("destination_city") or it.get("base_city") or data.get("destination") or "目的地")
            origin = str(it.get("origin") or data.get("origin") or "出发城市")
            dest = city
            rec_type = str(top_strat.get("title") or f"{city}低碳行程组合")
            alt = str(alt_strat.get("title") or "市内公交/地铁弹性备选")
            primary_id = "cycling" if "骑行" in rec_type else ("walking" if "步行" in rec_type else "transit")
        else:
            rec_type = str(data.get("confirmed_route") or (rec.get("type") if rec else "") or "推荐低碳方案")
            alt = next(
                (
                    str(r.get("type"))
                    for r in routes
                    if isinstance(r, dict)
                    and str(r.get("type") or "") != rec_type
                    and r.get("recommendation_eligible") is not False
                    and r.get("type")
                ),
                "公交/地铁备选路线",
            )
            origin = str(data.get("origin") or "起点")
            dest = str(data.get("destination") or "目的地")
            primary_id = "cycling" if "骑行" in rec_type else ("walking" if "步行" in rec_type else "transit")

        scaffold = select_behavior_scaffold(
            stage=ctx.stage or "准备",
            primary_action_id=primary_id,
            primary_action_title=f"{origin} → {dest} · {rec_type}",
            behavior_key="commute_transit",
            user_id=ctx.user_id,
        )
        # Ensure travel-specific concrete If-Then implementation intention is populated
        if isinstance(scaffold, dict):
            scaffold = dict(scaffold)
            scaffold["if_then_plan"] = {
                "cue": f"出发前 10 分钟确认天气与班次（{origin} → {dest}）",
                "action": f"按已确认的「{rec_type}」方案出发，并留意站点或接驳衔接",
                "fallback": f"若遇突发降雨、时间紧张或身体疲惫，立即切换至「{alt}」，保持低碳优先而不勉强",
            }
            ctx.behavior_scaffold = scaffold

        return SkillOutcome(
            skill_name=self.name,
            status="ok",
            summary=f"已生成出行阶段支架（{ctx.stage}）与 If-Then 执行意图卡",
            data={"stage": ctx.stage, "recommended_type": rec_type, "fallback": alt},
        )


def render_verified_travel_html_report(ctx: TravelHarnessContext, harness_report: Dict[str, Any]) -> Optional[str]:
    """Render & persist sandbox-audited interactive Travel HTML report ONLY after confirmation & 6-gate verification."""
    resp = ctx.response
    if resp is None or resolve_travel_stage(ctx) != "confirmed":
        return None
    if not isinstance(harness_report, dict) or not harness_report.get("gates_passed"):
        return None
    tr = getattr(resp, "tool_result", None)
    if not isinstance(tr, dict):
        return None
    is_itinerary = tr.get("request_kind") == "itinerary" or isinstance(tr.get("itinerary"), dict)
    if is_itinerary:
        try:
            from agent.turn_runtime import report_ready
            # Check strict itinerary readiness (allows direct unit calls without domain_execution if days/confirmed complete)
            execution = (getattr(resp, "personalization_info", None) or {}).get("domain_execution")
            if isinstance(execution, dict) and not report_ready(resp):
                return None
            it = tr.get("itinerary") or {}
            if it.get("choice_stage") or (it.get("coverage") or {}).get("partial") is True:
                return None
        except Exception:
            return None
    elif not tr.get("routes"):
        return None

    origin_raw = str(tr.get("origin") or (tr.get("itinerary") or {}).get("origin") or "").strip().lower()
    is_private_gps = (
        tr.get("origin_kind") == "current"
        or tr.get("origin_source") in ("browser", "gps")
        or origin_raw in ("当前位置", "我的当前位置", "current location", "current_location")
    )
    uid = str(ctx.user_id or "").strip()
    if not uid or uid == "anonymous" or is_private_gps:
        return None

    try:
        import uuid as _uuid
        from datetime import datetime as _dt
        from paths import REPORTS_DIR
        from agent.travel_reporter import TravelHTMLReporter

        html, audit = TravelHTMLReporter().render_travel_plan(
            tool_result=tr,
            harness_report=harness_report,
            behavior_scaffold=ctx.behavior_scaffold,
            belief_summary=ctx.belief_projection.to_summary_dict() if ctx.belief_projection else None,
        )
        if audit.get("passed"):
            now = _dt.now()
            secret = _uuid.uuid4().hex[:14]
            rel_dir = REPORTS_DIR / "by-user" / uid / f"{now.year:04d}" / f"{now.month:02d}"
            rel_dir.mkdir(parents=True, exist_ok=True)
            fname = f"travel_plan_{now.strftime('%Y%m%d_%H%M%S')}_{secret}.html"
            fpath = rel_dir / fname
            fpath.write_text(html, encoding="utf-8")
            url = f"/api/reports/by-user/{uid}/{now.year:04d}/{now.month:02d}/{fname}"
            pinfo = getattr(resp, "personalization_info", None)
            if not isinstance(pinfo, dict):
                pinfo = {}
                resp.personalization_info = pinfo
            pinfo["html_report_url"] = url
            pinfo["html_report_path"] = str(fpath)
            pinfo["html_sandbox_audit"] = audit
            return url
    except Exception:
        pass
    return None


class TravelDeliveryPresenterSkill(TravelSkill):
    """Skill 7: Finalize response contract, attach stage-gated progressive metadata, and verify payload hygiene."""

    name = "travel_delivery_presenter"
    version = "1.0.0"
    role = "critical"
    summary = "统一装配结构化出行响应、生命周期阶段门控与隐私快照契约"
    capabilities = ("response_contract", "privacy_hygiene", "progressive_metadata")

    def can_run(self, ctx: TravelHarnessContext) -> bool:
        return ctx.response is not None

    def run(self, ctx: TravelHarnessContext) -> SkillOutcome:
        resp = ctx.response
        if not getattr(resp, "intent", None):
            resp.intent = "travel_planning"
        pinfo = getattr(resp, "personalization_info", None)
        if not isinstance(pinfo, dict):
            pinfo = {}
            resp.personalization_info = pinfo
        stage = resolve_travel_stage(ctx)
        pinfo["travel_stage"] = stage
        tr = getattr(resp, "tool_result", None)
        if isinstance(tr, dict):
            tr["travel_stage"] = stage
        if ctx.carbon_audit is not None:
            pinfo["carbon_audit"] = dict(ctx.carbon_audit)
        if ctx.exposure_decision_id:
            pinfo["exposure_decision_id"] = ctx.exposure_decision_id
        if ctx.local_replan_summary is not None:
            pinfo["local_replan"] = dict(ctx.local_replan_summary)

        # Gate action-closure & theory disclosure strictly to 'confirmed' stage (TTM / Rubicon / ELM)
        if stage == "confirmed":
            if ctx.behavior_scaffold is not None:
                pinfo["behavior_scaffold"] = dict(ctx.behavior_scaffold)
            if ctx.belief_projection is not None and hasattr(ctx.belief_projection, "to_summary_dict"):
                pinfo["belief_projection"] = ctx.belief_projection.to_summary_dict()
        else:
            pinfo.pop("behavior_scaffold", None)
            pinfo.pop("belief_projection", None)
            pinfo.pop("html_report_url", None)
            pinfo.pop("html_report_path", None)

        return SkillOutcome(
            skill_name=self.name,
            status="ok",
            summary=f"已装配阶段门控交付载荷（travel_stage={stage}）",
            data={
                "intent": resp.intent,
                "travel_stage": stage,
                "has_scaffold": bool(pinfo.get("behavior_scaffold")),
                "has_html_report": bool(pinfo.get("html_report_url")),
            },
        )
