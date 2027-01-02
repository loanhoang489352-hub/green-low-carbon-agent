"""Point-to-point routing phases; the existing tool owns provider acquisition."""
from copy import deepcopy
from dataclasses import dataclass, field
import json
import math
import re
import uuid
from typing import Any, Callable

from agent.conversation_commit import conversation_writes_deferred
from agent.domain_execution import DomainValidation
from agent.run_context import admit_tool, checkpoint_current_run, current_run, RunScopeError
from agent.run_journal import RunJournalUnavailable
from agent.tool_runtime import RuntimeLimit
from agent.trace import JobCancelled
from utils.helpers import get_current_datetime


_STOPS = (RuntimeLimit, RunScopeError, RunJournalUnavailable)
_FAILURES = {
    'ROUTE_PROVIDER_NOT_CONFIGURED': ('missing_api_key', '真实路线服务尚未配置，请稍后重试。'),
    'ROUTE_PROVIDER_RATE_LIMITED': ('rate_limited', '路线服务达到调用限制，请稍后重试。'),
    'MODE_ROUTE_UNAVAILABLE': ('mode_unavailable', '所选出行方式没有取得可核验的路线。'),
    'PRECISE_LOCATION_REQUIRED': ('location_required', '请授权有效的当前位置，或填写具体出发地点；城市定位不能替代精确起点。'),
    'HOME_ADDRESS_REQUIRED': ('origin_required', '请填写本次使用的家庭出发地点；家的地址不会替换成当前位置。'),
    'INVALID_TRAVEL_REQUEST': ('invalid_request', '请核对文字形式的起终点及出行方式。'),
    'ROUTE_UNAVAILABLE': ('no_route', '本次没有取得可核验的路线，请核对起终点或稍后重试。'),
    'ROUTE_RESULT_INVALID': ('invalid_result', '本次路线观测未通过校验，请重新查询。'),
    'ROUTE_SERVICE_UNAVAILABLE': ('unavailable', '路线服务暂时不可用，请稍后重试。'),
}
from .mode_constraint import MODE_TYPES as _MODE_TYPES


@dataclass(frozen=True)
class RouteServices:
    tool_factory: Callable
    response_factory: Callable
    increment_count: Callable
    save_turn: Callable
    logger: Any


@dataclass(frozen=True)
class RouteOptions:
    city: str | None = None
    location: dict | None = None
    commute_mode: str | None = None


@dataclass
class RouteWork:
    invocation: Any
    request: Any
    arguments: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)
    success: bool = False
    data: dict = field(default_factory=dict)
    error_code: str | None = None
    step: int | None = None
    plan: list[dict] = field(default_factory=list)
    review: dict = field(default_factory=dict)
    belief_projection: Any = None
    behavior_scaffold: dict | None = None
    exposure_decision_id: str | None = None


def _checkpoint(work):
    invocation = work.invocation
    checkpoint_current_run(invocation.user_id, invocation.conversation_id)
    if invocation.cancel_event is not None and invocation.cancel_event.is_set():
        raise JobCancelled()


def _number(value, *, optional=False):
    if optional and value is None:
        return True
    try:
        return (not isinstance(value, bool) and isinstance(value, (int, float))
                and math.isfinite(value) and value >= 0)
    except OverflowError:
        return False


def _valid_observations(data, request):
    if not isinstance(data, dict) or data.get('origin') != request.origin or data.get('destination') != request.destination:
        return False
    routes = data.get('routes')
    if not isinstance(routes, list) or not routes:
        return False
    allowed = _MODE_TYPES.get(request.mode)
    for route in routes:
        if not isinstance(route, dict) or not isinstance(route.get('type'), str) or not route['type'].strip():
            return False
        if allowed is not None and route['type'] not in allowed:
            return False
        derived = isinstance(route.get('composition'), dict) and route['composition'].get('status') == 'derived_from_provider'
        if derived and (any(not _number(route.get(key)) for key in ('known_distance_km', 'known_duration_min'))
                        or route.get('recommendation_eligible') is not False):
            return False
        if any(not _number(route.get(key), optional=derived) for key in ('distance_km', 'duration_min')):
            return False
        if any(not _number(route.get(key), optional=True) for key in ('cost_yuan', 'carbon_kg', 'score')):
            return False
        if route.get('score') is not None and route['score'] > 1:
            return False
        breakdown = route.get('score_breakdown', {})
        if not isinstance(breakdown, dict) or any(not _number(value, optional=True) or value is not None and value > 1
                                               for value in breakdown.values()):
            return False
        if 'geometry_segments' in route and (not isinstance(route['geometry_segments'], list)
                or any(not isinstance(segment, str) for segment in route['geometry_segments'])):
            return False
        if route.get('polyline') is not None and not isinstance(route['polyline'], str):
            return False
        if any(route.get(key) is not None and not isinstance(route[key], str)
               for key in ('line', 'carbon_note', 'weather_note')):
            return False
    recommended = data.get('recommended')
    if recommended and (not isinstance(recommended, dict) or recommended not in routes):
        return False
    if not isinstance(data.get('weather') or {}, dict) or not isinstance(data.get('weights') or {}, dict):
        return False
    if any(not _number(value) for value in (data.get('weights') or {}).values()):
        return False
    try:
        json.dumps(data, allow_nan=False)
    except (ValueError, TypeError, OverflowError):
        return False
    return True


class RouteHandler:
    domain = 'travel'
    name = 'point_to_point_route_v1'

    def __init__(self, services: RouteServices, request, options: RouteOptions | None = None):
        self.services = services
        self.request = request
        self.current_projection = None
        options = options or RouteOptions()
        self.options = RouteOptions(options.city, deepcopy(options.location), options.commute_mode)

    def prepare(self, invocation):
        from agent.travel.request import route_with_default_origin
        request = route_with_default_origin(self.request)
        work = RouteWork(invocation, request)
        work.plan = [
            {'step': 'resolve_request', 'depends_on': [], 'status': 'pending'},
            {'step': 'query_routes', 'depends_on': ['resolve_request'], 'status': 'pending'},
            {'step': 'check_candidates', 'depends_on': ['query_routes'], 'status': 'pending'},
            {'step': 'select_recommendation', 'depends_on': ['check_candidates'], 'status': 'pending'},
            {'step': 'deliver', 'depends_on': ['select_recommendation'], 'status': 'pending'},
        ]
        if request.origin_kind == 'home' or not request.origin:
            work.missing.append('origin')
        if not request.destination:
            work.missing.append('destination')
        work.plan[0]['status'] = 'waiting_user' if work.missing else 'complete'
        work.plan[0]['evidence'] = {'origin_present': bool(request.origin and request.origin_kind != 'home'),
                                    'destination_present': bool(request.destination), 'mode': request.mode}
        work.plan[0]['problems'] = ['missing_' + key for key in work.missing]
        if work.missing:
            for step in work.plan[1:]:
                step['status'] = 'blocked'
        try:
            from agent.experience import ExperienceStore
            work.review['applied_lessons'] = [
                {'code': row['code'], 'version': row['version']}
                for row in ExperienceStore().recall('travel', '出行路线')]
        except Exception:
            work.review['applied_lessons'] = []
        if invocation.trace is not None:
            invocation.trace.add('plan', '确定本次导航目标与查询条件', {'summary':
                '先核对起终点，再查询既有路线工具；路线结果通过校验后展示。'
                if not work.missing else '起终点尚待补充，本次不调用路线服务。'})
        return work

    def propose(self, work):
        if not work.missing:
            work.arguments = {'origin': work.request.origin, 'destination': work.request.destination,
                'mode': work.request.mode, 'user_id': work.invocation.user_id,
                'city': work.request.city or self.options.city or '',
                'location': deepcopy(self.options.location or {})}
            try:
                from user_profile.belief_ledger import ScopedBeliefStore
                from user_profile.belief_extractor import extract_beliefs, apply_extracted_beliefs
                from agent.decision.scorer import travel_weights_from_belief
                store = ScopedBeliefStore()
                turn_id = getattr(work.invocation, 'turn_id', '') or uuid.uuid4().hex
                if work.invocation.message:
                    ext = extract_beliefs(work.invocation.message, domain_hint='travel')
                    if ext.beliefs:
                        apply_extracted_beliefs(
                            store, work.invocation.user_id, ext,
                            turn_id=turn_id, session_id=work.invocation.conversation_id,
                        )
                proj = store.project(work.invocation.user_id, domain='travel', turn_id=turn_id)
                self.current_projection = work.belief_projection = proj
                if proj.stored_event_count > 0:
                    work.arguments['weights'] = travel_weights_from_belief(proj)
                    if proj.excluded_targets:
                        work.arguments['excluded_modes'] = sorted(proj.excluded_targets)
                    max_walk = proj.active_facts.get('max_walk_km')
                    if max_walk is not None and isinstance(max_walk.value, (int, float)):
                        work.arguments['max_walk_km'] = float(max_walk.value)
                from user_profile.utility_prefs import load_saved_weights
                from agent.decision.scorer import _normalize_travel_weights
                from user_profile.conversation_facts import one_turn_priority
                _msg_raw = (work.invocation.message or '').strip()
                override = one_turn_priority(_msg_raw)
                if not override and _msg_raw:
                    if (re.search(r"最环保|最低碳|最省碳|碳排最低|最绿色|低碳优先|减碳优先|环保优先", _msg_raw)
                            and not re.search(r"不考虑环保|不用最环保|别管环保|不在乎碳排|不要低碳", _msg_raw)):
                        override = 'carbon'
                    elif (re.search(r"最省钱|最便宜|花钱最少|省钱优先", _msg_raw)
                            and not re.search(r"不在乎钱|不考虑费用|不用省钱", _msg_raw)):
                        override = 'money'
                    elif (re.search(r"最快|最省时间|赶时间|省时优先|时间优先", _msg_raw)
                            and not re.search(r"不赶时间|不在乎时间", _msg_raw)):
                        override = 'time'
                # Single-turn explicit priority strictly overrides standing saved weights (single_turn > standing).
                if override == 'time' or re.fullmatch(r"(?:这次|本轮|本次)?(?:请)?(?:改按|按)?(?:省时|时间)优先[。！!]?", _msg_raw):
                    work.arguments['weights'] = _normalize_travel_weights(
                        {'cost': 10, 'carbon': 10, 'time': 65, 'comfort': 15})
                elif override:
                    work.arguments['weights'] = travel_weights_from_belief(None, priority=override)
                else:
                    saved_w = load_saved_weights(work.invocation.user_id, 'travel',
                                                 provenance=proj.priority_provenance)
                    if saved_w:
                        work.arguments['weights'] = _normalize_travel_weights(saved_w)
            except Exception as exc:
                self.services.logger.debug('Travel belief projection skipped: %s', exc)
        return work

    def execute(self, work):
        if work.missing:
            return work
        _checkpoint(work)
        admit_tool()
        trace = work.invocation.trace
        if trace is not None:
            work.step = trace.start('tool', '查询真实起终点路线与可用交通方式')
        try:
            result = self.services.tool_factory().execute(**deepcopy(work.arguments))
            _checkpoint(work)
            work.success = result.success is True
            if work.success:
                work.data = deepcopy(result.data)
                work.plan[1]['status'] = 'complete'
                work.plan[1]['evidence'] = {'candidate_count': len(work.data.get('routes') or [])}
            else:
                code = result.data.get('code') if isinstance(result.data, dict) else None
                work.error_code = code if code in _FAILURES else 'ROUTE_UNAVAILABLE'
                work.plan[1]['status'] = 'partial'
                work.plan[1]['problems'] = [work.error_code]
        except _STOPS:
            raise
        except Exception as error:
            _checkpoint(work)
            self.services.logger.warning('Route tool unavailable: %s', type(error).__name__)
            work.error_code = 'ROUTE_SERVICE_UNAVAILABLE'
            work.plan[1]['status'] = 'partial'
            work.plan[1]['problems'] = [work.error_code]
        if not work.success:
            for step in work.plan[2:]:
                step['status'] = 'blocked'
        _checkpoint(work)
        if trace is not None:
            trace.finish(work.step, {'summary': '路线工具已返回，继续校验本次观测。' if work.success else
                '本次未取得可交付的路线观测。', 'error_code': work.error_code},
                status='done' if work.success else 'error')
        return work

    def validate(self, work):
        if work.missing:
            problems = tuple('missing_' + value for value in work.missing)
        else:
            if work.success and not _valid_observations(work.data, work.request):
                work.plan[2]['status'] = 'partial'
                work.plan[2]['problems'] = ['invalid_route_observations']
                work.plan[3]['status'] = 'blocked'
                work.plan[4]['status'] = 'blocked'
                work.success = False
                work.data = {}
                work.error_code = 'ROUTE_RESULT_INVALID'
            if work.success:
                work.plan[2]['status'] = 'complete'
                work.plan[2]['evidence'] = {'checked_count': len(work.data['routes'])}
                from .plan_check import check_plan
                review = check_plan(work.data)
                work.review.update({'status': review.status, 'problems': list(review.problems),
                               'eligible_indexes': list(review.eligible_indexes),
                               'revision': 'none'})
                if review.problems and review.eligible_indexes:
                    scored = [(index, work.data['routes'][index].get('score'))
                              for index in review.eligible_indexes]
                    if all(type(score) in (int, float) for _, score in scored):
                        best = max(scored, key=lambda entry: entry[1])[0]
                        work.data['recommended'] = work.data['routes'][best]
                        work.review['revision'] = 'selected_highest_eligible_observed_route'
                        review = check_plan(work.data)
                        work.review['status'] = review.status
                        work.review['problems'] = list(review.problems)
                work.plan[3]['status'] = work.review['status']
                work.plan[3]['evidence'] = {'eligible_count': len(review.eligible_indexes),
                                            'recommended_index': review.recommended_index,
                                            'revision': work.review['revision']}
                work.plan[3]['problems'] = list(review.problems)
                if review.status != 'complete':
                    work.plan[4]['status'] = 'blocked'
                    work.success = False
                    work.data = {}
                    work.error_code = 'ROUTE_RESULT_INVALID'
            problems = () if work.success else (work.error_code or 'ROUTE_UNAVAILABLE',)
        status = 'waiting_user' if work.missing else 'partial' if problems else 'complete'
        scope = 'required_route_endpoints' if work.missing else 'queried_route_observations'
        validation = DomainValidation(status, scope, problems)
        if work.invocation.trace is not None:
            work.invocation.trace.add('review', '等待补充导航条件' if work.missing else '校验本次路线观测', {'summary':
                '起终点尚未齐备，本轮未查询路线，等待补充。' if work.missing else
                '起终点、方式、数值及推荐归属通过校验；不代表全部方式或整趟旅行完整。'
                if not problems else '缺少条件或有效观测，保留部分完成状态，不生成替代线路。',
                'status': validation.status}, status='waiting_user' if work.missing else 'done' if not problems else 'error')
        return validation

    def revise(self, work, validation):
        raise NotImplementedError('route revision requires an explicit next action')

    def finalize(self, work, validation):
        invocation = work.invocation
        info = {}
        if work.missing:
            text = ('可以从家出发。请填写你愿意用于本次路线的出发地点，例如附近地铁站；家的地址不会替换成当前位置。'
                    if work.request.origin_kind == 'home' else
                    '请补充本次路线的' + '和'.join({'origin': '出发地', 'destination': '目的地'}[key] for key in work.missing) + '。')
            data = {'request_kind': 'route', 'travel_stage': 'intake', 'travel_substage': 'missing_fields',
                    'origin': work.request.origin, 'destination': work.request.destination,
                    'missing_fields': list(work.missing), 'routes': []}
            info['travel_stage'] = 'intake'
            suggestions = ['从北京西单到国贸怎么走']
        elif not work.success:
            code = work.error_code or 'ROUTE_UNAVAILABLE'
            category, detail = _FAILURES[code]
            text = f'⚠️ {detail}\n\n本次没有取得可核验的路线，因此不会展示路线、时间、费用或碳排。'
            data = {'request_kind': 'route', 'travel_stage': 'intake', 'travel_substage': category,
                    'origin': work.request.origin, 'destination': work.request.destination,
                    'error': detail, 'error_category': category, 'provider_code': code, 'routes': []}
            info['travel_stage'] = 'intake'
            suggestions = ['重新输入更完整的起点和终点', '稍后重试路线查询']
        else:
            data = deepcopy(work.data)
            data['request_kind'] = 'route'
            data['travel_stage'] = 'choosing'
            data['travel_substage'] = 'route_compare'
            if work.arguments.get('weights'):
                data['weights'] = dict(work.arguments['weights'])
                data['_resolved_weights'] = True
            info['travel_stage'] = 'choosing'
            if isinstance(data.get('weather'), dict):
                from agent.travel.plan_check import evaluate_cycling_weather
                _cyc_ok, _cyc_note = evaluate_cycling_weather(data['weather'])
                if _cyc_ok is False:
                    data['weather']['cycling_ok'] = False
                    if _cyc_note and not data['weather'].get('note'):
                        data['weather']['note'] = _cyc_note
            excluded_targets = set(work.belief_projection.excluded_targets) if (work.belief_projection and work.belief_projection.excluded_targets) else set()
            text = _render_routes(data, work.request.origin, work.request.destination, excluded_modes=excluded_targets)
            tips = _route_advice(data, self.options.commute_mode, excluded_modes=excluded_targets)
            if tips:
                text += '\n\n💡 **出行提示**\n' + '\n'.join('- ' + tip for tip in tips)
            try:
                from agent.decision.exposure_ledger import ExposureChoiceLedger
                routes_all = data.get('routes') or []
                excluded_rows = [
                    {'action_id': r.get('type', ''), 'reason': r.get('exclusion_reason', 'ineligible')}
                    for r in routes_all if r.get('recommendation_eligible') is False
                ]
                feasible_ids = [r.get('type', '') for r in routes_all if r.get('recommendation_eligible') is not False]
                exp = ExposureChoiceLedger().log_exposure(
                    user_id=invocation.user_id,
                    domain='travel',
                    strategy=work.belief_projection.strategy if work.belief_projection else 'scoped_belief',
                    ranking_mode='utility_v2',
                    priority=work.belief_projection.effective_priority if work.belief_projection else 'balanced',
                    weights=data.get('weights') or {},
                    full_candidates=[r.get('type', '') for r in routes_all],
                    excluded=excluded_rows,
                    feasible=feasible_ids,
                    ranked=feasible_ids,
                    shown_top_k=feasible_ids[:3],
                    recovered=(work.belief_projection.expired_or_lifted_constraints if work.belief_projection else []),
                    session_id=invocation.conversation_id,
                )
                work.exposure_decision_id = exp.decision_id
                info['exposure_decision_id'] = exp.decision_id
            except Exception as exc:
                self.services.logger.debug('Travel exposure log skipped: %s', exc)
            work.plan[4]['status'] = 'complete'
            work.plan[4]['evidence'] = {'delivered_route_count': len(data['routes'])}
            work.plan[4]['evidence']['advice_count'] = len(tips)
            rec_label = str((data.get('recommended') or {}).get('type') or '推荐方案')
            _cycling_blocked = (
                'cycling' in excluded_targets
                or 'bike' in excluded_targets
                or (data.get('weather') or {}).get('cycling_ok') is False
            )
            if _cycling_blocked:
                third_chip = '仅看地铁直达' if any(k in rec_label for k in ('公交', '地铁')) else '改按低排放优先'
            else:
                third_chip = '今天不想骑行'
            suggestions = [f'就选推荐的{rec_label}出发', '改按省时优先', third_chip]
            # Analytics are retained once for enhanced and legacy routes. Only
            # the legacy entry owns its STM write; enhanced commits the final artifact.
            try:
                _checkpoint(work)
                self.services.increment_count(invocation.user_id)
                _checkpoint(work)
                if not conversation_writes_deferred(invocation.user_id, invocation.conversation_id):
                    saved = self.services.save_turn(invocation.conversation_id, invocation.user_id,
                                                    invocation.message, text) is True
                    _checkpoint(work)
                    info['conversation_commit'] = {'status': 'saved' if saved else 'failed', 'saved': saved}
            except _STOPS:
                raise
            except Exception:
                _checkpoint(work)
                info['conversation_commit'] = {'status': 'failed', 'saved': False}
            if info.get('conversation_commit', {}).get('saved') is False:
                text += '\n\n本轮对话未保存成功，重新打开后可能无法恢复；请稍后重试。'
                context = current_run()
                if context is not None:
                    context.completion_status = 'partial'
        _checkpoint(work)
        info['travel_plan'] = {'version': 1, 'steps': deepcopy(work.plan),
                               'review': deepcopy(work.review)}
        return self.services.response_factory(message=text, conversation_id=invocation.conversation_id,
            intent='travel_planning', suggestions=suggestions, tool_result=data,
            personalization_info=info, timestamp=get_current_datetime())


def _comparable_carbon(first, second):
    # Equal numeric values do not establish a common accounting boundary.
    fields = ('carbon_boundary', 'carbon_unit', 'carbon_factor_unit',
              'carbon_factor_version', 'carbon_reference_scope')
    return (first.get('carbon_kg') is not None and second.get('carbon_kg') is not None
            and all(first.get(key) and first.get(key) == second.get(key) for key in fields))


def _is_excluded_route(route, excluded_modes):
    if not excluded_modes or not isinstance(route, dict):
        return False
    rtype = str(route.get('type') or route.get('mode') or '')
    checks = {
        'cycling': ('骑行', '单车'), 'bike': ('骑行', '单车'),
        'walking': ('步行', '走路'), 'walk': ('步行', '走路'),
        'driving': ('自驾', '开车', '打车'), 'drive': ('自驾', '开车', '打车'),
        'transit': ('公交', '地铁'), 'bus': ('公交',), 'subway': ('地铁',),
    }
    return any(any(k in rtype for k in checks.get(str(m).lower(), ())) for m in excluded_modes)


def _route_advice(data, commute_mode=None, excluded_modes=None):
    """Small, evidence-bound actions based on this verified trip and an explicit habit."""
    excluded_modes = set(excluded_modes or ())
    routes = data.get('routes') or []
    recommended = data.get('recommended') or {}
    if recommended not in routes:
        return []
    kind = str(recommended.get('type') or '')
    tips = []
    if '骑行' in kind:
        if (data.get('weather') or {}).get('cycling_ok') is False:
            tips.append('虽然本次综合评分选出骑行，天气数据不建议采用；请比较已查到的其他可用方案。')
        else:
            tips.append('这趟已查到骑行路线；出发前检查天气和道路条件，并准备头盔。')
    elif '步行' in kind:
        tips.append('这趟已查到步行路线；时间允许时可直接步行，留意实际步道和过街条件。')
    elif any(word in kind for word in ('公交', '地铁')):
        tips.append('这趟可按推荐的公共交通方案出行；出发前核对站点、末班时间和实时班次。')
    elif '自驾' in kind:
        _cycling_blocked = (
            'cycling' in excluded_modes
            or 'bike' in excluded_modes
            or (data.get('weather') or {}).get('cycling_ok') is False
        )
        alt_text = '公交或地铁方案' if _cycling_blocked else '公交、地铁或骑行方案'
        tips.append(f'本次综合评分推荐自驾；若愿意减小出行排放，可再对比已查到的{alt_text}。')
    weather = data.get('weather') or {}
    if (weather.get('cycling_ok') is False and '骑行' not in kind
            and 'cycling' not in excluded_modes and 'bike' not in excluded_modes
            and any('骑行' in str(route.get('type') or '') for route in routes)):
        tips.append('本次天气数据不建议骑行；可优先比较已查到的公共交通方案。')
    if commute_mode == 'drive' and kind != '自驾' and any(
            any(word in str(route.get('type') or '') for word in ('公交', '地铁')) for route in routes):
        tips.append('你曾明确记录日常以自驾通勤；这趟已有公共交通路线，可以先试一次并比较实际耗时。')
    return tips[:3]


def _render_routes(data, origin, destination, excluded_modes=None):
    # Headline-first route comparison: put recommendation + weather first so organizeAnswer never hides it;
    # strip raw internal score brackets; keep calculation evidence cleanly at the end for auditability.
    excluded_modes = set(excluded_modes or ())
    weather = data.get("weather", {})
    if isinstance(weather, dict):
        from agent.travel.plan_check import evaluate_cycling_weather
        _w_cyc_ok, _ = evaluate_cycling_weather(weather)
        if _w_cyc_ok is False:
            excluded_modes = set(excluded_modes) | {'cycling', 'bike'}
    all_routes = data.get("routes", [])
    routes = [r for r in all_routes if not _is_excluded_route(r, excluded_modes)] or all_routes
    recommended = data.get("recommended", {})
    from .outdoor import restriction
    if restriction((weather or {}).get("outdoor")):
        routes = [r for r in routes if r.get("type") not in ("步行", "骑行")]
        if recommended not in routes:
            recommended = {}
    driving = next((x for x in all_routes if isinstance(x, dict) and x.get("type") == "自驾"), None)

    def _fmt_route_metrics(r):
        dist = f"{r['distance_km']}km" if r.get("distance_km") is not None else "距离待核实"
        dur = f"约 {round(float(r['duration_min']))} 分钟" if isinstance(r.get("duration_min"), (int, float)) else "时长待核实"
        fare = f"¥{float(r['cost_yuan']):.1f}" if r.get("cost_yuan") is not None else "费用未知"
        cr = r.get("carbon_kg_range") or {}
        if r.get("carbon_kg") is not None:
            carbon = f"{float(r['carbon_kg']):.2f} kg"
        elif isinstance(cr, dict) and isinstance(cr.get("low"), (int, float)) and isinstance(cr.get("high"), (int, float)):
            carbon = f"{float(cr['low']):.2f}–{float(cr['high']):.2f} kg（情景范围）"
        else:
            carbon = "暂不可核验"
        savings = ""
        if r.get("type") != "自驾" and r.get("carbon_kg") is not None and driving and _comparable_carbon(driving, r):
            saved = float(driving["carbon_kg"]) - float(r["carbon_kg"])
            if saved > 0.01:
                savings = f" · 情景碳排差值（相对自驾） -{saved:.2f}kg"
        return dist, dur, fare, carbon, savings

    rec_block = ""
    if isinstance(recommended, dict) and recommended:
        rec_type = recommended.get("type", recommended.get("mode", "?"))
        _dist, _dur, _fare, _carb, _sav = _fmt_route_metrics(recommended)
        bd = recommended.get("score_breakdown") or {}
        reason_parts = []
        if bd.get("carbon") is not None and bd.get("carbon", 0) > 0.7:
            reason_parts.append("低碳排")
        if bd.get("cost") is not None and bd["cost"] > 0.7:
            reason_parts.append("低费用")
        if bd.get("duration") is not None and bd["duration"] > 0.7:
            reason_parts.append("用时较优")
        if bd.get("weather") is not None and bd["weather"] > 0.7:
            reason_parts.append("契合当前天气")
        reason = "、".join(reason_parts) if reason_parts else "综合权衡更均衡"
        if recommended.get("weather_note"):
            reason += f"（{recommended['weather_note']}）"
        rec_block = f"🌟 **推荐：{rec_type}**（{_dur} · {_fare} · 碳排 {_carb}{_sav}）— {reason}"

    weather_line = ""
    if weather:
        from agent.travel.plan_check import evaluate_cycling_weather
        w = weather
        _cyc_ok, _cyc_note = evaluate_cycling_weather(w)
        cyc = "✅ 适宜" if _cyc_ok is True else "⚠️ 不建议" if _cyc_ok is False else "未知"
        _note = w.get("note") or _cyc_note
        weather_line = (
            f"🌤️ **天气**：{w.get('description', '?')} {w.get('temp_c', w.get('temp', '?'))}°C · 骑行适宜度 {cyc}"
            + (f"（{_note}）" if _note else "")
        )
        if w.get("outdoor"):
            from .outdoor import summary
            weather_line += "\n" + summary(w["outdoor"])

    route_lines = []
    evidence_lines = []
    for i, r in enumerate(routes[:5], 1):
        line_detail = r.get("line", "")
        line_str = f"（{line_detail}）" if line_detail and line_detail != r.get("type", "") else ""
        dist, dur, fare, carbon, savings = _fmt_route_metrics(r)
        carbon_note = r.get("carbon_note")
        route_lines.append(
            f"{i}. **{r.get('type', r.get('mode', '?'))}**{line_str} — {dist} · {dur} · {fare} · 碳排 {carbon}{savings}"
            + (f"（{carbon_note}）" if carbon_note else "")
        )
        calculation = r.get("carbon_calculation") or {}
        terms = calculation.get("terms") or []
        if terms:
            products = []
            for part in terms:
                divisor = part.get("divisor", 1)
                products.append(
                    f"{part.get('distance_km')}km × {part.get('factor')} {part.get('factor_unit')}"
                    + (f" ÷ {divisor:g}" if divisor > 1 else "")
                )
            ev = f"- {r.get('type', '?')} 估算展开：{' + '.join(products)}；因子版本 {r.get('carbon_factor_version', '未知')}。"
            if calculation.get("evidence_status") == "registered_reference_not_independently_verified":
                ev += " 因子原始年份/地区适用性待复核。"
            evidence_lines.append(ev)

    parts = [f"🚲 **{origin} → {destination}** 低碳出行方案比选"]
    if excluded_modes:
        _cn_map = {'cycling': '骑行', 'bike': '骑行', 'walking': '步行', 'walk': '步行', 'driving': '自驾', 'drive': '自驾', 'transit': '公交/地铁', 'bus': '公交', 'subway': '地铁'}
        _valid_excl = [_cn_map[str(m).lower()] for m in sorted(excluded_modes) if str(m).lower() in _cn_map]
        if _valid_excl:
            _cn_excl = '、'.join(dict.fromkeys(_valid_excl))
            parts.append(f"已按你的要求排除：{_cn_excl}。")
    if rec_block:
        parts.append(rec_block)
    if weather_line:
        parts.append(weather_line)
    parts.append("\n".join(route_lines) if route_lines else "(暂无路线数据)")
    rec_label = str((recommended or {}).get("type") or "推荐方式")
    parts.append(
        f"可点击下方卡片切换地图查看路线细节；满意后点击「确认按此方案出发」（或直接回复「就选{rec_label}」），"
        "查看和比较无需确认。确认只锁定选择，方便后续提醒和打卡。"
    )
    if evidence_lines:
        parts.append("**碳排核算依据**（缺失维度不按 0 计算）：\n" + "\n".join(evidence_lines))
    return "\n\n".join(parts)


def render_confirmed_route_message(data, chosen_route):
    """Concise confirmation summary after user locks in a verified route."""
    origin = str(data.get("origin") or "出发地")
    destination = str(data.get("destination") or "目的地")
    rtype = str(chosen_route.get("type") or chosen_route.get("mode") or "所选方案")
    line = str(chosen_route.get("line") or "").strip()
    dur = f"约 {round(float(chosen_route['duration_min']))} 分钟" if isinstance(chosen_route.get("duration_min"), (int, float)) else "时长待核实"
    dist = f"{chosen_route['distance_km']}km" if chosen_route.get("distance_km") is not None else "距离待核实"
    fare = f"费用 ¥{float(chosen_route['cost_yuan']):.1f}" if chosen_route.get("cost_yuan") is not None else "费用未知"
    carb = f"碳排 {float(chosen_route['carbon_kg']):.2f} kgCO₂" if isinstance(chosen_route.get("carbon_kg"), (int, float)) else "碳排暂不可核验"
    weather = data.get("weather") or {}
    w_note = ""
    if weather:
        w_note = f"\n🌤️ 当前天气：{weather.get('description', '?')} {weather.get('temp_c', weather.get('temp', '?'))}°C"
        if weather.get("note"):
            w_note += f"（{weather['note']}）"
    line_line = f"\n🗺️ 参考线路：{line}" if line and line != rtype else ""
    return (
        f"✅ **已确认出行方案：{origin} → {destination}（{rtype}）**\n"
        f"- 距离与耗时：{dist} · {dur} · {fare} · {carb}"
        f"{line_line}{w_note}\n\n"
        "已锁定选择。你仍可比较路线、导出出发提醒或记录出行打卡。"
    )
