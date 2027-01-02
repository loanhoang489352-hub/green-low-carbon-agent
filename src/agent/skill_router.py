"""Progressive Skill Disclosure & Minimal Tool Subset Router (Antigravity-style).

Eliminates dumping the full ToolRegistry into every ReAct prompt:
  1. Stage 1 (Metadata Routing): inspects user query + domain hint against compact
     SkillSpec metadata (supports multi-domain hybrid tasks!).
  2. Stage 2 (On-Demand Disclosure): returns ONLY the matched tools and concise
     skill guardrails/instructions for the active turn, shrinking prompt noise.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple


@dataclass(frozen=True)
class SkillSpec:
    name: str
    domain: str
    summary: str
    tool_names: Tuple[str, ...]
    trigger_pattern: str
    instructions: str
    skill_md_path: Optional[str] = None
    allow_implicit_invocation: bool = True
    allowed_tools: Optional[Tuple[str, ...]] = None
    allow_script_execution: bool = False
    version: str = "2.0.0"
    source: str = "builtin"
    reference_triggers: Tuple[Tuple[str, str], ...] = ()


# Canonical tool alias mapping: maps legacy/deprecated skill declarations to actual ToolRegistry names (A01-1).
CANONICAL_TOOL_ALIASES: Dict[str, str] = {
    "energy_action_tracker": "action_tracker",
    "carbon_footprint": "carbon_footprint_query",
}
_REVERSE_TOOL_ALIASES: Dict[str, Tuple[str, ...]] = {
    "action_tracker": ("energy_action_tracker",),
    "carbon_footprint_query": ("carbon_footprint",),
}
_VALID_TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")


def normalize_tool_name(name: str) -> str:
    """Normalize a declared tool name to its canonical ToolRegistry name."""
    cleaned = str(name or "").strip()
    if not cleaned:
        return ""
    return CANONICAL_TOOL_ALIASES.get(cleaned, cleaned)


def normalize_tool_names(names: Iterable[str]) -> Tuple[str, ...]:
    """Normalize and deduplicate an iterable of tool names while preserving order."""
    out: List[str] = []
    seen: Set[str] = set()
    for raw in names:
        canon = normalize_tool_name(raw)
        if canon and canon not in seen:
            seen.add(canon)
            out.append(canon)
    return tuple(out)


def classify_tool_namespace(name: str) -> str:
    """Classify a tool name into approved namespaces: 'mcp', 'pack', 'host', or 'invalid'."""
    cleaned = str(name or "").strip()
    if not cleaned:
        return "invalid"
    if cleaned.startswith("mcp_"):
        return "mcp" if _VALID_TOOL_NAME_RE.match(cleaned) else "invalid"
    if cleaned.startswith(("pack_", "pack:", "pack.")):
        rest = cleaned[5:]
        return "pack" if rest and _VALID_TOOL_NAME_RE.match(rest) else "invalid"
    if ":" in cleaned or "/" in cleaned or "\\" in cleaned:
        return "invalid"
    if _VALID_TOOL_NAME_RE.match(cleaned):
        return "host"
    return "invalid"


def skill_contract_checker(
    registered_tools: Iterable[str],
    skill_declarations: Optional[Sequence[Any]] = None,
) -> Dict[str, Any]:
    """Verify skill tool declarations against registered tools and approved namespaces (A01-1).

    Checks canonical names, namespaces (host / pack / mcp), legacy alias mismatches,
    and unmapped/stale tool names.
    """
    reg_list = [str(t).strip() for t in registered_tools if str(t).strip()]
    reg_set: Set[str] = set(reg_list)
    decls = list(skill_declarations) if skill_declarations is not None else list(DEFAULT_SKILL_SPECS)

    namespaces: Dict[str, List[str]] = {"host": [], "pack": [], "mcp": []}
    invalid_namespaces: List[Dict[str, str]] = []
    for tname in sorted(reg_set):
        ns = classify_tool_namespace(tname)
        if ns in namespaces:
            namespaces[ns].append(tname)
        else:
            invalid_namespaces.append({"scope": "registered", "tool": tname, "namespace": ns})

    alias_mismatches: List[Dict[str, str]] = []
    unmapped_tools: List[Dict[str, str]] = []
    referenced: Set[str] = set()

    for decl in decls:
        if isinstance(decl, SkillSpec):
            sname = decl.name
            fields = [("tool_names", decl.tool_names), ("allowed_tools", decl.allowed_tools or ())]
        elif isinstance(decl, dict):
            sname = str(decl.get("name") or "<unnamed>")
            t_raw = decl.get("tool_names") if "tool_names" in decl else decl.get("tools", ())
            a_raw = decl.get("allowed_tools") or decl.get("allowed-tools") or ()
            fields = [
                ("tool_names", _parse_allowed_tools(t_raw) if isinstance(t_raw, str) else tuple(t_raw or ())),
                ("allowed_tools", _parse_allowed_tools(a_raw) if isinstance(a_raw, str) else tuple(a_raw or ())),
            ]
        else:
            continue

        for field_name, items in fields:
            for raw_tool in items:
                declared = str(raw_tool or "").strip()
                if not declared:
                    continue
                ns = classify_tool_namespace(declared)
                if ns == "invalid":
                    invalid_namespaces.append({
                        "scope": f"skill:{sname}:{field_name}",
                        "tool": declared,
                        "namespace": ns,
                    })
                canonical = normalize_tool_name(declared)
                if canonical != declared:
                    alias_mismatches.append({
                        "skill": sname,
                        "field": field_name,
                        "declared": declared,
                        "canonical": canonical,
                    })
                if canonical in reg_set:
                    referenced.add(canonical)
                elif declared in reg_set:
                    referenced.add(declared)
                else:
                    unmapped_tools.append({
                        "skill": sname,
                        "field": field_name,
                        "tool": declared,
                        "canonical": canonical,
                        "namespace": ns,
                    })

    unreferenced = sorted(reg_set - referenced)
    ok = not (alias_mismatches or unmapped_tools or invalid_namespaces)
    return {
        "ok": ok,
        "checked_skills": len(decls),
        "registered_count": len(reg_set),
        "canonical_map": dict(CANONICAL_TOOL_ALIASES),
        "namespaces": namespaces,
        "alias_mismatches": alias_mismatches,
        "unmapped_tools": unmapped_tools,
        "invalid_namespaces": invalid_namespaces,
        "unreferenced_registered_tools": unreferenced,
    }


MOBILITY_REQUESTS = {
    "mcp_rail_server_rail_tickets": r"12306|高铁票|动车票|火车票|余票|二等座|高铁车次|动车车次",
    "mcp_amap_charging": r"充电站|充电桩",
    "mcp_amap_traffic": r"路况|道路拥堵|交通态势",
    "mcp_outdoor_conditions": r"空气质量|雾霾|AQI|PM2[.．]5|天气预警|台风预警|高温预警",
}


def requested_mobility_tools(text):
    if not text or re.search(r"不要|不想|不查|别查|不用|无需|禁止|取消|不联网|拒绝|什么是|解释|原理", text):
        return ()
    return tuple(name for name, pattern in MOBILITY_REQUESTS.items()
                 if re.search(pattern, text, re.I) and
                 re.search(r"查|看|核对|对比|哪里|附近|有没有|如何|怎么样|多少|找|实时|现在|当前", text))


def standalone_mobility(text):
    if re.search(r"行程|一日游|[天日]游|旅行|旅游|游玩|规划|出行方案|怎么走|怎么去|记住|忘掉|撤回|之前|上次", text):
        return ()
    return requested_mobility_tools(text)


# Built-in domain skill catalog mapped onto GreenAgent's registered ToolRegistry names.
DEFAULT_SKILL_SPECS: List[SkillSpec] = [
    SkillSpec(
        name="low_carbon_diet_consumption", domain="lifestyle", version="1.0.0",
        summary="按重量或件数比较食物和商品的生命周期排放",
        tool_names=("diet_consumption_lca",), allowed_tools=("diet_consumption_lca",),
        trigger_pattern=r"低碳饮食|饮食|食材|食品替代|(?:猪肉|牛肉|鸡肉|食物|商品|消费品|手机|一餐|午餐).{0,18}(?:碳|排放|减排|替代|LCA)|消费碳",
        instructions="用 diet_consumption_lca 比较原清单与替代清单，每项需 name、quantity、unit。食材按食用量。缺因子时索取来源，披露代理值和边界。",
        skill_md_path="skills/low-carbon-diet-consumption/SKILL.md",
        reference_triggers=(("references/usage.md", r"因子|边界|替代|示例|LCA"),),
    ),
    SkillSpec(
        name="ev_and_smart_home_scheduler", domain="lifestyle", version="1.0.0",
        summary="按电价、绿电、设备功率及连续可用窗口排程",
        tool_names=("ev_and_smart_home_scheduler",), allowed_tools=("ev_and_smart_home_scheduler",),
        trigger_pattern=r"谷电充电|分时调度|峰谷调度|智能家居|(?:光伏|电车|新能源车|电动车|家电|洗衣机|热水器).{0,15}(?:定时|排程|调度|充电计划|何时充电|几点充电|谷电)",
        instructions="使用 ev_and_smart_home_scheduler。确认24小时电价、功率余量和各设备运行窗口，缺项先问。只交付定时建议，不能宣称已控制设备。",
        skill_md_path="skills/ev-and-smart-home-scheduler/SKILL.md",
        reference_triggers=(("references/usage.md", r"功率|时段|充电|跨夜|示例"),),
    ),
    SkillSpec(
        name="household_energy_budget", domain="lifestyle", version="1.0.0",
        summary="按成员匿名打卡复盘家庭电水气预算与异常",
        tool_names=("household_energy_budget",), allowed_tools=("household_energy_budget",),
        trigger_pattern=r"家庭协作|家庭用量|(?:家庭|全家|用电|用水|水电气|电水气|燃气|用能|能源).{0,8}(?:预算|超支|超标|异常用量)",
        instructions="用 household_energy_budget 按月核对匿名打卡。询问月度目标、统计日期及各项日增量。不要查询其他账户，缺报不补零。",
        skill_md_path="skills/household-energy-budget/SKILL.md",
        reference_triggers=(("references/usage.md", r"异常|打卡|账单|示例"),),
    ),
    SkillSpec(
        name="low_carbon_travel",
        domain="travel",
        summary="多 Skill 出行编排（需求槽位/实况路线/多日行程/碳排审计/效用排序/行为闭环/稳定交付）与 6 门禁 Harness 外壳",
        tool_names=("travel_planning", "carbon_behavior_quantification"),
        trigger_pattern=r"出行|路线|怎么走|通勤|公交|地铁|骑车|骑行|步行|打车|自驾|高铁|火车|天气|从.{1,20}到|旅游|行程|酒店",
        instructions=(
            "出行规划由 TravelHarness 多 Skill 编排执行（travel_intent_intake → "
            "travel_route_acquisition/travel_itinerary_orchestrator → travel_carbon_audit → "
            "travel_preference_ranker → travel_behavior_closure → travel_delivery_presenter），"
            "强制通过 6 门禁校验与确定性自愈：雨雪/超步行上限/作用域排除方式不得推荐，缺失碳排不得填0。"
        ),
        skill_md_path="skills/low-carbon-travel/SKILL.md",
        allowed_tools=("travel_planning", "carbon_behavior_quantification"),
        reference_triggers=(
            ("references/report-contract.md", r"报告|HTML|导出|下载|预览|deliver|report"),
            ("references/evidence-contract.md", r"碳排|排放因子|核验|证据|口径|来源|边界|evidence|factor"),
            ("references/multi-skill-harness.md", r"编排|门禁|harness|多skill|多技能|自愈"),
        ),
    ),
    SkillSpec(
        name="energy_planning",
        domain="energy",
        summary="家庭节电/节水/节气规划、画像读写与行动追踪",
        tool_names=("household_profile", "energy_planner", "action_tracker"),
        trigger_pattern=r"节能|节电|省电|节水|省水|燃气|电费|水费|空调|热水器|洗衣机|冰箱|家庭|家电|滤网|待机|淋浴|洗澡|打卡",
        instructions="家庭节能优先读 household_profile 再调 energy_planner；严守设备与基线约束，未量化项不得虚构数字。",
        skill_md_path="skills/energy-planning/SKILL.md",
        allowed_tools=("household_profile", "energy_planner", "action_tracker"),
        reference_triggers=(
            ("references/execution-contract.md", r"委托|审批|执行|合同|确认|contract"),
            ("references/appliance-baseline.md", r"家电|基线|电费|水费|燃气|空调|热水器|冰箱|排除"),
            ("references/report-contract.md", r"报告|HTML|导出|下载"),
        ),
    ),
    SkillSpec(
        name="carbon_accounting",
        domain="general",
        summary="碳足迹查询、碳排/减排量情景核算与报告导出",
        tool_names=("carbon_behavior_quantification", "carbon_footprint_query", "report_export", "carbon_inclusive_ledger"),
        trigger_pattern=r"碳普惠|碳积分|碳排|碳足迹|减排|多少碳|CO2|二氧化碳|核算|报告|导出|账本|抵消|排放因子",
        instructions="碳普惠凭证对账调用 carbon_inclusive_ledger，按地区及用户提供的脱敏凭证核对，不签发。其他碳核算注明气体、边界与估算属性，规划量与实测分开。",
        skill_md_path="skills/carbon-accounting/SKILL.md",
        allowed_tools=("carbon_behavior_quantification", "carbon_footprint_query", "report_export", "carbon_inclusive_ledger"),
        reference_triggers=(
            ("references/factor-boundaries.md", r"因子|边界|口径|LCA|生命周期|气体|估算|碳普惠|凭证|碳积分"),
            ("references/report-export.md", r"报告|导出|下载|HTML"),
        ),
    ),
    SkillSpec(
        name="policy_knowledge",
        domain="general",
        summary="低碳政策、标准依据检索与时效新闻查证",
        tool_names=("knowledge_retrieval", "live_search"),
        trigger_pattern=r"政策|补贴|标准|阶梯电价|发改委|双碳|碳中和|碳达峰|垃圾分类|规定|最新|新闻|为什么|怎么算",
        instructions="政策与标准优先调用 knowledge_retrieval，缺时效资料再补查 live_search，严禁编造条款。",
        skill_md_path="skills/policy-query/SKILL.md",
        allowed_tools=("knowledge_retrieval", "live_search"),
        reference_triggers=(
            ("references/execution-contract.md", r"政策|法规|补贴|标准|条文|contract"),
            ("references/evidence-grading.md", r"证据|等级|现行|时效|历史|来源|verified"),
        ),
    ),
    SkillSpec(
        name="daily_behavior_coaching",
        domain="general",
        summary="日常低门槛环保行动与习惯支架建议",
        tool_names=("daily_eco_tip", "action_tracker"),
        trigger_pattern=r"小贴士|日常环保|今天做什么|习惯|坚持|打卡|懒得|没动力|怎么开始",
        instructions="日常习惯建议结合用户行为阶段与障碍给出最小可执行一步与 If-Then 触发提示。",
        skill_md_path="skills/daily-behavior-coaching/SKILL.md",
        allowed_tools=("daily_eco_tip", "action_tracker"),
        reference_triggers=(
            ("references/ttm-if-then.md", r"习惯|坚持|障碍|遇阻|If-Then|触发|阶段|TTM"),
        ),
    ),
    SkillSpec(
        name="memory_continuity",
        domain="general",
        summary="跨会话长期记忆检索、6个月历史归档回溯与显式记忆写入",
        tool_names=("memory_search", "memory_remember"),
        trigger_pattern=r"记住|记一下|别忘|不要忘|刚才|之前|上次|前面|还记得|说过|提过|上个月|半年前|历史|预算|偏好|搬家|搬到",
        instructions="用户问历史对话或偏好时先调 memory_search 核查，严禁凭空编造；用户明确要求记住时调 memory_remember 落盘并复述已记住内容。",
        skill_md_path="skills/memory-continuity/SKILL.md",
        allowed_tools=("memory_search", "memory_remember"),
        reference_triggers=(
            ("references/retraction-and-isolation.md", r"遗忘|撤回|删除|否定|更正|隔离|账号|示例"),
        ),
    ),
]


@dataclass
class SkillRouteResult:
    matched_skills: List[str] = field(default_factory=list)
    matched_domains: List[str] = field(default_factory=list)
    selected_tools: List[str] = field(default_factory=list)
    skill_instructions: List[str] = field(default_factory=list)
    is_hybrid: bool = False
    available_tool_count: int = 0
    selected_tool_count: int = 0
    disclosed_tiers: Dict[str, List[str]] = field(default_factory=dict)
    disclosed_references: Dict[str, List[str]] = field(default_factory=dict)
    disclosure_blocked: Dict[str, str] = field(default_factory=dict)
    deduplicated_keys: List[str] = field(default_factory=list)
    skill_checksums: Dict[str, str] = field(default_factory=dict)
    allowed_tools_enforced: Optional[List[str]] = None
    script_execution_allowed: bool = False

    @property
    def tool_reduction_ratio(self) -> float:
        if self.available_tool_count <= 0:
            return 0.0
        return round(1.0 - (self.selected_tool_count / self.available_tool_count), 4)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["tool_reduction_ratio"] = self.tool_reduction_ratio
        return d


_TIER2_MAX_CHARS = 2400
_TIER3_MAX_CHARS = 1200
_FRONTMATTER_RE = re.compile(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n?", re.S)


def _parse_frontmatter(text: str) -> Tuple[Dict[str, Any], str]:
    """Parse minimal YAML frontmatter from SKILL.md without external dependencies."""
    match = _FRONTMATTER_RE.match(text or "")
    if not match:
        return {}, str(text or "").strip()
    meta: Dict[str, Any] = {}
    section = None
    for raw_line in match.group(1).splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        if not line.startswith((" ", "\t")) and ":" in line:
            k, _, v = line.partition(":")
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if v == "":
                section = k
                meta.setdefault(k, {})
            else:
                section = None
                meta[k] = v
        elif section and ":" in line:
            k, _, v = line.strip().partition(":")
            if isinstance(meta.get(section), dict):
                meta[section][k.strip()] = v.strip().strip('"').strip("'")
    body = text[match.end():].strip()
    return meta, body


def _parse_allowed_tools(raw: Any) -> Tuple[str, ...]:
    if not raw:
        return ()
    if isinstance(raw, (list, tuple)):
        return tuple(str(x).strip() for x in raw if str(x).strip())
    return tuple(tok.strip() for tok in re.split(r"[\s,]+", str(raw)) if tok.strip())


def _parse_bool(raw: Any, default: bool = True) -> bool:
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return default
    val = str(raw).strip().lower()
    if val in ("false", "0", "no", "off"):
        return False
    if val in ("true", "1", "yes", "on"):
        return True
    return default


def _per_file_hashes(pkg_dir: Path) -> Dict[str, str]:
    """Compute immutable per-file SHA-256 digests under a skill package (anti-TOCTOU)."""
    import hashlib
    root = Path(pkg_dir).resolve()
    digests: Dict[str, str] = {}
    for f in sorted(root.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            rel = f.relative_to(root).as_posix()
            digests[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
    return digests


def validate_skill_package_three_tier(pkg_dir: Path) -> Dict[str, Any]:
    """CE-5.1 static validator: valid frontmatter, bounded body, Tier 1 zero body/manual leakage."""
    pkg_dir = Path(pkg_dir)
    errors: List[str] = []
    skill_md = pkg_dir / "SKILL.md"
    if not skill_md.is_file():
        return {"valid": False, "errors": ["missing_skill_md"]}
    raw = skill_md.read_text(encoding="utf-8", errors="replace")
    fm, body = _parse_frontmatter(raw)
    if not fm.get("name"):
        errors.append("missing_frontmatter_name")
    desc = str(fm.get("description") or "").strip()
    if not desc:
        errors.append("missing_frontmatter_description")
    elif len(desc) > 260 or "\n" in desc:
        errors.append("tier1_description_unbounded_or_leaks_body")
    if not body:
        errors.append("empty_tier2_body")
    elif len(body) > 16000:
        errors.append("tier2_body_exceeds_bound")
    refs_dir = pkg_dir / "references"
    refs = sorted(p.name for p in refs_dir.glob("*.md")) if refs_dir.is_dir() else []
    if not refs:
        errors.append("missing_tier3_references")
    return {"valid": not errors, "errors": errors, "name": fm.get("name"), "references": refs}


def _verify_and_read_skill_package(
    pkg_dir: Path,
    *,
    reviewed_hashes: Optional[Dict[str, Any]] = None,
    requested_refs: Sequence[str] = (),
    platform_tool_cap: Optional[Sequence[str]] = None,
    force_explicit_only: bool = False,
) -> Dict[str, Any]:
    """Verify package review gate + bundle & per-file checksums before reading Tier 2/3.

    CE-6.2/CE-6.3: Immutable bundle + per-file hash binding (anti-TOCTOU),
    scripts_enabled=False always, platform capability allowlist cap overrides
    any self-declared superset allowed-tools, optional force_explicit_only.
    """
    pkg_dir = Path(pkg_dir)
    skill_md = pkg_dir / "SKILL.md"
    if not pkg_dir.is_dir() or not skill_md.is_file():
        return {"approved": False, "reason": "missing_skill_md"}

    try:
        from skill_market.manifest import SkillManifest, compute_checksum
        checksum = compute_checksum(pkg_dir)
        file_hashes = _per_file_hashes(pkg_dir)
    except Exception:
        return {"approved": False, "reason": "checksum_unavailable"}

    raw_md = skill_md.read_text(encoding="utf-8", errors="replace")
    fm, body = _parse_frontmatter(raw_md)
    name = str(fm.get("name") or pkg_dir.name).strip()
    version = str(
        (fm.get("metadata") or {}).get("version") if isinstance(fm.get("metadata"), dict)
        else fm.get("version") or ""
    ).strip()
    if not version and (pkg_dir / "skill.json").is_file():
        try:
            manifest = SkillManifest.from_dir(pkg_dir)
            version = manifest.version
            name = manifest.name or name
        except Exception:
            pass

    if reviewed_hashes is not None:
        expected = reviewed_hashes.get(f"{name}@{version}") or reviewed_hashes.get(name)
        if not expected:
            return {
                "approved": False,
                "reason": "unreviewed_revision",
                "name": name,
                "version": version,
                "checksum": checksum,
            }
        if isinstance(expected, dict):
            if expected.get("bundle_sha256") != checksum:
                return {
                    "approved": False,
                    "reason": "checksum_mismatch",
                    "name": name,
                    "version": version,
                    "checksum": checksum,
                }
            expected_files = expected.get("files") or {}
            if expected_files and expected_files != file_hashes:
                return {
                    "approved": False,
                    "reason": "file_hash_toctou_mismatch",
                    "name": name,
                    "version": version,
                    "checksum": checksum,
                }
        elif expected != checksum:
            return {
                "approved": False,
                "reason": "checksum_mismatch",
                "name": name,
                "version": version,
                "checksum": checksum,
            }
    else:
        try:
            from skill_market.quality import assess_local_package
            violations = assess_local_package(pkg_dir)
        except Exception:
            violations = ["quality_gate_unavailable"]
        if violations:
            return {
                "approved": False,
                "reason": violations[0],
                "violations": list(violations),
                "name": name,
                "version": version,
                "checksum": checksum,
            }

    has_declared_allowed_key = ("allowed-tools" in fm) or ("allowed_tools" in fm)
    declared_tools = normalize_tool_names(_parse_allowed_tools(fm.get("allowed-tools") or fm.get("allowed_tools")))
    has_strict_allowed = bool(declared_tools) or has_declared_allowed_key or (platform_tool_cap is not None)
    # CE-6.3 / A01-2: Platform capability allowlist cap strictly overrides any self-declared superset.
    # An explicit empty platform_tool_cap or empty intersection FAILS CLOSED to () with has_strict_allowed=True.
    if platform_tool_cap is not None:
        cap_set = set(normalize_tool_names(platform_tool_cap))
        if not cap_set:
            allowed_tools: Tuple[str, ...] = ()
        elif declared_tools or has_declared_allowed_key:
            allowed_tools = tuple(t for t in declared_tools if t in cap_set)
        else:
            allowed_tools = tuple(sorted(cap_set))
    else:
        allowed_tools = declared_tools
    allow_implicit = False if force_explicit_only else _parse_bool(
        fm.get("allow_implicit_invocation") or fm.get("allow-implicit-invocation"), True
    )

    refs_loaded: Dict[str, str] = {}
    resolved_root = pkg_dir.resolve()
    for rel in requested_refs:
        rel_clean = str(rel or "").replace("\\", "/").lstrip("/")
        # Only allow markdown references under references/; NEVER scripts/
        if not rel_clean.startswith("references/") or not rel_clean.endswith(".md"):
            continue
        candidate = (pkg_dir / rel_clean).resolve()
        if not candidate.is_relative_to(resolved_root) or not candidate.is_file():
            continue
        # Anti-TOCTOU: re-verify file hash before returning content
        if file_hashes.get(rel_clean) != _per_file_hashes(pkg_dir).get(rel_clean):
            return {
                "approved": False,
                "reason": "file_hash_toctou_mismatch",
                "name": name,
                "version": version,
                "checksum": checksum,
            }
        ref_text = candidate.read_text(encoding="utf-8", errors="replace").strip()
        if len(ref_text) > _TIER3_MAX_CHARS:
            ref_text = ref_text[:_TIER3_MAX_CHARS] + "\n…[参考合同已截断]"
        refs_loaded[rel_clean] = ref_text

    clipped_body = body[:_TIER2_MAX_CHARS] + ("\n…[技能正文已截断]" if len(body) > _TIER2_MAX_CHARS else "")
    return {
        "approved": True,
        "name": name,
        "version": version,
        "checksum": checksum,
        "file_hashes": file_hashes,
        "body": clipped_body,
        "allowed_tools": allowed_tools,
        "has_strict_allowed": has_strict_allowed,
        "allow_implicit_invocation": allow_implicit,
        "scripts_enabled": False,
        "references": refs_loaded,
    }


class ProgressiveSkillRouter:
    """Three-tier progressive disclosure router over registered skills and verified local packages."""

    def __init__(self, specs: Optional[Sequence[SkillSpec]] = None) -> None:
        self._host_catalog = specs is None
        self.specs: List[SkillSpec] = list(specs if specs is not None else DEFAULT_SKILL_SPECS)

    def metadata_index(self) -> List[Dict[str, Any]]:
        """Compact Tier-1 metadata exposed before full skill disclosure."""
        return [
            {
                "name": s.name,
                "domain": s.domain,
                "summary": s.summary,
                "tools": list(s.tool_names),
                "allow_implicit_invocation": s.allow_implicit_invocation,
                "allowed_tools": list(s.allowed_tools) if s.allowed_tools is not None else None,
                "version": s.version,
                "source": s.source,
            }
            for s in self.specs
        ]

    def route(
        self,
        message: str,
        *,
        available_tools: Optional[Iterable[str]] = None,
        domain_hint: Optional[str] = None,
        include_discover_meta: bool = False,
        explicit_skills: Optional[Iterable[str]] = None,
        reviewed_hashes: Optional[Dict[str, Any]] = None,
        injected_keys: Optional[Set[str]] = None,
        session_id: str = "default",
        compaction_epoch: int = 0,
        platform_tool_caps: Optional[Dict[str, Sequence[str]]] = None,
        force_explicit_extensions: bool = False,
        allowed_tools: Optional[Iterable[str]] = None,
    ) -> SkillRouteResult:
        text = str(message or "")
        avail_list = list(dict.fromkeys(available_tools)) if available_tools is not None else None
        avail_set: Optional[Set[str]] = set(avail_list) if avail_list is not None else None
        explicit_set: Set[str] = {str(s).strip() for s in (explicit_skills or ()) if str(s).strip()}
        seen_keys: Set[str] = injected_keys if injected_keys is not None else set()
        caller_allowed_set: Optional[Set[str]] = (
            set(normalize_tool_names(allowed_tools)) if allowed_tools is not None else None
        )

        # A01-2 / CE-8.1: Explicit empty caller allowlist FAILS CLOSED immediately.
        if caller_allowed_set is not None and len(caller_allowed_set) == 0:
            return SkillRouteResult(
                matched_skills=[],
                matched_domains=[],
                selected_tools=[],
                skill_instructions=[],
                is_hybrid=False,
                available_tool_count=len(avail_list) if avail_list is not None else 0,
                selected_tool_count=0,
                allowed_tools_enforced=[],
                script_execution_allowed=False,
            )

        # Direct fact lookups are independent of the reviewed travel-planning
        # package. Never append tools to an active package's permission list.
        direct = standalone_mobility(text) if self._host_catalog and not explicit_set else ()
        if direct and avail_set is not None and platform_tool_caps is None:
            names_set = set(direct) & avail_set
            if caller_allowed_set is not None:
                names_set &= caller_allowed_set
            names = sorted(names_set)
            return SkillRouteResult(
                matched_domains=["travel"], selected_tools=names,
                selected_tool_count=len(names), available_tool_count=len(avail_set),
                allowed_tools_enforced=names, script_execution_allowed=False,
                skill_instructions=["仅查用户明确指定的公共车站及日期、查询点或路段经纬度，缺项先问。"
                                    "不推断住址，不补全未知结果，区分 POI 与可用枪位，分段路况只对应查询方向。"],
            )

        matched: List[SkillSpec] = []
        for spec in self.specs:
            is_explicit = spec.name in explicit_set or spec.name.replace("_", "-") in explicit_set
            if is_explicit:
                matched.append(spec)
                continue
            if not spec.allow_implicit_invocation:
                continue
            if re.search(spec.trigger_pattern, text, re.I):
                matched.append(spec)

        # Fallback to domain_hint if regex matched nothing
        if not matched and domain_hint in ("energy", "travel"):
            for spec in self.specs:
                if spec.domain == domain_hint and spec.allow_implicit_invocation:
                    matched.append(spec)

        # Safe default: expose compact knowledge + daily tip rather than full tool dump
        if not matched:
            for spec in self.specs:
                if spec.name in ("policy_knowledge", "daily_behavior_coaching") and spec.allow_implicit_invocation:
                    matched.append(spec)

        selected: List[str] = []
        instructions: List[str] = []
        domains: List[str] = []
        disclosed_tiers: Dict[str, List[str]] = {}
        disclosed_references: Dict[str, List[str]] = {}
        disclosure_blocked: Dict[str, str] = {}
        deduplicated_keys: List[str] = []
        skill_checksums: Dict[str, str] = {}
        enforced_allowed: Set[str] = set()
        has_strict_allowed = caller_allowed_set is not None

        for spec in matched:
            if spec.domain not in domains:
                domains.append(spec.domain)
            tiers = ["tier1"]
            spec_tools: Tuple[str, ...] = normalize_tool_names(spec.tool_names)
            pkg_disclosed = None

            spec_cap: Optional[Sequence[str]] = None
            if platform_tool_caps is not None:
                if spec.name in platform_tool_caps:
                    spec_cap = platform_tool_caps[spec.name]
                elif spec.name.replace("_", "-") in platform_tool_caps:
                    spec_cap = platform_tool_caps[spec.name.replace("_", "-")]
                elif "*" in platform_tool_caps:
                    spec_cap = platform_tool_caps["*"]

            if spec.skill_md_path:
                pkg_path = Path(spec.skill_md_path)
                pkg_dir = pkg_path.parent if pkg_path.name.lower() == "skill.md" else pkg_path
                req_refs = [
                    rel for rel, pat in spec.reference_triggers
                    if re.search(pat, text, re.I)
                ]
                pkg_info = _verify_and_read_skill_package(
                    pkg_dir,
                    reviewed_hashes=reviewed_hashes,
                    requested_refs=req_refs,
                    platform_tool_cap=spec_cap,
                    force_explicit_only=force_explicit_extensions,
                )
                if pkg_info.get("approved"):
                    is_explicit = spec.name in explicit_set or pkg_info["name"] in explicit_set
                    if not pkg_info.get("allow_implicit_invocation", True) and not is_explicit:
                        disclosure_blocked[spec.name] = "implicit_invocation_disabled"
                    else:
                        pkg_disclosed = pkg_info
                        skill_checksums[spec.name] = pkg_info["checksum"]
                        if pkg_info.get("has_strict_allowed") or pkg_info.get("allowed_tools"):
                            spec_tools = normalize_tool_names(pkg_info.get("allowed_tools") or ())
                            has_strict_allowed = True
                            enforced_allowed.update(spec_tools)
                        tier2_key = f"{session_id}:{pkg_info['name']}@{pkg_info['version']}:{pkg_info['checksum'][:12]}:ep{compaction_epoch}:tier2"
                        if tier2_key in seen_keys:
                            deduplicated_keys.append(tier2_key)
                        else:
                            seen_keys.add(tier2_key)
                            tiers.append("tier2")
                            instructions.append(
                                f"[{spec.name}@{pkg_info['version']}#tier2:{pkg_info['checksum'][:8]}] "
                                + pkg_info["body"]
                            )
                        for ref_rel, ref_body in (pkg_info.get("references") or {}).items():
                            tier3_key = f"{session_id}:{pkg_info['name']}@{pkg_info['version']}:{pkg_info['checksum'][:12]}:ep{compaction_epoch}:tier3:{ref_rel}"
                            if tier3_key in seen_keys:
                                deduplicated_keys.append(tier3_key)
                            else:
                                seen_keys.add(tier3_key)
                                if "tier3" not in tiers:
                                    tiers.append("tier3")
                                disclosed_references.setdefault(spec.name, []).append(ref_rel)
                                instructions.append(
                                    f"[{spec.name}#tier3:{ref_rel}] {ref_body}"
                                )
                else:
                    disclosure_blocked[spec.name] = str(pkg_info.get("reason") or "unreviewed")

            if pkg_disclosed is None:
                builtin_key = f"{spec.name}@{spec.version}:builtin"
                if builtin_key in seen_keys:
                    deduplicated_keys.append(builtin_key)
                else:
                    seen_keys.add(builtin_key)
                    instructions.append(f"[{spec.name}] {spec.instructions}")
                if spec.allowed_tools is not None:
                    spec_allowed = set(normalize_tool_names(spec.allowed_tools))
                    spec_tools = tuple(t for t in spec_tools if t in spec_allowed)
                    if not spec_allowed:
                        has_strict_allowed = True
                if spec_cap is not None:
                    cap_set = set(normalize_tool_names(spec_cap))
                    spec_tools = tuple(t for t in spec_tools if t in cap_set)
                    has_strict_allowed = True
                    enforced_allowed.update(spec_tools)

            if caller_allowed_set is not None:
                spec_tools = tuple(t for t in spec_tools if t in caller_allowed_set)
                enforced_allowed.update(spec_tools)

            disclosed_tiers[spec.name] = tiers
            for tname in spec_tools:
                if avail_set is None:
                    resolved = tname
                elif tname in avail_set:
                    resolved = tname
                else:
                    # Compatibility: if a synthetic test only registered a legacy alias name
                    resolved = next(
                        (alias for alias in _REVERSE_TOOL_ALIASES.get(tname, ()) if alias in avail_set),
                        "",
                    )
                if resolved and resolved not in selected:
                    selected.append(resolved)

        if caller_allowed_set is not None:
            enforced_allowed &= caller_allowed_set
            selected = [t for t in selected if normalize_tool_name(t) in caller_allowed_set]

        if has_strict_allowed:
            selected = [t for t in selected if normalize_tool_name(t) in enforced_allowed]

        # Also include pack-bound MCP tools matching the active domains (only if actually registered in avail_set)
        if avail_set and not has_strict_allowed:
            try:
                from skill_market.packs import DomainPackCatalog

                active_domain_set = set(domains)
                matched_names = {s.name for s in matched}
                if matched_names & {"policy_knowledge", "carbon_accounting"} or re.search(
                    r"政策|补贴|国补|电价|峰谷|阶梯|电网|因子|碳普惠|国标|标准|本体|图谱", text
                ):
                    active_domain_set.add("policy")
                for pack in DomainPackCatalog().list_packs():
                    if not pack.get("healthy"):
                        continue
                    if pack.get("domain") in active_domain_set:
                        for mb in pack.get("mcp_bindings") or []:
                            srv = str(mb.get("server") or "").strip()
                            for tool in mb.get("tools") or []:
                                full = f"mcp_{srv}_{tool}" if srv and not str(tool).startswith("mcp_") else str(tool)
                                if full in avail_set and full not in selected:
                                    selected.append(full)
            except Exception:
                pass

        # Expose sandbox_python_calc when calculation / payback / comparison intent is present
        if avail_set and not has_strict_allowed and "sandbox_python_calc" in avail_set and "sandbox_python_calc" not in selected:
            if re.search(r"算|回本|多久|几年|对比|预算|电费|补贴|差价|比例|公式|划算", text):
                selected.append("sandbox_python_calc")

        # Expose mid-loop dynamic tool discovery & offload reader when enabled by caller
        if include_discover_meta and avail_set and not has_strict_allowed:
            for meta_name in ("discover_tools", "read_offload", "memory_search"):
                if meta_name in avail_set and meta_name not in selected:
                    selected.append(meta_name)

        # If none of the matched tools are registered in this test/runtime, fall back gracefully
        # ONLY when no strict permission boundary is active.
        if not selected and avail_list and not has_strict_allowed:
            selected = list(avail_list)

        return SkillRouteResult(
            matched_skills=[s.name for s in matched],
            matched_domains=domains,
            selected_tools=selected,
            skill_instructions=instructions,
            is_hybrid=(len(set(d for d in domains if d in ("energy", "travel"))) >= 2 or len(matched) >= 2),
            available_tool_count=len(avail_list) if avail_list is not None else len(selected),
            selected_tool_count=len(selected),
            disclosed_tiers=disclosed_tiers,
            disclosed_references=disclosed_references,
            disclosure_blocked=disclosure_blocked,
            deduplicated_keys=deduplicated_keys,
            skill_checksums=skill_checksums,
            allowed_tools_enforced=sorted(enforced_allowed) if has_strict_allowed else None,
            script_execution_allowed=False,
        )


__all__ = [
    "CANONICAL_TOOL_ALIASES",
    "normalize_tool_name",
    "normalize_tool_names",
    "classify_tool_namespace",
    "skill_contract_checker",
    "SkillSpec",
    "DEFAULT_SKILL_SPECS",
    "SkillRouteResult",
    "ProgressiveSkillRouter",
]
