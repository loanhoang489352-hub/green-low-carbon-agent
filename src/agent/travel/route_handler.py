"""Point-to-point routing phases; the existing tool owns provider acquisition."""
from copy import deepcopy
from dataclasses import dataclass, field
import json
import math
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
        options = options or RouteOptions()
        self.options = RouteOptions(options.city, deepcopy(options.location))

    def prepare(self, invocation):
        from agent.travel.request import route_with_default_origin
        request = route_with_default_origin(self.request)
        work = RouteWork(invocation, request)
        if request.origin_kind == 'home' or not request.origin:
            work.missing.append('origin')
        if not request.destination:
            work.missing.append('destination')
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
            else:
                code = result.data.get('code') if isinstance(result.data, dict) else None
                work.error_code = code if code in _FAILURES else 'ROUTE_UNAVAILABLE'
        except _STOPS:
            raise
        except Exception as error:
            _checkpoint(work)
            self.services.logger.warning('Route tool unavailable: %s', type(error).__name__)
            work.error_code = 'ROUTE_SERVICE_UNAVAILABLE'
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
            data = {'request_kind': 'route', 'missing_fields': list(work.missing), 'routes': []}
            suggestions = ['从北京西单到国贸怎么走']
        elif not work.success:
            code = work.error_code or 'ROUTE_UNAVAILABLE'
            category, detail = _FAILURES[code]
            text = f'⚠️ {detail}\n\n本次没有取得可核验的路线，因此不会展示路线、时间、费用或碳排。'
            data = {'request_kind': 'route', 'origin': work.request.origin, 'destination': work.request.destination,
                    'error': detail, 'error_category': category, 'provider_code': code, 'routes': []}
            suggestions = ['重新输入更完整的起点和终点', '稍后重试路线查询']
        else:
            data = deepcopy(work.data)
            data['request_kind'] = 'route'
            text = _render_routes(data, work.request.origin, work.request.destination)
            suggestions = ['查询附近公交站', f'推荐 {work.request.destination} 附近的低碳餐厅', '电动车充电桩位置']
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
        return self.services.response_factory(message=text, conversation_id=invocation.conversation_id,
            intent='travel_planning', suggestions=suggestions, tool_result=data,
            personalization_info=info, timestamp=get_current_datetime())


def _comparable_carbon(first, second):
    # Equal numeric values do not establish a common accounting boundary.
    fields = ('carbon_boundary', 'carbon_unit', 'carbon_factor_unit',
              'carbon_factor_version', 'carbon_reference_scope')
    return (first.get('carbon_kg') is not None and second.get('carbon_kg') is not None
            and all(first.get(key) and first.get(key) == second.get(key) for key in fields))


def _render_routes(data, origin, destination):
    # 4) 成功 — 格式化路线
    routes = data.get("routes", [])
    weather = data.get("weather", {})
    recommended = data.get("recommended", {})
    weights = data.get("weights", {})

    # 格式化路线(注意:实际 key 是 'type' 不是 'mode')
    route_lines = []
    for i, r in enumerate(routes[:5], 1):
        # P6.S.15: 显示具体线路名(如"地铁1号线 → 公交52路")
        line_detail = r.get("line", "")
        if line_detail and line_detail != r.get("type", ""):
            line_str = f"({line_detail})"
        else:
            line_str = ""
        # P6.S.15: 显示评分明细(碳/费用/时长/天气)
        breakdown = r.get("score_breakdown", {})
        score_info = ""
        if breakdown:
            carbon_score_text = ("缺失" if breakdown.get("carbon") is None
                                 else breakdown.get("carbon"))
            score_info = (
                f" [碳:{carbon_score_text} "
                f"费:{breakdown.get('cost', '?')} "
                f"时:{breakdown.get('duration', '?')} "
                f"天:{breakdown.get('weather', '?')}]"
            )

        # P6.S.15: 显示碳减排对比(对比自驾)
        carbon_savings = ""
        if r.get("type") != "自驾" and r.get("carbon_kg") is not None:
            # 找到自驾那条
            driving = next((x for x in routes if x.get("type") == "自驾"), None)
            if driving and _comparable_carbon(driving, r):
                saved = float(driving["carbon_kg"]) - float(r["carbon_kg"])
                if saved > 0.01:
                    carbon_savings = f"  情景碳排差值（相对自驾） -{saved:.2f}kg"

        fare_text = (f"¥{float(r['cost_yuan']):.1f}"
                     if r.get("cost_yuan") is not None else "费用未知")
        carbon_text = (f"{float(r['carbon_kg']):.2f} kg"
                       if r.get("carbon_kg") is not None else "暂不可核验")
        carbon_note = r.get("carbon_note")
        calculation = r.get('carbon_calculation') or {}
        terms = calculation.get('terms') or []
        evidence_line = ''
        if terms:
            products = []
            for part in terms:
                divisor = part.get('divisor', 1)
                products.append(f"{part.get('distance_km')}km × {part.get('factor')} {part.get('factor_unit')}"
                                + (f" ÷ {divisor:g}" if divisor > 1 else ''))
            evidence_line = '\n   估算展开：' + ' + '.join(products)
            evidence_line += f"；因子版本 {r.get('carbon_factor_version', '未知')}。"
        if calculation.get('evidence_status') == 'registered_reference_not_independently_verified':
            evidence_line += '\n   因子原始年份/地区适用性待复核；注册版本标识不等于已核实年份。'
        distance_text = r.get('distance_km') if r.get('distance_km') is not None else '完整距离待核实'
        duration_text = r.get('duration_min') if r.get('duration_min') is not None else '完整时长待核实'
        route_lines.append(
            f"{i}. **{r.get('type', r.get('mode', '?'))}**{line_str} — "
            f"{distance_text}km, 约 {duration_text} 分钟, "
            f"碳排 {carbon_text}, {fare_text}"
            f"{carbon_savings}{score_info}"
            f"{('（' + carbon_note + '）') if carbon_note else ''}"
            f"{evidence_line}"
        )
    route_text = "\n".join(route_lines) if route_lines else "(暂无路线数据)"

    # P6.S.15: 评分修正(实际是 0-1,要显示成 0-10 直观)
    rec_text = ""
    if recommended:
        score_raw = recommended.get("score", 0)
        score_10 = round(float(score_raw) * 10, 1) if score_raw is not None else '未知'
        # 构造详细理由
        bd = recommended.get("score_breakdown", {})
        reason_parts = []
        if bd.get("carbon") is not None and bd.get("carbon", 0) > 0.7:
            reason_parts.append("碳排维度得分较高")
        if bd.get("cost") is not None and bd["cost"] > 0.7:
            reason_parts.append("费用维度得分较高")
        if bd.get("duration") is not None and bd["duration"] > 0.7:
            reason_parts.append("时长维度得分较高")
        if bd.get("weather") is not None and bd["weather"] > 0.7:
            reason_parts.append("天气维度得分较高")
        reason = "、".join(reason_parts) if reason_parts else "按现有权重综合评分推荐"
        if recommended.get("weather_note"):
            reason += f" ({recommended['weather_note']})"
        rec_text = (
            f"\n\n🌟 **推荐:{recommended.get('type', recommended.get('mode', '?'))}** "
            f"(综合评分 {score_10}/10)\n"
            f"理由: {reason}"
        )

    # 天气(注意:实际 key 是 'temp_c' 不是 'temp')
    weather_text = ""
    if weather:
        w = weather
        weather_text = (
            f"\n\n🌤️ 天气:{w.get('description', '?')}, "
            f"温度 {w.get('temp_c', w.get('temp', '?'))}°C, "
            f"骑行适宜度 {'✅' if w.get('cycling_ok') is True else '⚠️ 不建议' if w.get('cycling_ok') is False else '未知'}"
            + (f" {w.get('note', '')}" if w.get("note") else "")
        )

    # P6.S.15: 多因素评分权重提示
    weight_text = ""
    if weights:
        weight_text = (
            f"\n\n📊 评分权重:碳排 {weights.get('carbon', '?')} · "
            f"费用 {weights.get('cost', '?')} · "
            f"时长 {weights.get('duration', '?')} · "
            f"天气 {weights.get('weather', '?')}"
        )

    message_text = (
        f"🚲 **{origin} → {destination}** 多因素低碳出行方案:\n\n"
        f"{route_text}"
        f"{rec_text}"
        f"{weather_text}"
        f"{weight_text}\n\n"
        f"💡 按当前可核验的碳排、费用、时长和天气数据进行综合推荐；缺失维度不会按 0 计算"
    )


    return message_text
