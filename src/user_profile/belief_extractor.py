"""Hybrid belief extractor: deterministic fast path + optional LLM structured extraction.

Design invariants (D3 approved):
  1. Anti-pollution guard runs on BOTH deterministic and LLM outputs:
     hypotheticals, questions, quotes, third-party statements, and ungrounded spans are rejected.
  2. Deterministic fast path parses compositional Chinese expressions (standing preferences,
     multi-day/conditional barriers, standing rejections, baseline habits, objective facts,
     retractions, and ambiguous short refusals) in a single pass with zero LLM cost.
  3. Optional LLM fallback is invoked ONLY when fast path leaves feedback/preference/barrier cues
     unparsed AND an llm_client is supplied (max_tokens<=256, temperature=0), with strict
     verbatim evidence_span verification.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import json
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .belief_ledger import (
    ATTRIBUTIONS,
    CATEGORIES,
    SCOPE_TYPES,
    BeliefEvent,
    ScopedBeliefStore,
    weights_for_priority,
)

# ---------- Anti-pollution guards ----------
_QUOTED = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"\n]*"|\'[^\'\n]*\'')
_HYPOTHETICAL = re.compile(r"如果|假如|假设|假若|要是|倘若|例如|比如|举例|示例|样例|模拟|扮演")
_QUESTION = re.compile(r"[?？]|[吗么呢]\s*$|是不是|是否|能否|可否|能不能|要不要|怎么|怎样|如何|为什么|为何")
_THIRD_PARTY = re.compile(r"朋友家|朋友说|同事说|同事家|邻居|邻居家|他家|她家|父母家|爸妈家|他说|她说|别人说|别人家")
_UNCERTAIN_CHOICE = re.compile(r"还是|或者|或是|可能|也许|大概|大约")

_CLAUSE_SPLIT = re.compile(r"[，,。；;\n！？!?]+|(?<=.)(?:但是|但(?=我|这|今|明|下|家|咱|先|别|不)|而且|并且|不过|另外|顺便说一下)")

# ---------- Domain target dictionaries ----------
ENERGY_ACTION_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("washer_full_load", re.compile(r"合并洗涤|合并洗衣|攒满再洗|满载再洗|满载洗衣|洗衣机.{0,6}攒满|分开洗")),
    ("water_bathing_shorter", re.compile(r"缩短淋浴|缩短洗澡|少洗一分钟|少洗几分钟|洗澡时间短|淋浴时间")),
    ("ac_temp_up_1c", re.compile(r"调高空调|空调调高|空调.{0,6}调高|空调.{0,4}26|少开空调|空调温度")),
    ("water_heater_off_peak", re.compile(r"热水器错峰|错峰加热|低谷.{0,4}热水器")),
    ("water_heater_temp_down", re.compile(r"调低热水器|降低热水器|热水器温度")),
    ("unplug_standby", re.compile(r"拔插头|断电|待机耗电|关闭待机")),
    ("ac_clean_filter", re.compile(r"清洗.{0,4}滤网|空调滤网")),
    ("fridge_temp_setting", re.compile(r"冰箱温度|冰箱调温")),
    ("led_replace_incandescent", re.compile(r"换.{0,3}LED|更换.{0,3}灯|白炽灯")),
]

TRAVEL_TARGET_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("cycling", re.compile(r"骑车|骑行|自行车|共享单车|单车")),
    ("walking", re.compile(r"步行|走路|徒步")),
    ("transit", re.compile(r"地铁|公交|公共交通")),
    ("driving", re.compile(r"开车|自驾|打车|网约车")),
]

# ---------- Compositional preference patterns ----------
_PRIORITY_SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "money": ("省钱", "省电费", "省水费", "省燃气费", "少花钱", "降低开支", "电费少花", "少交电费", "少交水电费", "少花一点", "费用最低", "最省钱"),
    "comfort": ("舒适", "舒服", "舒适度", "不牺牲舒适", "保持舒适", "保住舒适"),
    "easy": ("少折腾", "省事", "省心", "方便", "简单", "最简单", "操作最简单", "不费事", "不折腾", "容易做到", "好坚持"),
    "environment": ("减碳", "低碳", "环保", "碳排最低", "最环保", "减排优先", "碳排放最少"),
}

_PREF_INTENT_CUE = re.compile(
    r"优先|排第一|排在第一|排到第一|放在首位|放首位|第一位|最重要|最要紧|最关心|最看重|最在意|最在乎|"
    r"更在意|更在乎|更看重|更看中|更注重|比较在意|比较在乎|比较看中|比较看重|主要在意|主要看重|"
    r"平时想|一直想|主要想|想省钱|想节电|想省电|想减碳|想舒服|想省事|"
    r"想先|希望先|保住|越.{0,6}越好|倾向于|偏好|少交|少付|少花|省下"
)
_PREF_NEGATION = re.compile(r"不要以|别以|不优先|不在意|不在乎|别再按|不是为了")

# ---------- Scope & barrier cues ----------
_SINGLE_TURN_CUE = re.compile(r"(?:只限|仅限|就|只)?(?:这一次|这次|本次|这轮|本轮|先按这次)")
_STANDING_REJECT_CUE = re.compile(r"以后都不要|以后别|以后不再|永远不要|永远别|再也不要|再也不|绝对不|长期拒绝|一直不想|坚决不")
_RETRACT_CUE = re.compile(r"上次说错了|之前说错了|说错了|搞错了|撤销|取消之前|恢复推荐|现在可以|已经好了|雨停了|天晴了|客人走了|不排斥|重新推荐|其实只是忘了")
_ALREADY_DOING_CUE = re.compile(r"本来就在做|本来就|早就|一直都|平时就|已经习惯|一直坚持|每天都在|已经是26|早就攒满")
_TEMP_REJECT_VERB = re.compile(r"不骑|别骑|不想骑|没法骑|不走|少走|别走|不调高|别调高|不缩|别缩|不便|没法|不能|不想|别推|不要推|不适合|不考虑|先不做|分开洗")
_TEMP_BARRIER_CUE = re.compile(r"来客人|爸妈来|父母来|老人来|孩子怕热|家人怕热|怕热|怕冷|膝盖|脚伤|受伤|脚疼|腿疼|感冒|发烧|生病|搬重物|拎东西|带行李|拉箱子|赶时间|下雨|雨天|下雪|大风|暴雨|台风|酷暑|太热")
_AMBIGUOUS_REFUSAL = re.compile(r"^(?:算了|不了|不用了|先不了|暂不|先不做(?:这个)?|这个先不考虑|先不考虑|再说吧)[。！!\s]*$")

_LLM_TRIGGER_CUE = re.compile(
    r"优先|省钱|舒适|舒服|折腾|省心|减碳|环保|排第一|首位|不要|别推|不骑|不走|不调|不做|不想|已经|早就|本来|客人|下雨|受伤|扭|走路|步行|说错了|撤销|恢复"
)


@dataclass
class ExtractedBelief:
    """Candidate belief emitted by the hybrid extractor before/after store commit."""

    domain: str
    category: str
    target: str
    value: Any
    attribution: str
    scope_type: str = "standing"
    valid_from: Optional[str] = None
    valid_until: Optional[str] = None
    condition: Dict[str, Any] = field(default_factory=dict)
    source: str = "chat_explicit"
    evidence_span: str = ""
    confidence: float = 0.95
    is_retraction: bool = False
    needs_clarification: bool = False


@dataclass
class ExtractionResult:
    beliefs: List[ExtractedBelief] = field(default_factory=list)
    used_llm: bool = False
    rejected_clauses: List[str] = field(default_factory=list)
    clarification_prompt: Optional[str] = None


def _clean_text(message: str) -> str:
    return _QUOTED.sub(" ", str(message or "")[:4000]).strip()


def _is_polluted_clause(clause: str) -> bool:
    if not clause:
        return True
    if _HYPOTHETICAL.search(clause):
        return True
    if _THIRD_PARTY.search(clause):
        return True
    # Allow imperatives like "帮我把省钱排到第一位", block genuine questions
    if _QUESTION.search(clause):
        return True
    return False


def _detect_scope(clause: str, *, ref_date: date) -> Tuple[str, Optional[str], Optional[str], Dict[str, Any]]:
    """Infer (scope_type, valid_from, valid_until, condition) from temporal/conditional cues."""
    if _STANDING_REJECT_CUE.search(clause):
        return "standing", None, None, {}

    # Explicit date YYYY-MM-DD
    explicit = re.search(r"(?<!\d)(20\d{2}-\d{2}-\d{2})(?!\d)", clause)
    if explicit:
        try:
            d = date.fromisoformat(explicit.group(1))
            if re.search(r"直到|到|截止|之前", clause[: explicit.start() + 3]):
                return "date_bounded", ref_date.isoformat(), d.isoformat(), {}
            return "date_bounded", d.isoformat(), d.isoformat(), {}
        except ValueError:
            pass

    # Single-turn cues
    if _SINGLE_TURN_CUE.search(clause):
        return "single_turn", ref_date.isoformat(), ref_date.isoformat(), {}

    # Date-bounded durations
    if re.search(r"未来两周|这两周|两周内|半个月", clause):
        return "date_bounded", ref_date.isoformat(), (ref_date + timedelta(days=13)).isoformat(), {}
    if re.search(r"这周|本周|这一周|最近一周|未来一周|一周内|这星期|本星期", clause):
        return "date_bounded", ref_date.isoformat(), (ref_date + timedelta(days=6)).isoformat(), {}
    m_days = re.search(r"(?:这|未来|最近)([2-9]|两|三|四|五|六|七|十)天", clause)
    if m_days:
        cn_map = {"两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "十": 10}
        tok = m_days.group(1)
        days = int(tok) if tok.isdigit() else cn_map.get(tok, 3)
        return "date_bounded", ref_date.isoformat(), (ref_date + timedelta(days=max(0, days - 1))).isoformat(), {}
    if re.search(r"明天", clause) and not re.search(r"今天", clause):
        tom = ref_date + timedelta(days=1)
        return "date_bounded", tom.isoformat(), tom.isoformat(), {}
    if re.search(r"今天|今晚|今日|今早", clause):
        # Weather on "today" is both date-bounded AND weather-conditional if weather mentioned
        if re.search(r"下雨|雨天|暴雨|下雪|大风", clause):
            return "context_conditional", ref_date.isoformat(), ref_date.isoformat(), {"weather_bad": True}
        return "date_bounded", ref_date.isoformat(), ref_date.isoformat(), {}

    # Purely conditional triggers
    if re.search(r"下雨|雨天|暴雨|下雪|大风|台风", clause):
        return "context_conditional", None, None, {"weather_bad": True}
    if re.search(r"来客人|家里有客|爸妈来|父母来|老人来", clause):
        return "context_conditional", None, None, {"guests_present": True}
    if re.search(r"带行李|拉箱子|拎重物|搬重物", clause):
        return "context_conditional", None, None, {"carrying_luggage": True}
    if re.search(r"临时|暂时", clause):
        return "single_turn", ref_date.isoformat(), ref_date.isoformat(), {}

    return "standing", None, None, {}


def _detect_priority_in_clause(clause: str) -> Optional[str]:
    if _PREF_NEGATION.search(clause) or _UNCERTAIN_CHOICE.search(clause):
        return None
    matched: List[str] = []
    for prio, terms in _PRIORITY_SYNONYMS.items():
        if any(t in clause for t in terms):
            matched.append(prio)
    if "money" not in matched and re.search(r"(?:少交|少付|少花|省下|节省).{0,4}(?:电费|水费|水电费|燃气费)", clause):
        matched.append("money")
    if len(matched) != 1:
        return None
    prio = matched[0]
    # Require explicit preference/ranking framing or self-subject + strong value phrase
    has_intent = bool(_PREF_INTENT_CUE.search(clause))
    has_self = bool(re.search(r"我|咱|家里|全家|我们", clause))
    if has_intent or (has_self and re.search(r"省钱|省电费|省水费|舒适|舒服|省事|省心|少折腾|简单|减碳|环保", clause)):
        # Avoid mistaking pure barrier ("家人怕热不调高空调") for global priority unless preference cue exists
        if prio == "comfort" and not has_intent and re.search(r"怕热|怕冷", clause) and not re.search(r"舒适|舒服", clause):
            return None
        return prio
    return None


def _match_targets(clause: str, domain_hint: str) -> List[Tuple[str, str]]:
    """Return list of (domain, target_id) mentioned in clause."""
    found: List[Tuple[str, str]] = []
    for action_id, pat in ENERGY_ACTION_PATTERNS:
        if pat.search(clause):
            found.append(("energy", action_id))
    for mode_id, pat in TRAVEL_TARGET_PATTERNS:
        if pat.search(clause):
            found.append(("travel", mode_id))
    # Infer comfort-related targets if household heat/cold barrier mentioned without explicit action name
    if not found and re.search(r"怕热|太热", clause) and domain_hint in ("energy", "general"):
        found.append(("energy", "ac_temp_up_1c"))
    if not found and re.search(r"膝盖|脚伤|脚疼|腿疼|少走", clause):
        found.append(("travel", "walking"))
    return found


def _extract_objective_facts(clause: str) -> List[ExtractedBelief]:
    facts: List[ExtractedBelief] = []
    # Walking limit fact (e.g. "步行最多1公里", "走路不超过500米")
    m_walk_km = re.search(r"(?:步行|走路).{0,6}(?:最多|不超过|上限|控制在)\s*([0-9]+(?:\.[0-9]+)?)\s*(?:公里|千米|km)", clause, re.I)
    if m_walk_km:
        km = float(m_walk_km.group(1))
        if 0.05 <= km <= 20.0:
            facts.append(ExtractedBelief(
                domain="travel", category="objective_fact", target="max_walk_km",
                value=km, attribution="fact_correction", scope_type="standing",
                evidence_span=clause[:180], confidence=0.95,
            ))
    m_walk_m = re.search(r"(?:步行|走路).{0,6}(?:最多|不超过|上限|控制在)\s*([0-9]{2,5})\s*米", clause)
    if m_walk_m and not m_walk_km:
        km = round(float(m_walk_m.group(1)) / 1000.0, 3)
        if 0.05 <= km <= 20.0:
            facts.append(ExtractedBelief(
                domain="travel", category="objective_fact", target="max_walk_km",
                value=km, attribution="fact_correction", scope_type="standing",
                evidence_span=clause[:180], confidence=0.95,
            ))
    # No bicycle resource fact
    if re.search(r"(?:家里|我)?(?:没有|没买|坏了).{0,4}自行车", clause):
        facts.append(ExtractedBelief(
            domain="travel", category="objective_fact", target="has_bike",
            value=False, attribution="resource_missing", scope_type="standing",
            evidence_span=clause[:180], confidence=0.95,
        ))
    # No electric water heater / gas stove resource fact
    if re.search(r"(?:家里|我)?(?:没有|不用).{0,3}电热水器", clause):
        facts.append(ExtractedBelief(
            domain="energy", category="objective_fact", target="has_electric_water_heater",
            value=False, attribution="resource_missing", scope_type="standing",
            evidence_span=clause[:180], confidence=0.95,
        ))
    if re.search(r"(?:家里|我)?(?:没有|不用).{0,3}燃气", clause):
        facts.append(ExtractedBelief(
            domain="energy", category="objective_fact", target="uses_gas",
            value=False, attribution="resource_missing", scope_type="standing",
            evidence_span=clause[:180], confidence=0.95,
        ))
    return facts


def extract_beliefs_deterministic(
    message: str,
    *,
    domain_hint: str = "general",
    eval_date: Optional[date] = None,
    pending_target: Optional[str] = None,
) -> ExtractionResult:
    """Fast-path deterministic extraction across compound Chinese clauses."""
    ref_date = eval_date or date.today()
    cleaned = _clean_text(message)
    result = ExtractionResult()
    if not cleaned:
        return result

    # Ambiguous short refusal of an offered recommendation (never becomes standing rejection!)
    if _AMBIGUOUS_REFUSAL.fullmatch(cleaned) and pending_target:
        result.beliefs.append(ExtractedBelief(
            domain=domain_hint if domain_hint in ("energy", "travel") else "energy",
            category="scoped_constraint",
            target=pending_target,
            value={"excluded": True, "reason": "unspecified"},
            attribution="unknown_reason",
            scope_type="single_turn",
            valid_from=ref_date.isoformat(),
            valid_until=ref_date.isoformat(),
            evidence_span=cleaned[:180],
            confidence=0.6,
            needs_clarification=True,
        ))
        result.clarification_prompt = (
            "明白，本轮先不安排这项。方便说一下是这次临时不方便，还是以后都不想考虑吗？（可直接跳过）"
        )
        return result

    clauses = [c.strip() for c in _CLAUSE_SPLIT.split(cleaned) if c.strip()]
    for clause in clauses:
        if _is_polluted_clause(clause):
            result.rejected_clauses.append(clause)
            continue

        scope_type, vf, vu, cond = _detect_scope(clause, ref_date=ref_date)
        targets = _match_targets(clause, domain_hint)

        # 1. Objective facts (resource missing / walking limit)
        obj_facts = _extract_objective_facts(clause)
        if obj_facts:
            result.beliefs.extend(obj_facts)
            # If the clause is purely "家里没有自行车", don't also misattribute it as dislike!
            if re.search(r"没有.{0,4}自行车|没有.{0,3}电热水器|不用.{0,3}燃气", clause) and not _PREF_INTENT_CUE.search(clause):
                continue

        # 2. Explicit retraction / recovery ("上次说错了，洗衣只是忘了", "客人走了", "撤销不推荐骑车")
        if _RETRACT_CUE.search(clause):
            retract_targets = targets or ([(domain_hint if domain_hint in ("energy", "travel") else "energy", pending_target)] if pending_target else [])
            for dom, tgt in retract_targets:
                result.beliefs.append(ExtractedBelief(
                    domain=dom,
                    category="scoped_constraint",
                    target=tgt,
                    value={"action": "retract"},
                    attribution="retraction",
                    scope_type="standing",
                    evidence_span=clause[:180],
                    confidence=0.95,
                    is_retraction=True,
                ))
            if retract_targets:
                continue

        # 3. Baseline habit ("早就攒满再洗了", "本来就在做")
        if _ALREADY_DOING_CUE.search(clause) and targets:
            for dom, tgt in targets:
                result.beliefs.append(ExtractedBelief(
                    domain=dom,
                    category="baseline_habit",
                    target=tgt,
                    value=True,
                    attribution="already_doing",
                    scope_type="standing",
                    evidence_span=clause[:180],
                    confidence=0.95,
                ))
            continue

        # 4. Scoped constraints / rejections (temporary barrier vs standing rejection vs ambiguous)
        has_reject_or_barrier = bool(_TEMP_REJECT_VERB.search(clause) or _STANDING_REJECT_CUE.search(clause) or _TEMP_BARRIER_CUE.search(clause))
        if has_reject_or_barrier and targets:
            if _STANDING_REJECT_CUE.search(clause):
                attr = "standing_dislike"
                st, c_vf, c_vu, c_cond = "standing", None, None, {}
            elif _TEMP_BARRIER_CUE.search(clause) or scope_type in ("date_bounded", "context_conditional", "single_turn"):
                if re.search(r"怕热|怕冷|舒适|舒服", clause):
                    attr = "comfort_barrier"
                elif re.search(r"家人不同意|爸妈反对|家里人反对", clause):
                    attr = "family_barrier"
                else:
                    attr = "temporary_barrier"
                st = scope_type if scope_type != "standing" else "date_bounded"
                c_vf = vf or ref_date.isoformat()
                c_vu = vu or (ref_date + timedelta(days=6)).isoformat() if st == "date_bounded" else vu
                c_cond = cond
            else:
                # Rejecting a specific action with NO permanent cue and NO barrier reason -> unknown_reason!
                attr = "unknown_reason"
                st, c_vf, c_vu, c_cond = "single_turn", ref_date.isoformat(), ref_date.isoformat(), {}

            for dom, tgt in targets:
                result.beliefs.append(ExtractedBelief(
                    domain=dom,
                    category="scoped_constraint",
                    target=tgt,
                    value={"excluded": True, "barrier_text": clause[:80]},
                    attribution=attr,
                    scope_type=st,
                    valid_from=c_vf,
                    valid_until=c_vu,
                    condition=c_cond,
                    evidence_span=clause[:180],
                    confidence=0.92 if attr != "unknown_reason" else 0.65,
                    needs_clarification=(attr == "unknown_reason"),
                ))
            if attr == "unknown_reason" and not result.clarification_prompt:
                result.clarification_prompt = (
                    "明白，本轮先排除这项。请问是这次临时不方便，还是以后都不想推荐？（可直接跳过）"
                )
            # Also check if the same clause stated an explicit priority (e.g., "家里孩子怕热，舒服一点排第一")
            prio_same = _detect_priority_in_clause(clause)
            if prio_same:
                pref_scope = scope_type if scope_type != "standing" else "standing"
                result.beliefs.append(ExtractedBelief(
                    domain=domain_hint if domain_hint in ("energy", "travel") else "energy",
                    category="soft_preference",
                    target="priority_weights",
                    value={"priority": prio_same, "weights": weights_for_priority(prio_same)},
                    attribution="explicit_preference",
                    scope_type=pref_scope,
                    valid_from=vf if pref_scope == "date_bounded" else None,
                    valid_until=vu if pref_scope == "date_bounded" else None,
                    condition=cond if pref_scope == "context_conditional" else {},
                    evidence_span=clause[:180],
                    confidence=0.92,
                ))
            continue

        # 5. Soft preference (standing or temporary priority weights)
        prio = _detect_priority_in_clause(clause)
        if prio:
            pref_scope = scope_type
            pref_vf = vf if pref_scope in ("date_bounded", "single_turn") else None
            pref_vu = vu if pref_scope in ("date_bounded", "single_turn") else None
            pref_cond = cond if pref_scope == "context_conditional" else {}
            result.beliefs.append(ExtractedBelief(
                domain=domain_hint if domain_hint in ("energy", "travel") else "energy",
                category="soft_preference",
                target="priority_weights",
                value={"priority": prio, "weights": weights_for_priority(prio)},
                attribution="explicit_preference",
                scope_type=pref_scope,
                valid_from=pref_vf,
                valid_until=pref_vu,
                condition=pref_cond,
                evidence_span=clause[:180],
                confidence=0.95,
            ))

    return result


def _span_grounded(span: str, raw_message: str) -> bool:
    """Verify LLM-reported evidence_span actually appears in the user's message."""
    s = re.sub(r"[\s，,。；;！？!?\"'“”‘’]+", "", str(span or ""))
    m = re.sub(r"[\s，,。；;！？!?\"'“”‘’]+", "", str(raw_message or ""))
    return len(s) >= 2 and s in m


def _extract_beliefs_via_llm(
    message: str,
    *,
    llm_client: Any,
    domain_hint: str,
    eval_date: date,
) -> List[ExtractedBelief]:
    """Optional single-shot bounded JSON extraction (max_tokens<=256, temperature=0) + guard."""
    prompt = (
        "你是消费者偏好与约束结构化提取器。仅从用户本轮明确的第一人称陈述中提取最多4条记录，"
        "忽略疑问、假设、转述和他人情况。只输出 JSON 数组，不要解释。\n"
        f"当前日期: {eval_date.isoformat()}，领域提示: {domain_hint}\n"
        "每项字段: domain(energy|travel|general), category(objective_fact|baseline_habit|scoped_constraint|soft_preference), "
        "target(动作ID或priority_weights/max_walk_km/has_bike), value, "
        "attribution(temporary_barrier|standing_dislike|resource_missing|already_doing|comfort_barrier|family_barrier|explicit_preference|unknown_reason|fact_correction|retraction), "
        "scope_type(standing|single_turn|date_bounded|context_conditional), "
        "valid_until(YYYY-MM-DD或null), condition(对象), evidence_span(必须是用户原话子串)。"
    )
    try:
        resp = llm_client.chat(
            [
                {"role": "system", "content": prompt},
                {"role": "user", "content": str(message)[:600]},
            ],
            temperature=0,
            max_tokens=256,
            timeout=6.0,
            max_retries=0,
        )
    except Exception:
        return []
    raw_content = getattr(resp, "content", None) if not isinstance(resp, dict) else resp.get("content")
    if not isinstance(raw_content, str) or not raw_content.strip():
        return []
    text = raw_content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S).strip()
    try:
        items = json.loads(text)
    except (ValueError, TypeError):
        return []
    if not isinstance(items, list):
        return []

    verified: List[ExtractedBelief] = []
    cleaned = _clean_text(message)
    for item in items[:4]:
        if not isinstance(item, dict):
            continue
        span = str(item.get("evidence_span") or "").strip()
        if not _span_grounded(span, cleaned) or _is_polluted_clause(span):
            continue
        dom = item.get("domain")
        cat = item.get("category")
        tgt = item.get("target")
        attr = item.get("attribution")
        st = item.get("scope_type", "standing")
        if (dom not in ("energy", "travel", "general") or cat not in CATEGORIES
                or not isinstance(tgt, str) or not tgt.strip()
                or attr not in ATTRIBUTIONS or st not in SCOPE_TYPES):
            continue
        vu = item.get("valid_until")
        vf = eval_date.isoformat() if st in ("date_bounded", "single_turn") else None
        if st == "date_bounded" and not vu:
            vu = (eval_date + timedelta(days=6)).isoformat()
        val = item.get("value")
        if cat == "soft_preference" and isinstance(val, str):
            val = {"priority": val, "weights": weights_for_priority(val)}
        elif cat == "soft_preference" and isinstance(val, dict) and "weights" not in val:
            prio = str(val.get("priority") or "balanced")
            val = {"priority": prio, "weights": weights_for_priority(prio)}
        verified.append(ExtractedBelief(
            domain=dom,
            category=cat,
            target=tgt.strip()[:128],
            value=val,
            attribution=attr,
            scope_type="single_turn" if attr == "unknown_reason" else st,
            valid_from=vf,
            valid_until=vu,
            condition=dict(item.get("condition") or {}) if isinstance(item.get("condition"), dict) else {},
            source="llm_extracted_verified",
            evidence_span=span[:180],
            confidence=0.85 if attr != "unknown_reason" else 0.6,
            is_retraction=(attr == "retraction"),
            needs_clarification=(attr == "unknown_reason"),
        ))
    return verified


def extract_beliefs(
    message: str,
    *,
    domain_hint: str = "general",
    eval_date: Optional[date] = None,
    pending_target: Optional[str] = None,
    llm_client: Any = None,
) -> ExtractionResult:
    """Hybrid extraction: deterministic fast path first, optional guarded LLM fallback."""
    ref_date = eval_date or date.today()
    res = extract_beliefs_deterministic(
        message,
        domain_hint=domain_hint,
        eval_date=ref_date,
        pending_target=pending_target,
    )
    # If fast path yielded high-confidence beliefs (not solely ambiguous unknown_reason), skip LLM cost.
    only_ambiguous = bool(res.beliefs) and all(b.attribution == "unknown_reason" for b in res.beliefs)
    if (res.beliefs and not only_ambiguous) or llm_client is None:
        return res
    cleaned = _clean_text(message)
    if not cleaned or _is_polluted_clause(cleaned) or not _LLM_TRIGGER_CUE.search(cleaned):
        return res
    llm_items = _extract_beliefs_via_llm(
        cleaned, llm_client=llm_client, domain_hint=domain_hint, eval_date=ref_date
    )
    if llm_items:
        if only_ambiguous:
            # Replace low-confidence unknown_reason stubs with verified higher-confidence attributions
            llm_targets = {b.target for b in llm_items}
            res.beliefs = [b for b in res.beliefs if b.target not in llm_targets]
        res.beliefs.extend(llm_items)
        res.used_llm = True
        if any(b.needs_clarification for b in llm_items) and not res.clarification_prompt:
            res.clarification_prompt = (
                "明白，本轮先不安排这项。请问是这次临时不方便，还是以后都不想推荐？（可直接跳过）"
            )
    return res


def apply_extracted_beliefs(
    store: ScopedBeliefStore,
    user_id: str,
    extraction: ExtractionResult,
    *,
    turn_id: str = "",
    session_id: str = "",
    eval_date: Optional[date] = None,
) -> List[BeliefEvent]:
    """Commit extracted beliefs into ScopedBeliefStore, handling retractions cleanly."""
    committed: List[BeliefEvent] = []
    created_iso = f"{eval_date.isoformat()}T12:00:00+00:00" if eval_date else datetime.now(timezone.utc).isoformat()
    for item in extraction.beliefs:
        if item.is_retraction:
            store.retract(
                user_id=user_id,
                target=item.target,
                domain=item.domain,
                evidence_span=item.evidence_span,
                turn_id=turn_id,
                session_id=session_id,
                source=item.source,
                created_at=created_iso,
            )
            continue
        ev = store.record_event(
            user_id=user_id,
            domain=item.domain,
            category=item.category,
            target=item.target,
            value=item.value,
            attribution=item.attribution,
            scope_type=item.scope_type,
            valid_from=item.valid_from,
            valid_until=item.valid_until,
            condition=item.condition,
            source=item.source,
            evidence_span=item.evidence_span,
            confidence=item.confidence,
            turn_id=turn_id,
            session_id=session_id,
            created_at=created_iso,
        )
        committed.append(ev)
    return committed


__all__ = [
    "ExtractedBelief",
    "ExtractionResult",
    "extract_beliefs_deterministic",
    "extract_beliefs",
    "apply_extracted_beliefs",
]
