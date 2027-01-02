"""Guarded household planning phases; the outer enhanced turn owns Run/STM."""
from dataclasses import dataclass, field
from copy import deepcopy
from time import perf_counter
from typing import Any, Callable, Optional
import os
import threading
import uuid
from agent.domain_execution import DomainInvocation, DomainValidation

_DRAFT_EXPLANATION_LOCK = threading.Lock()
_DRAFT_EXPLANATION_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
_DRAFT_EXPLANATION_MAX = 256
from agent.run_context import checkpoint_current_run, RunScopeError
from agent.model_admission import reserve_model_call
from agent.run_journal import RunJournalUnavailable
from agent.tool_runtime import RuntimeLimit
from agent.trace import Trace, JobCancelled
from agent.energy.planner import EnergyPlanner
from agent.energy.response import action_estimate, chat_summary, explanation_enabled, explanation_call_options
from utils.helpers import get_current_datetime

@dataclass(frozen=True)
class EnergyServices:
    profile_manager: Any
    state_store: Any
    merge_hints: Callable
    trusted_context: Callable
    load_history: Callable
    context_pack: Callable
    response_factory: Callable
    logger: Any

@dataclass(frozen=True)
class EnergyOptions:
    profile_mining_meta: dict | None = None
    llm_truly_available: bool = False
    auto_intake: bool = False
    apply_message_hints: bool = True
    profile_overlay: dict | None = None
    final_report: bool = False
    plan_stage: str | None = None

@dataclass
class EnergyWork:
    invocation: DomainInvocation
    options: EnergyOptions
    trace: Any = None
    energy_started: float = 0
    energy_step: int | None = None
    profile: Any = None
    profile_sources: dict = field(default_factory=dict)
    hints: dict = field(default_factory=dict)
    delegation_level: int = 3
    can_save: bool = False
    planner: Any = None
    focus: str = ''
    turn_priority: str | None = None
    plan: Any = None
    candidate_actions: dict = field(default_factory=dict)
    plan_elapsed_ms: float = 0
    profile_saved: bool = False
    optional_fields: list = field(default_factory=list)
    blocked_response: Any = None
    historical_profile: bool = False
    historical_note: str = ''
    saved: bool = False
    llm_explanation: str = ''
    llm_follow_up: list = field(default_factory=list)
    llm_reasoner_meta: dict = field(default_factory=dict)
    model_failure_info: dict = field(default_factory=dict)
    model_response_info: dict = field(default_factory=dict)
    profile_mining_meta: dict = field(default_factory=dict)
    constraint_provenance: dict | None = None
    constraint_task: dict = field(default_factory=dict)
    constraint_application: dict | None = None
    belief_projection: Any = None
    main_profile: dict | None = None
    barrier_adaptation: Any = None
    behavior_scaffold: dict | None = None
    exposure_decision_id: str | None = None
    belief_clarification: str | None = None
    draft_id: str | None = None
    expected_draft: str | None = None
    confirmation_status: str | None = None
    solo_only_boost: bool = False
    comfort_step_down_penalty: bool = False
    adaptive_max_difficulty: int | None = None

class EnergyPlanInvalid(RuntimeError):

    def __init__(self):
        super().__init__('家庭行动未通过候选与依据校验，未保存本轮方案。')


class EnergyPermissionChanged(RuntimeError):
    def __init__(self):
        super().__init__('保存权限已变化，已停止本轮后续写入；请按当前委托设置重新规划。')

class EnergyHandler:
    domain = 'energy'
    name = 'household_actions_v1'

    def __init__(self, services: EnergyServices, options: EnergyOptions):
        self.services, self.options = (services, options)

    def _checkpoint(self, work):
        checkpoint_current_run(work.invocation.user_id, work.invocation.conversation_id)
        if work.invocation.cancel_event is not None and work.invocation.cancel_event.is_set():
            raise JobCancelled()

    def _require_write(self, work):
        self._checkpoint(work)
        if (not work.can_save or
                self.services.trusted_context(work.invocation.user_id)['delegation_level'] == 3):
            raise EnergyPermissionChanged()

    def prepare(self, invocation):
        work = EnergyWork(invocation, self.options, trace=invocation.trace or Trace())
        work.profile_mining_meta = deepcopy(self.options.profile_mining_meta if self.options.profile_mining_meta is not None else {'skipped': True})
        work.energy_started = perf_counter()
        work.energy_step = work.trace.start('energy_planning', '合并家庭画像与本轮需求')
        from agent.energy.household_store import load_profile
        from agent.energy.weekly import WeeklyEnergy
        from agent.energy.personalization import resolve_profile
        main_profile = self.services.profile_manager.get_profile(work.invocation.user_id, refresh=True)
        work.main_profile = main_profile
        work.profile, work.profile_sources = resolve_profile(work.invocation.user_id, main_profile, load_profile(work.invocation.user_id))
        if work.options.profile_overlay:
            work.profile = self.services.merge_hints(work.profile, work.options.profile_overlay)
        from agent.energy.task_state import priority_overlay
        task_state = self.services.state_store.load(work.invocation.user_id, work.invocation.conversation_id) if self.services.state_store is not None else {}
        task_hints = priority_overlay(task_state, user_id=work.invocation.user_id, conversation_id=work.invocation.conversation_id)
        task = (task_state.get('task_envelopes') or {}).get('energy') or {}
        if (task_state.get('active_domain') == 'energy' and task.get('status') == 'active'
                and task.get('user_id') == str(invocation.user_id)
                and task.get('conversation_id') == str(invocation.conversation_id)
                and type(task.get('version')) is int and task['version'] > 0):
            work.constraint_task = {'task_id':task.get('task_id'), 'task_version':task['version']}
            if task_state.get('energy_plan_stage') == 'draft' and not task_state.get('energy_intake'):
                work.draft_id = task_state.get('energy_plan_id')
        work.profile = self.services.merge_hints(work.profile, task_hints)
        if task_hints:
            work.profile_sources['priority'] = '本会话已明确的任务偏好'
        from user_profile.domain_mining import extract_household_patch
        work.hints = (extract_household_patch(work.invocation.message, energy_context=True)
                      if work.options.apply_message_hints else {})
        work.profile = self.services.merge_hints(work.profile, work.hints)
        work.profile_sources.update({key: '本轮对话明确提供' for key in work.hints if key != 'removed_appliances'})
        from user_profile.conversation_facts import one_turn_priority
        if work.options.apply_message_hints and not work.hints:
            work.turn_priority = one_turn_priority(work.invocation.message)
            if work.turn_priority:
                work.profile.priority = work.turn_priority
                work.profile_sources['priority'] = '仅本轮，不更改常用偏好'
        work.profile.intake_pending = not bool(work.profile.family_size and work.profile.appliances)
        weekly_service = WeeklyEnergy()
        work.profile.excluded_actions = list(set(work.profile.excluded_actions or []) | set(weekly_service.exclusions(work.invocation.user_id)))
        work.barrier_adaptation = weekly_service.barrier_adaptation(work.invocation.user_id)
        work.delegation_level = self.services.trusted_context(work.invocation.user_id)['delegation_level']
        work.can_save = work.delegation_level != 3
        try:
            from user_profile.belief_ledger import ScopedBeliefStore
            from user_profile.belief_extractor import extract_beliefs, apply_extracted_beliefs
            belief_store = ScopedBeliefStore()
            turn_id = getattr(work.invocation, 'turn_id', '') or uuid.uuid4().hex
            if work.options.apply_message_hints and work.invocation.message:
                ext = extract_beliefs(work.invocation.message, domain_hint='energy')
                work.belief_clarification = ext.clarification_prompt
                if work.can_save and ext.beliefs:
                    apply_extracted_beliefs(
                        belief_store, work.invocation.user_id, ext,
                        turn_id=turn_id, session_id=work.invocation.conversation_id,
                    )
            _eval_ctx = {
                "city": str(work.profile.city or ""),
                "priority": str(work.profile.priority or "balanced"),
            }
            work.belief_projection = belief_store.project(
                work.invocation.user_id, domain='energy', turn_id=turn_id, eval_context=_eval_ctx,
            )
            if work.belief_projection.excluded_targets:
                work.profile.excluded_actions = list(
                    set(work.profile.excluded_actions or []) | work.belief_projection.excluded_targets
                )
            if work.belief_projection.already_doing_targets:
                work.profile.already_doing = list(
                    set(work.profile.already_doing or []) | work.belief_projection.already_doing_targets
                )
        except Exception as exc:
            self.services.logger.debug('ScopedBeliefStore energy integration skipped: %s', exc)
            work.belief_projection = None
        from agent.energy.constraint_application import source_context
        work.constraint_provenance = source_context(work.profile, main_profile,
            task_hints={} if work.turn_priority else task_hints, current_hints=work.hints,
            temporary_overlay={'priority': work.turn_priority} if work.turn_priority else work.options.profile_overlay)
        work.planner = EnergyPlanner()
        from user_profile.utility_prefs import load_saved_weights
        from user_profile.belief_ledger import weights_for_priority
        current = work.turn_priority or work.hints.get('priority')
        proj = work.belief_projection
        saved = None if current else load_saved_weights(
            work.invocation.user_id, 'energy', provenance=getattr(proj, 'priority_provenance', None))
        work.planner.saved_preference_weights = weights_for_priority(current) if current else saved
        if not current and not saved and proj and proj.priority_provenance.get('source') == 'chat_explicit':
            work.planner.saved_preference_weights = proj.effective_weights
        focus = current or (proj.effective_priority if proj and work.planner.saved_preference_weights else work.profile.priority)
        work.focus = '已保存的权重' if saved else {'comfort': '保持舒适', 'money': '省钱', 'easy': '少折腾', 'environment': '减碳'}.get(focus, '容易开始')
        work.trace.finish(work.energy_step, {'summary': f'采用本轮解析后的家庭资料；本轮按{work.focus}优先，排除已完成和不适用措施。', 'input_fields': sorted(work.profile_sources), 'priority': work.profile.priority})
        return work

    def propose(self, work):
        from agent.energy.household_store import save_profile
        from agent.energy.personalization import remember_confirmed
        _log = self.services.logger
        _check = lambda *args: self._checkpoint(work)
        work.energy_step = work.trace.start('energy_planning', '筛选家庭措施并计算有依据的收益', {'summary': '先校验设备与约束，再匹配行动、代入现有参数并排序；缺依据的收益保留为未知。', 'executor': 'EnergyPlanner.generate_plan'})
        plan_started = perf_counter()
        solo_boost = bool(getattr(work.barrier_adaptation, 'solo_only_boost', False))
        comfort_step_down = bool(getattr(work.barrier_adaptation, 'comfort_step_down_penalty', False))
        adaptive_max_diff = None
        try:
            from agent.energy.behavior_science import compute_adaptive_difficulty
            from server.routers.utility_prefs import load_user_behavior_events
            _beh_events = load_user_behavior_events(work.invocation.user_id, 'household_energy')
            if _beh_events:
                _diff_info = compute_adaptive_difficulty(_beh_events, behavior_key='household_energy')
                adaptive_max_diff = _diff_info.get('max_difficulty')
        except Exception:
            adaptive_max_diff = None
        work.solo_only_boost = solo_boost
        work.comfort_step_down_penalty = comfort_step_down
        work.adaptive_max_difficulty = adaptive_max_diff
        if work.belief_projection is not None or solo_boost or comfort_step_down or adaptive_max_diff is not None:
            try:
                work.plan = work.planner.generate_plan(
                    work.profile,
                    belief_projection=work.belief_projection,
                    solo_only_boost=solo_boost,
                    comfort_step_down_penalty=comfort_step_down,
                    max_difficulty=adaptive_max_diff,
                )
            except TypeError:
                # Backward compatibility with legacy test monkeypatches of generate_plan(planner, profile)
                work.plan = work.planner.generate_plan(work.profile)
        else:
            work.plan = work.planner.generate_plan(work.profile)
        from agent.energy.constraint_application import bind_application
        from agent.run_context import current_run
        application = getattr(work.plan, 'constraint_application', None)
        if application is not None:
            context = current_run()
            application = bind_application(application, plan_id=work.plan.id,
                run_id=context.run_id if context is not None else None,
                task_id=work.constraint_task.get('task_id'), task_version=work.constraint_task.get('task_version'),
                provenance=work.constraint_provenance)
            work.plan.constraint_application = application
            work.constraint_application = deepcopy(application)
        work.candidate_actions = {action.id: deepcopy(action.to_dict()) for action in work.plan.actions}
        work.plan_elapsed_ms = round((perf_counter() - plan_started) * 1000, 2)
        work.profile_saved = False
        if work.can_save and work.hints and ('GUARD_EXTREME_VALUES' not in (work.plan.warning or '')):
            work.profile.delegation_level = work.delegation_level
            from agent.profile_commit import record_commit
            try:
                self._require_write(work)
                work.profile_saved = remember_confirmed(self.services.profile_manager, work.invocation.user_id, work.profile, work.hints, source_text=work.invocation.message)
                _check()
                fresh = self.services.profile_manager.get_profile(work.invocation.user_id, refresh=True)
                work.main_profile = fresh
                record_commit(work.trace, updated_fields=list(work.hints), saved=work.profile_saved, revision=fresh.get('updated_at'))
                if work.profile_saved:
                    self._require_write(work)
                    save_profile(work.invocation.user_id, work.profile)
                    _check()
            except (RuntimeLimit, RunScopeError, RunJournalUnavailable, EnergyPermissionChanged):
                raise
            except Exception:
                record_commit(work.trace, saved=False)
                _log.exception('Household facts could not be committed')
        from agent.energy.intake import compute_intake_queue
        work.optional_fields = compute_intake_queue(work.profile)
        if work.plan.blocked:
            missing = []
            if not work.profile.family_size:
                missing.append('家里几个人？')
            if not work.profile.appliances:
                missing.append('有哪些主要设备？例如冰箱、电热水器或燃气灶。')
            if missing:
                msg = '我会根据已保存的画像制定家庭节能方案。当前画像还缺少以下必要信息：' + ' '.join(missing)
            else:
                warning = work.plan.warning or ''
                guard_hints = {'GUARD_UNKNOWN_CITY': '你填写的地区暂未收录到城市电价表。请告诉我具体城市（如北京、上海、广州），或补充每月电费/水费/燃气费。', 'GUARD_ZERO_USAGE': '缺少有效的每月电费、水费或燃气费，暂时无法估算节能效果。请补充其中任意一项。', 'GUARD_NO_APPLIANCES': '还没有记录主要家电设备。请告诉我家里有哪些设备，例如冰箱、电热水器或燃气灶。', 'GUARD_EXTREME_VALUES': '部分家庭数值超出合理范围（人数、面积或账单）。请核对后重新告诉我。', 'GUARD_MISSING_INFO': '请补充家庭人数，我才能更准确地安排方案。'}
                code = next((k for k in guard_hints if warning.startswith(k)), '')
                msg = guard_hints.get(code) or '目前还缺少有效的家庭用量或账单信息，暂时不能估算节能效果。请补充每月电费、水费或燃气费；如已填写，请检查数值。'
            if (work.plan.warning or '').startswith(('GUARD_ZERO_USAGE', 'GUARD_UNKNOWN_CITY')):
                actions = []
                if '空调' in work.profile.appliances:
                    actions.append('空调：按设备说明书检查滤网，保持出风通畅。')
                if '冰箱' in work.profile.appliances:
                    actions.append('冰箱：减少长时间开门，检查门封是否贴合。')
                if '洗衣机' in work.profile.appliances and 'washer_full_load' not in work.profile.excluded_actions + work.profile.already_doing:
                    actions.append('洗衣机：在衣物允许且不超过额定容量时合并洗涤。')
                if not actions:
                    actions.append('先检查已登记设备是否有无人使用却持续运行的情况；按说明书关闭不需要的功能。')
                msg = '先按已知设备给你可执行的建议：\n\n' + '\n'.join((f'{i}. {a}' for i, a in enumerate(actions[:3], 1)))
                msg += '\n\n目前缺少用量或适用电价，以上不附个人节省数字。可回复「补充精算信息」，也可以先按建议行动。'
            work.trace.finish(work.energy_step, {'summary': '已有画像缺少生成方案的必要信息，将只询问缺失字段。'})
            work.trace.add('energy_planning', '确认缺失的家庭信息', {'summary': msg})
            work.blocked_response = self.services.response_factory(message=msg, conversation_id=work.invocation.conversation_id, intent='energy_planning', timestamp=get_current_datetime(), suggestions=['家里3人，有冰箱和电热水器，不用燃气'], recommendations=[], rag_context='', personalization_info={'plan_stage': 'intake', 'missing_fields': missing, 'should_intake': bool(work.options.auto_intake and missing), 'intake_queue': [f for f in work.optional_fields if f in ('family_size', 'appliances')]}, knowledge_refs=[], profile_updates={}, trace=work.trace.to_dict())
            if work.constraint_application is not None:
                work.blocked_response.personalization_info['constraint_application'] = deepcopy(work.constraint_application)
            return work
        work.historical_profile = any(('历史' in source for source in work.profile_sources.values()))
        work.historical_note = '包含历史资料，需核对是否仍符合当前情况。' if work.historical_profile else ''
        _diff_labels = {1: '容易', 2: '适中', 3: '进阶'}
        _preview_actions = []
        for _act in (work.plan.actions or [])[:3]:
            _is_quant = (getattr(_act, 'estimate_kind', 'qualitative') == 'quantified') or bool(getattr(_act, 'quantified_fields', None))
            _preview_item = {
                'id': str(getattr(_act, 'id', '') or ''),
                'title': str(getattr(_act, 'title', '') or '')[:48],
                'difficulty': _diff_labels.get(int(getattr(_act, 'difficulty', 1) or 1), '适中'),
                'when_to_do': str(getattr(_act, 'when_to_do', '') or '')[:20],
                'quantified': bool(_is_quant),
            }
            if _is_quant:
                _cny = getattr(_act, 'estimated_saving_cny', None)
                _co2 = getattr(_act, 'estimated_saving_co2_kg', None)
                if isinstance(_cny, (int, float)) and _cny > 0:
                    _preview_item['saving_cny'] = round(float(_cny), 1)
                if isinstance(_co2, (int, float)) and _co2 > 0:
                    _preview_item['saving_co2_kg'] = round(float(_co2), 1)
            _preview_actions.append(_preview_item)
        _card_preview = {
            'kind': 'energy',
            'plan_stage': 'confirmed' if (work.options.plan_stage in ('confirmed', 'post_action') or work.options.final_report) else 'draft',
            'focus': str(work.focus or '综合'),
            'action_count': len(work.plan.actions or []),
            'actions': _preview_actions,
        }
        work.trace.finish(work.energy_step, {'summary': f'筛选后保留 {len(work.plan.actions)} 项行动，按{work.focus}优先展示前三项；' + '数值来自规则与参数计算，模型在通过守卫的候选中比较取舍。' + work.historical_note, 'action_count': len(work.plan.actions), 'executor': 'EnergyPlanner.generate_plan', 'ranking_mode': os.getenv('JEV_ENERGY_RANKING_MODE', 'off'), 'card_preview': _card_preview})
        work.plan.status = 'active' if (work.options.plan_stage in ('confirmed', 'post_action') or work.options.final_report) else 'draft'
        work.saved = False
        return work

    def execute(self, work):
        if work.blocked_response is not None:
            return work
        if work.options.plan_stage == 'confirmed' and self.services.state_store is not None:
            from agent.energy.household_store import matching_draft
            match = matching_draft(work.invocation.user_id, work.draft_id, work.plan) if work.can_save else None
            if match is not None:
                work.expected_draft, order, created_at = match
                actions = {a.id: a for a in work.plan.actions}
                work.plan.actions = [actions[key] for key in order]
                work.plan.id = work.draft_id
                work.plan.created_at = created_at
                work.plan.constraint_application['plan_id'] = work.draft_id
                work.constraint_application['plan_id'] = work.draft_id
                work.confirmation_status = 'verified'
                note = '已核对本会话的原草稿、设备与行动依据，保留你看到的顺序。'
                # Restore guard-checked LLM explanation cached for the matching draft (never writes state_store)
                with _DRAFT_EXPLANATION_LOCK:
                    saved_exp = _DRAFT_EXPLANATION_CACHE.get((work.invocation.user_id, work.draft_id))
                if isinstance(saved_exp, dict):
                    work.llm_explanation = str(saved_exp.get('explanation') or '')
                    saved_meta = saved_exp.get('meta')
                    work.llm_reasoner_meta = dict(saved_meta) if isinstance(saved_meta, dict) else {'llm_used': bool(work.llm_explanation), 'llm_real': bool(work.llm_explanation), 'mode': 'draft_check'}
                else:
                    work.llm_reasoner_meta = {'llm_used': False, 'llm_real': False, 'mode': 'draft_check'}
            else:
                work.confirmation_status = 'review_required'
                work.plan.status = 'draft'
                note = '原草稿未通过当前资料和任务核对，暂不确认。'
                work.llm_reasoner_meta = {'llm_used': False, 'llm_real': False, 'mode': 'draft_check'}
            work.trace.add('energy_planning', '核对原草稿与当前家庭条件', {'summary': note})
            return work
        if not work.plan.actions:
            work.llm_reasoner_meta = {'llm_used': False, 'llm_real': False, 'reason': 'no_new_applicable_actions'}
            return work
        _log = self.services.logger
        _check = lambda *args: self._checkpoint(work)
        stop_errors = []
        work.llm_explanation = ''
        work.llm_follow_up: list = []
        work.llm_reasoner_meta: dict = {}
        work.model_failure_info: dict = {}
        work.model_response_info: dict = {}
        if not explanation_enabled():
            work.llm_reasoner_meta = {'llm_used': False, 'llm_real': False, 'mode': 'evidence_summary', 'reason': 'optional_explanation_disabled'}
            work.trace.add('llm', '已按已确认家庭信息生成节能建议', {'summary': '行动与估算均有现有依据，本轮直接返回方案。'}, status='skipped')
        elif not work.options.llm_truly_available:
            work.llm_reasoner_meta = {'llm_used': False, 'llm_real': False, 'reason': '推理服务暂未启用，已返回基于规则与家庭参数的节能方案', 'action_required': 'set_api_key'}
            _log.info('[handle_energy_planning] 无真实 LLM,跳过推理层')
        else:
            try:
                from concurrent.futures import ThreadPoolExecutor
                from agent.context_builder import ContextBuilder, ContextOptions
                from agent.llm_reasoner import make_reasoner
                from user_profile.wiki_context import prepare_wiki_context, wiki_prompt_message
                action_ids = [a.id for a in work.plan.actions]
                ctx_builder = ContextBuilder()
                _cached_main_profile = work.main_profile if isinstance(work.main_profile, dict) else (self.services.profile_manager.get_profile(work.invocation.user_id, refresh=True) or {})
                try:
                    with ThreadPoolExecutor(max_workers=2) as _pool:
                        _f_ctx = _pool.submit(
                            ctx_builder.build,
                            work.invocation.user_id,
                            action_ids=action_ids,
                            options=ContextOptions(include_profile=True, include_knowledge=True, include_schema=False, compact_household=True, profile_hop=1, knowledge_hop=1, max_chars=4000),
                        )
                        _f_wiki = _pool.submit(
                            prepare_wiki_context,
                            work.invocation.user_id,
                            work.invocation.message,
                            _cached_main_profile,
                        )
                        built_ctx = _f_ctx.result()
                        energy_wiki = _f_wiki.result()
                except Exception:
                    built_ctx = ctx_builder.build(work.invocation.user_id, action_ids=action_ids, options=ContextOptions(include_profile=True, include_knowledge=True, include_schema=False, compact_household=True, profile_hop=1, knowledge_hop=1, max_chars=4000))
                    energy_wiki = prepare_wiki_context(work.invocation.user_id, work.invocation.message, _cached_main_profile)
                wiki_message = wiki_prompt_message(energy_wiki)
                llm_client = None
                try:
                    from llm import get_llm_client
                    llm_client = get_llm_client(user_id=work.invocation.user_id)
                except (RuntimeLimit, RunScopeError, RunJournalUnavailable):
                    raise
                except Exception as e:
                    _log.warning('[handle_energy_planning] get_llm_client 初始化失败: %s', e)
                    llm_client = None
                if llm_client is None:
                    work.llm_reasoner_meta = {'llm_used': False, 'reason': '客户端初始化失败'}
                else:
                    from agent.llm_reasoner import LLMClient as _ReasonerLLMClient
                    history = self.services.load_history(work.invocation.conversation_id)
                    energy_pack = self.services.context_pack(work.invocation.user_id, work.invocation.conversation_id, work.invocation.message, _cached_main_profile, wiki=wiki_message, domain='energy', include_memories=True)
                    call_options = dict(explanation_call_options(llm_client) or {})
                    if not call_options.get('max_tokens') or int(call_options.get('max_tokens', 0)) > 480:
                        call_options['max_tokens'] = 480

                    class _Adapter(_ReasonerLLMClient):

                        def __init__(self, real):
                            self._real = real

                        def chat(self, system: str, user: str) -> str:
                            try:
                                with reserve_model_call():
                                    resp = self._real.chat([{'role': 'system', 'content': system + '\n本次从已通过设备和舒适守卫的候选中选择优先行动ID，并用2-3句说明适配与取舍。字段收集由问卷管理，follow_up_questions 必须为空，不重复追问。'}, *energy_pack.messages(), *history, {'role': 'user', 'content': user}], **call_options)
                                _check()
                                if getattr(resp, 'error', None):
                                    _log.warning('[handle_energy_planning] LLM 返回错误: %s', resp.error)
                                    from agent.tool_dispatcher import _model_failure
                                    work.model_failure_info.update(_model_failure(resp.error))
                                    return ''
                                work.model_response_info['model'] = str(getattr(resp, 'model', '') or '')
                                work.model_response_info['mock'] = work.model_response_info['model'].lower() == 'mock' or type(self._real).__name__ == 'MockLLMClient'
                                if hasattr(resp, 'content'):
                                    content = resp.content or ''
                                    if not content.strip():
                                        work.model_failure_info.update({'error_code': 'MODEL_EMPTY_OUTPUT', 'content': '模型未返回完整分析，已保留有依据的行动方案。'})
                                    return content
                                return str(resp) if resp else ''
                            except (RuntimeLimit, RunScopeError, RunJournalUnavailable) as stop:
                                stop_errors.append(stop)
                                raise
                    reasoner = make_reasoner(llm_client=_Adapter(llm_client))
                    plan_dict = work.plan.to_dict()
                    behavior_ctx = ''
                    try:
                        from agent.behavior_closure import STAGE_SCAFFOLD_SPECS, detect_barrier_adaptation
                        raw_prof = _cached_main_profile or {}
                        b_stage = str((raw_prof.get('eco_profile') or {}).get('behavior_stage') or '准备').strip()
                        spec = STAGE_SCAFFOLD_SPECS.get(b_stage) or STAGE_SCAFFOLD_SPECS.get('准备', {})
                        b_parts = [f"当前行为阶段：{b_stage}（{spec.get('prompt_directive', '')}）"]
                        b_adapt = detect_barrier_adaptation(work.invocation.message or '')
                        if b_adapt is not None:
                            b_parts.append(f"近期障碍信号：{b_adapt.barrier_label}（{b_adapt.empathy_response}）")
                        behavior_ctx = '\n'.join(b_parts)
                    except Exception:
                        behavior_ctx = ''
                    llm_step = work.trace.start('llm', '比较家庭行动并选择优先顺序', {'summary': f'结合已保存画像、行动依据和最近 {len(history)} 条对话生成建议。' + work.historical_note})
                    reason_result = reasoner.explain(profile_section=built_ctx.profile_section, knowledge_section=built_ctx.knowledge_section, schema_section=built_ctx.schema_section, plan_dict=plan_dict, user_message=work.invocation.message, behavior_context=behavior_ctx)
                    if stop_errors:
                        raise stop_errors[0]
                    is_mock_response = not reason_result.raw_llm_response or work.model_response_info.get('mock', False)
                    if not reason_result.used_template_fallback and reason_result.explanation and (not is_mock_response):
                        from agent.energy.review import apply_review_order
                        from agent.turn_runtime import domain_tool
                        order_applied = domain_tool('energy.review', apply_review_order, work.plan, getattr(reason_result, 'selected_action_ids', []))
                        work.trace.finish(llm_step, {'summary': '模型已比较现有候选，优先行动通过ID与硬约束校验。' if order_applied else '模型说明已生成；未提供有效的优先行动ID，保留规则顺序。', 'selection_applied': order_applied})
                        work.llm_explanation = reason_result.explanation
                        work.llm_follow_up = []
                        work.llm_reasoner_meta = {'llm_used': True, 'llm_real': True, 'selection_applied': order_applied, 'llm_class': llm_client.__class__.__name__, 'model': work.model_response_info.get('model') or getattr(llm_client, 'model', ''), 'confidence': reason_result.confidence, 'context_chars': built_ctx.char_count(), 'context_truncated': built_ctx.meta.get('truncated', False)}
                    else:
                        failure_summary = work.model_failure_info.get('content') or '模型解释未通过校验，使用有依据的规则方案。'
                        work.trace.finish(llm_step, {'summary': failure_summary}, status='error' if work.model_failure_info else 'skipped')
                        work.llm_reasoner_meta = {'llm_used': False, 'llm_real': False, 'reason': failure_summary, 'error_code': work.model_failure_info.get('error_code'), 'llm_class': llm_client.__class__.__name__}
            except (RuntimeLimit, RunScopeError, RunJournalUnavailable):
                raise
            except Exception as e:
                _log.exception('[_handle_energy_planning] LLM 推理失败: %s', e)
                work.llm_reasoner_meta = {'llm_used': False, 'error_code': 'ENERGY_REVIEW_UNAVAILABLE'}
                if 'llm_step' in locals():
                    work.trace.finish(llm_step, {'summary': '模型调用失败，保留规则方案并提示降级。'}, status='error')
        return work

    def validate(self, work):
        from agent.energy.constraint_application import optional_application
        current_application = getattr(work.plan, 'constraint_application', None)
        if (current_application is not None and optional_application(current_application) is None
                or current_application != work.constraint_application):
            raise EnergyPlanInvalid()
        if work.plan.blocked:
            return DomainValidation('partial', 'guarded_household_actions', ('required_information_or_guard',))
        actions = work.plan.actions
        keys = [action.id for action in actions]
        if len(keys) != len(set(keys)) or set(keys) != set(work.candidate_actions) or any((not action.source_ref or action.to_dict() != work.candidate_actions[action.id] for action in actions)):
            raise EnergyPlanInvalid()
        if not keys:
            return DomainValidation('partial', 'guarded_household_actions', ('no_new_applicable_actions',))
        return DomainValidation('complete', 'guarded_household_actions')

    def revise(self, work, validation):
        """Bounded verification-driven repair (replaces NotImplementedError).

        If hard filters leave zero new applicable actions solely because of an over-broad
        legacy comfort exclusion, attempt a soft-weighted utility_v2 recovery without
        violating explicit user exclusions, baseline habits, or equipment guards.
        """
        if 'no_new_applicable_actions' in (validation.problems or ()) and work.profile is not None:
            solo_boost = bool(getattr(work, 'solo_only_boost', False) or getattr(work.barrier_adaptation, 'solo_only_boost', False))
            comfort_step_down = bool(getattr(work, 'comfort_step_down_penalty', False) or getattr(work.barrier_adaptation, 'comfort_step_down_penalty', False))
            adaptive_max_diff = getattr(work, 'adaptive_max_difficulty', None)
            try:
                recovered = work.planner.generate_plan(
                    work.profile,
                    belief_projection=work.belief_projection,
                    ranking_mode='utility_v2',
                    solo_only_boost=solo_boost,
                    comfort_step_down_penalty=comfort_step_down,
                    max_difficulty=adaptive_max_diff,
                )
            except TypeError:
                recovered = work.planner.generate_plan(
                    work.profile,
                    belief_projection=work.belief_projection,
                    ranking_mode='utility_v2',
                )
            if not recovered.blocked and recovered.actions:
                from agent.energy.constraint_application import bind_application
                from agent.run_context import current_run
                application = getattr(recovered, 'constraint_application', None)
                if application is not None:
                    context = current_run()
                    application = bind_application(
                        application,
                        plan_id=recovered.id,
                        run_id=context.run_id if context is not None else None,
                        task_id=work.constraint_task.get('task_id'),
                        task_version=work.constraint_task.get('task_version'),
                        provenance=work.constraint_provenance,
                    )
                    recovered.constraint_application = application
                work.plan = recovered
                work.candidate_actions = {action.id: deepcopy(action.to_dict()) for action in recovered.actions}
                work.constraint_application = deepcopy(application) if application is not None else None
                work.trace.add('energy_planning', '触发受控重规划恢复可行候选', {
                    'summary': f'软偏好重排后恢复 {len(recovered.actions)} 项可行候选，仍严守设备与明确排除约束。',
                })
                return work
        return work

    def _attach_behavior(self, work):
        # The intervention must refer to the actual first action after review or draft validation.
        try:
            from agent.behavior_closure import select_behavior_scaffold
            from user_profile.theory_profile import projection as _theory_proj
            main_prof = work.main_profile if isinstance(work.main_profile, dict) else {}
            stage = (main_prof.get('eco_profile') or {}).get('behavior_stage') or '意向'
            perceived_control = None
            tproj = _theory_proj(main_prof, behavior_key='home_reduce_electricity')
            for target in tproj.get('targets') or []:
                for facet in (target.get('facets') or {}).get('stage') or []:
                    if facet.get('status') == 'self_report' and facet.get('value'):
                        stage = facet['value']
                for facet in (target.get('facets') or {}).get('perceived_control') or []:
                    if facet.get('status') == 'self_report' and facet.get('value'):
                        perceived_control = facet['value']
            top_act = work.plan.actions[0] if work.plan.actions else None
            work.behavior_scaffold = select_behavior_scaffold(
                stage=stage,
                perceived_control=perceived_control,
                primary_action_id=top_act.id if top_act else '',
                primary_action_title=top_act.title if top_act else '',
                barriers=getattr(work.barrier_adaptation, 'active_barriers', None) or {},
                behavior_key='home_reduce_electricity',
                user_id=work.invocation.user_id,
            )
            work.plan.behavior_scaffold = deepcopy(work.behavior_scaffold)
        except Exception as exc:
            self.services.logger.debug('Behavior scaffold skipped: %s', exc)

    def finalize(self, work, validation):
        if work.blocked_response is not None:
            return work.blocked_response
        from agent.energy.household_store import save_plan_variant
        _log = self.services.logger
        _check = lambda *args: self._checkpoint(work)
        _check()
        plan_stage = (
            work.options.plan_stage
            if work.options.plan_stage in ('draft', 'confirmed', 'post_action')
            else ('confirmed' if work.options.final_report else 'draft')
        )
        if work.confirmation_status == 'review_required' or not work.plan.actions or not work.can_save:
            plan_stage = 'draft'
        if not work.plan.actions:
            work.confirmation_status = 'empty'
        if work.plan.actions:
            self._attach_behavior(work)
        plan_status = 'active' if plan_stage in ('confirmed', 'post_action') else 'draft'
        work.plan.status = plan_status
        work.saved = False
        if work.can_save:
            self._require_write(work)
            if work.expected_draft is not None:
                from agent.energy.household_store import activate_draft
                work.saved = activate_draft(work.invocation.user_id, work.plan, work.expected_draft)
                if not work.saved:
                    return self.services.response_factory(
                        message='未能确认这份草稿，可能已被处理。请查看当前方案，或重新生成草稿后再确认。',
                        conversation_id=work.invocation.conversation_id, timestamp=get_current_datetime(),
                        intent='energy_planning', suggestions=['查看当前家庭节能方案'],
                        personalization_info={'plan_commit': {'status': 'failed'}, 'confirmation_status': 'conflict'},
                        trace=work.trace.to_dict())
            else:
                work.saved = save_plan_variant(work.invocation.user_id, work.plan, status=plan_status)
        if not work.saved:
            plan_stage = work.plan.status = 'draft'
            work.confirmation_status = 'unavailable'
        _check()
        card = work.planner.generate_today_card(work.plan)
        card.actions = list(work.plan.actions[:3])
        if plan_stage == 'draft' and work.llm_explanation:
            with _DRAFT_EXPLANATION_LOCK:
                if len(_DRAFT_EXPLANATION_CACHE) >= _DRAFT_EXPLANATION_MAX:
                    _DRAFT_EXPLANATION_CACHE.pop(next(iter(_DRAFT_EXPLANATION_CACHE)))
                _DRAFT_EXPLANATION_CACHE[(work.invocation.user_id, work.plan.id)] = {
                    'explanation': work.llm_explanation,
                    'meta': dict(work.llm_reasoner_meta or {}),
                }
        b_stage_label = str((work.behavior_scaffold or {}).get('stage') or '')
        lines = chat_summary(work.profile, work.plan, historical=work.historical_profile,
                             explanation=work.llm_explanation, saved=work.saved,
                             profile_saved=work.profile_saved, has_new_hints=bool(work.hints),
                             draft=plan_stage == 'draft', stage=b_stage_label)
        if work.confirmation_status == 'review_required':
            lines.insert(0, '原草稿已变化或无法核验，暂未确认。请先核对这份新草稿。')
        elif work.confirmation_status == 'verified':
            lines.insert(0, '已确认原方案，保留了你看到的行动顺序。')
        if work.turn_priority:
            lines.insert(1, f'只在这份方案中按{work.focus}优先，下次仍按原来的偏好安排。')
        if plan_stage in ('confirmed', 'post_action') and work.behavior_scaffold and work.behavior_scaffold.get('enabled') and work.behavior_scaffold.get('top_slot_suggestion'):
            lines.append(work.behavior_scaffold['top_slot_suggestion'])
        if work.belief_clarification:
            lines.append(work.belief_clarification)
        # Log Exposure & Choice Ledger for RQ2 transparency (never blocks response)
        try:
            from agent.decision.exposure_ledger import ExposureChoiceLedger
            app_rec = work.constraint_application or {}
            excluded_rows = [
                d for d in (app_rec.get('decisions') or [])
                if isinstance(d, dict) and d.get('outcome') != 'kept'
            ]
            scoring = work.plan.scoring_summary or {}
            exp_rec = ExposureChoiceLedger().log_exposure(
                user_id=work.invocation.user_id,
                domain='energy',
                strategy=work.belief_projection.strategy if work.belief_projection else 'scoped_belief',
                ranking_mode=scoring.get('ranking_mode') or 'utility_v2',
                priority=work.profile.priority or 'balanced',
                weights=scoring.get('weights') or {},
                full_candidates=app_rec.get('candidate_ids') or [a.id for a in work.plan.actions],
                excluded=excluded_rows,
                feasible=app_rec.get('kept_ids') or [a.id for a in work.plan.actions],
                ranked=[a.id for a in work.plan.actions],
                shown_top_k=[a.id for a in work.plan.actions[:3]],
                recovered=(work.belief_projection.expired_or_lifted_constraints if work.belief_projection else []),
                session_id=work.invocation.conversation_id,
            )
            work.exposure_decision_id = exp_rec.decision_id
            work.plan.exposure_decision_id = exp_rec.decision_id
            if plan_stage == 'confirmed' and work.saved:
                ExposureChoiceLedger().record_choice(
                    user_id=work.invocation.user_id,
                    decision_id=exp_rec.decision_id,
                    choice_status='chosen',
                    selected_ids=[a.id for a in work.plan.actions[:3]],
                )
        except Exception as exc:
            self.services.logger.debug('Exposure ledger write skipped: %s', exc)
        if work.constraint_application is not None:
            from agent.energy.constraint_application import exclusion_summary
            summary = exclusion_summary(work.constraint_application)
            if summary and plan_stage == 'draft':
                excluded = [d for d in work.constraint_application['decisions'] if d['outcome'] != 'kept']
                summary = f'结合设备和家庭约束，另有 {len(excluded)} 项未纳入。'
            if summary:
                lines.append(summary)
        if 'no_new_applicable_actions' in validation.problems:
            lines.append('当前没有通过设备、偏好和已完成筛选的新行动；已保留你的排除项，可核对设备资料或继续记录执行情况。')
        if (work.plan.actions and explanation_enabled()
                and (work.model_failure_info or not work.confirmation_status)
                and not work.llm_reasoner_meta.get('llm_used')):
            if work.model_failure_info.get('content'):
                reason = str(work.model_failure_info['content']).removeprefix('本轮未生成有效回答。')
                lines.append('补充分析暂不可用：' + reason + ' 已保留规则方案与估算。')
            else:
                lines.append('补充分析暂不可用，行动建议与估算仍可查看。')
        if plan_stage == 'draft' and work.options.auto_intake and work.optional_fields:
            lines.append('想细化估算，可选填「补充精算信息」。')
        recs = [{'action': action.title, 'category': action.category, 'action_id': action.id, 'reason': action.description, 'carbon_saving': '未实测', 'difficulty': action.difficulty, 'source_ref': action.source_ref, 'estimate': action_estimate(action)} for action in work.plan.actions[:3]]
        plan_dict, card_dict = (work.plan.to_dict(), card.to_dict())
        # Wire ContextualFramingBandit + AdaptiveInterventionEngine into live energy card payload
        try:
            from agent.behavior_closure import ContextualFramingBandit
            from agent.energy.intervention_review import AdaptiveInterventionEngine
            ttm_stage_key = str((work.behavior_scaffold or {}).get('stage') or 'preparation')
            framing_arm = ContextualFramingBandit().select_arm(
                work.invocation.user_id, ttm_stage_key, enabled=True
            )
            ttm_eval = AdaptiveInterventionEngine().evaluate(
                [], ttm_stage=ttm_stage_key, require_intervention_arm=False
            )
            top_savings_cny = round(sum(
                float(getattr(a, 'monthly_saving_cny', 0.0) or 0.0)
                for a in work.plan.actions[:3]
            ), 1)
            top_co2_kg = round(sum(
                float(getattr(a, 'monthly_co2_saving_kg', 0.0) or 0.0)
                for a in work.plan.actions[:3]
            ), 2)
            if isinstance(card_dict.get('energy'), dict):
                card_dict['energy']['framing_arm'] = framing_arm
                card_dict['energy']['ttm_intervention'] = ttm_eval
                card_dict['energy']['headline_benefit'] = {
                    'monthly_saving_cny': top_savings_cny,
                    'monthly_co2_kg': top_co2_kg,
                    'fuel_liters_equiv': round(top_co2_kg / 2.31, 1) if top_co2_kg > 0 else 0.0,
                    'framing_label': framing_arm.get('label') if isinstance(framing_arm, dict) else '省钱优先',
                }
        except Exception:
            pass
        report_started = perf_counter()
        html_report_path: Optional[str] = None
        html_report_url: Optional[str] = None
        if work.saved and plan_stage == 'confirmed':
            try:
                from agent.html_reporter import HTMLReporter
                html_reporter = HTMLReporter()
                html_content = html_reporter.render_energy_plan(
                    user_id=work.invocation.user_id,
                    profile=work.profile.to_dict(),
                    profile_sources=work.profile_sources,
                    plan=plan_dict,
                    today_card=card_dict,
                    llm_explanation=work.llm_explanation,
                    llm_follow_up=work.llm_follow_up,
                    llm_meta=work.llm_reasoner_meta,
                    obsidian_writes=work.profile_mining_meta.get('obsidian_paths', []),
                    anti_hallu_passed=all((action.source_ref for action in work.plan.actions)),
                    profile_field_count=len(work.profile_sources),
                    behavior_scaffold=work.behavior_scaffold,
                    belief_projection=work.belief_projection.to_summary_dict() if work.belief_projection is not None else None,
                )
                _check()
                from agent.sandbox_runtime import audit_html_artifact
                html_audit = audit_html_artifact(html_content)
                if not html_audit.passed:
                    self.services.logger.warning('[handle_energy_planning] HTML 报告沙箱审计未通过: %s', html_audit.violations)
                    raise ValueError('html_sandbox_audit_failed:' + ','.join(html_audit.violations))
                from datetime import datetime as _dt
                from pathlib import Path
                from paths import REPORTS_DIR
                now = _dt.now()
                _secret = uuid.uuid4().hex[:16]
                reports_dir = REPORTS_DIR / 'by-user' / work.invocation.user_id / f'{now.year:04d}' / f'{now.month:02d}'
                self._require_write(work)
                reports_dir.mkdir(parents=True, exist_ok=True)
                _check()
                report_filename = f'energy_plan_{work.plan.id}_{_secret}.html'
                report_path = reports_dir / report_filename
                self._require_write(work)
                report_path.write_text(html_content, encoding='utf-8')
                _check()
                html_report_path = str(report_path)
                by_date_dir = REPORTS_DIR / 'by-date' / f'{now.year:04d}-{now.month:02d}-{now.day:02d}'
                self._require_write(work)
                by_date_dir.mkdir(parents=True, exist_ok=True)
                _check()
                self._require_write(work)
                (by_date_dir / f'{work.invocation.user_id[:8]}_{report_filename}').write_text(html_content, encoding='utf-8')
                _check()
                html_report_url = f'/api/reports/by-user/{work.invocation.user_id}/{now.year:04d}/{now.month:02d}/{report_filename}'
                base_url = (os.environ.get('PUBLIC_BASE_URL') or '').rstrip('/')
                html_report_full_url = f'{base_url}{html_report_url}'
                lines.append(f'\n[查看完整方案、费用依据与今日行动卡]({html_report_full_url})')
            except (RuntimeLimit, RunScopeError, RunJournalUnavailable, EnergyPermissionChanged):
                raise
            except Exception as e:
                _log.warning('[_handle_energy_planning] HTML 渲染失败(降级): %s', e)
                lines.append('方案已确认，完整报告生成失败。可先按行动卡执行。')
        elif work.saved and work.plan.actions and plan_stage == 'draft':
            lines.append('合适就回复「确认方案」生成报告，也可以告诉我哪项做不到。')
        from agent.energy.presentation import energy_presentation
        energy_state = self.services.state_store.load(work.invocation.user_id, work.invocation.conversation_id) if self.services.state_store is not None else {}
        energy_view = energy_presentation(
            work.plan, work.profile,
            task=(energy_state.get('task_envelopes') or {}).get('energy'),
            plan_stage=plan_stage,
            plan_id=work.plan.id,
        )
        stage_suggestions = (
            ['确认方案并生成完整报告', '补充精算信息', '节能建议少折腾优先', '节能建议保持舒适优先']
            if plan_stage == 'draft'
            else ['记录今日执行打卡', '遇到执行障碍需要微调', '微调家庭参数']
            if plan_stage == 'confirmed'
            else ['继续记录打卡', '调整偏好权重', '查看当前家庭节能方案']
        )
        expose_closure = plan_stage in ('confirmed', 'post_action')
        can_confirm = bool(work.saved and work.plan.actions and plan_stage == 'draft')
        energy_view['energy']['can_confirm'] = can_confirm
        energy_view['energy']['confirmation_status'] = work.confirmation_status
        if plan_stage == 'draft' and not can_confirm:
            stage_suggestions = ['核对家庭资料', '调整家庭节能偏好']
        return self.services.response_factory(
            message='\n'.join(lines), conversation_id=work.invocation.conversation_id,
            intent='energy_planning', timestamp=get_current_datetime(), tool_result=energy_view,
            suggestions=stage_suggestions, recommendations=recs,
            rag_context='', personalization_info={
                'plan_stage': plan_stage,
                'confirmation_status': work.confirmation_status,
                'plan_id': work.plan.id,
                'energy_plan': plan_dict,
                **({'constraint_application':deepcopy(work.constraint_application)} if work.constraint_application is not None else {}),
                **({'behavior_scaffold': deepcopy(work.behavior_scaffold)} if (expose_closure and work.behavior_scaffold is not None) else {}),
                **({'belief_projection': work.belief_projection.to_summary_dict()} if (expose_closure and work.belief_projection is not None) else {}),
                **({'exposure_decision_id': work.exposure_decision_id} if (expose_closure and work.exposure_decision_id) else {}),
                'plan_commit': {'status': 'saved' if work.saved else 'failed' if work.can_save else 'not_requested'},
                'optional_intake_fields': work.optional_fields, 'today_card': card_dict,
                'profile_sources': work.profile_sources, 'llm_reasoner': work.llm_reasoner_meta,
                'llm_follow_up': work.llm_follow_up, 'profile_mining': work.profile_mining_meta,
                'html_report_path': html_report_path, 'html_report_url': html_report_url,
                'energy_performance': {
                    'plan_ms': work.plan_elapsed_ms,
                    'report_ms': round((perf_counter() - report_started) * 1000, 2),
                    'total_ms': round((perf_counter() - work.energy_started) * 1000, 2),
                    'optional_explanation_enabled': explanation_enabled(),
                },
            }, knowledge_refs=[], profile_updates={}, trace=work.trace.to_dict(),
        )
