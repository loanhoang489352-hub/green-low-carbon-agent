"""Deterministic plan checks for a single point-to-point route result.

The provider owns route acquisition and scoring. This module checks whether
the chosen recommendation is supported by those results before delivery.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any


_UNSAFE_CYCLING_ADVICE_RE = re.compile(
    r"(?:可以|建议|可|推荐)?(?:佩?戴|戴上)?普通口罩(?:进行|去)?(?:高强度|剧烈|长距离|户外|露天)?骑行"
    r"|普通口罩(?:可以|能|可)?(?:有效)?(?:防护|阻隔|过滤)臭氧"
)


def sanitize_cycling_advice(text: str) -> str:
    """Strip or block misleading outdoor cycling safety advice (e.g., wearing ordinary masks for
    high-intensity cycling during ozone/high-AQI pollution)."""
    if not isinstance(text, str) or not text:
        return ""
    if not _UNSAFE_CYCLING_ADVICE_RE.search(text):
        return text
    cleaned = _UNSAFE_CYCLING_ADVICE_RE.sub(
        "重污染或高臭氧/高温天气请暂停露天骑行（普通口罩无法防护臭氧），优先改乘室内公共交通",
        text,
    )
    return cleaned


def _extract_finite_number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        f = float(value)
        if math.isfinite(f):
            return f
    return None


@dataclass(frozen=True)
class PlanCheck:
    status: str
    problems: tuple[str, ...]
    recommended_index: int | None
    eligible_indexes: tuple[int, ...]


def evaluate_cycling_weather(
    weather: dict[str, Any] | None,
    *,
    distance_km: float | None = None,
) -> tuple[bool | None, str]:
    """Wave 12: Deterministic thermal/wind/precipitation suitability check for open-air cycling/walking.

    Returns (cycling_ok, concise_chinese_reason). Never marks freezing (<=0°C), extreme heat (>=36°C),
    strong wind (>=38 km/h), or precipitation as suitable for cycling.
    """
    if not isinstance(weather, dict) or not weather:
        return None, ''
    from .outdoor import restriction
    reason = restriction(weather.get('outdoor'))
    if reason:
        return False, reason
    if weather.get('cycling_ok') is False:
        return False, sanitize_cycling_advice(str(weather.get('note') or '当前天气不适宜骑行'))
    aqi_candidates = [
        val for key in ('aqi_overall', 'aqi', 'aqi_o3', 'o3_aqi', 'o3_index', 'aqi_pm25', 'pm25_aqi')
        if (val := _extract_finite_number(weather.get(key))) is not None
    ]
    if aqi_candidates:
        max_aqi = max(aqi_candidates)
        if max_aqi > 200.0:
            return False, f'空气质量重度污染（AQI/O3 指数 {max_aqi:.0f} > 200），严禁露天骑行，请优先室内地铁/公交'
    code = weather.get('weathercode')
    if type(code) is int and (
        code in (57, 63, 65, 66, 67, 81, 82)
        or 71 <= code <= 77 or 85 <= code <= 86 or 95 <= code <= 99
    ):
        return False, '降水或强对流天气，不建议骑行，优先公共交通'
    desc = str(weather.get('description') or weather.get('condition') or '')
    if any(k in desc for k in ('雨', '雪', '雷', '台风', '暴', '冰雹', '沙尘')):
        return False, f'{desc}天气，不建议骑行，优先室内公共交通'
    raw_temp = weather.get('temp_c') if weather.get('temp_c') is not None else weather.get('temp')
    temp_c = _extract_finite_number(raw_temp)
    raw_wind = weather.get('wind_kmh')
    wind_kmh = _extract_finite_number(raw_wind)
    if temp_c is not None and temp_c <= 0.0:
        return False, f'严寒低温（{temp_c:.1f}°C），不建议骑行，优先地铁/公交等室内交通'
    if temp_c is not None and temp_c >= 40.0:
        return False, f'极端高温预警（{temp_c:.1f}°C >= 40°C），严禁露天骑行，请改乘室内公共交通'
    if temp_c is not None and temp_c >= 37.0:
        return False, f'高温预警（{temp_c:.1f}°C >= 37°C），午后暂停露天骑行，优先室内公共交通'
    if temp_c is not None and temp_c >= 36.0:
        return False, f'高温预警（{temp_c:.1f}°C），不建议露天骑行，优先室内公共交通'
    if wind_kmh is not None and wind_kmh >= 38.0:
        return False, f'大风天气（{wind_kmh:.0f} km/h），骑行存在安全风险，优先公共交通'
    if temp_c is not None and temp_c <= 5.0:
        if distance_km is not None and distance_km > 5.0:
            return False, f'气温偏低（{temp_c:.1f}°C）且距离较长（{distance_km:.1f} km），不建议骑行'
        return False, f'气温偏低（{temp_c:.1f}°C），骑行较冷，建议优先地铁/公交或仅短途防风骑行'
    if weather.get('cycling_ok') is True:
        return True, sanitize_cycling_advice(str(weather.get('note') or ''))
    if temp_c is not None:
        return True, '气温风力较适宜骑行'
    return None, ''


def _bad_weather(data: dict[str, Any], route: dict[str, Any]) -> bool:
    if route.get('type') not in ('骑行', '步行'):
        return False
    weather = data.get('weather') or {}
    dist = route.get('distance_km')
    dist_val = float(dist) if isinstance(dist, (int, float)) and not isinstance(dist, bool) else None
    ok, _ = evaluate_cycling_weather(weather, distance_km=dist_val)
    return ok is False


def check_plan(data: dict[str, Any]) -> PlanCheck:
    routes = data.get('routes') or []
    short_walk = any(isinstance(route, dict) and route.get('type') == '步行'
                     and type(route.get('distance_km')) in (int, float)
                     and 0 < route['distance_km'] <= 0.5
                     and route.get('recommendation_eligible') is not False
                     for route in routes)
    eligible = tuple(i for i, route in enumerate(routes)
                     if isinstance(route, dict)
                     and route.get('recommendation_eligible') is not False
                     and not route.get('composition')
                     and not _bad_weather(data, route)
                     and not (short_walk and route.get('type') == '骑行'))
    recommended = data.get('recommended')
    selected = next((i for i, route in enumerate(routes) if route is recommended), None)
    if selected is None and isinstance(recommended, dict):
        selected = next((i for i, route in enumerate(routes) if route == recommended), None)
    problems = []
    if recommended and selected is None:
        problems.append('recommendation_not_observed')
    if selected is not None and selected not in eligible:
        problems.append('recommendation_ineligible')
    scored = [(i, routes[i].get('score')) for i in eligible]
    if selected is not None and selected in eligible and scored and all(
            type(score) in (int, float) for _, score in scored):
        best = max(score for _, score in scored)
        if routes[selected]['score'] + 1e-9 < best:
            problems.append('recommendation_not_highest_scored')
    if not eligible:
        problems.append('no_eligible_route')
    if not recommended and eligible:
        # A route list is useful, but it is not a validated recommendation.
        problems.append('recommendation_missing')
    return PlanCheck('complete' if not problems else 'partial', tuple(problems), selected, eligible)
