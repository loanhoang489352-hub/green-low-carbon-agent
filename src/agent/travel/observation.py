"""Bounded ReAct evidence. The map and final route checks keep the original object."""

import json

from .plan_check import check_plan


_ROUTE_FIELDS = """
type line includes_railway distance_km duration_min cost_yuan fare_status fare_source
cost_note route_source score weather_note _hint recommendation_eligible recommendation_note
known_distance_km known_duration_min known_carbon_kg carbon_kg carbon_status carbon_note
carbon_unit carbon_boundary carbon_factor carbon_factor_unit carbon_factor_source
carbon_factor_version carbon_formula carbon_activity_distance_km
""".split()


def _fields(data, names):
    return {key: data[key] for key in names if key in data
            and (data[key] is None or isinstance(data[key], (str, int, float)))}


def _route(route):
    item = _fields(route, _ROUTE_FIELDS)
    for key, names in (
        ("carbon_kg_range", ("low", "high")),
        ("carbon_reference_scope", ("geography", "reporting_year", "historical_reference",
                                    "geography_transfer", "requested_geography")),
        ("composition", ("status", "bike_availability", "connection_status", "total_status")),
    ):
        if key in route and isinstance(route[key], dict):
            item[key] = _fields(route[key], names)
    if "carbon_assumptions" in route:
        assumptions = route["carbon_assumptions"]
        if not isinstance(assumptions, list) or not all(isinstance(s, str) for s in assumptions):
            raise ValueError("invalid carbon assumptions")
        item["carbon_assumptions"] = assumptions
    return item


def route_observation(output):
    """Project whole candidate records, reserving space for the observed selection."""
    try:
        routes = output["routes"]
        if not isinstance(routes, list) or not routes or not all(isinstance(r, dict) for r in routes):
            raise ValueError("missing routes")
        review = check_plan(output)
        selected = review.recommended_index
        observation = _fields(output, ("source", "route_scope"))
        observation.update(
            weather=_fields(output["weather"], ("temp_c", "description", "wind_kmh", "weathercode",
                                                "cycling_ok")) if output.get("weather") else None,
            plan_status=review.status, problems=review.problems,
            recommended_index=selected, routes=[], omitted_routes=len(routes),
        )
        if output.get("data_quality"):
            observation["data_quality"] = _fields(output["data_quality"], ("weather", "fare", "carbon"))
        if output.get("mobility"):
            mobility = output["mobility"]
            observation["mobility"] = _fields(mobility, ("candidate_scope", "scope"))
            missing = mobility.get("missing_services")
            if missing and isinstance(missing, list) and all(isinstance(s, str) for s in missing):
                observation["mobility"]["missing_services"] = missing

        def render():
            return json.dumps(observation, ensure_ascii=False, allow_nan=False, separators=(",", ":"))

        eligible = set(review.eligible_indexes)
        order = sorted(range(len(routes)), key=lambda i: i != selected)
        kept = observation["routes"]
        for i in order:
            kept.append({"index": i, "eligible": i in eligible, **_route(routes[i])})
            observation["omitted_routes"] -= 1
            if len(render()) > 4000:
                kept.pop()
                observation["omitted_routes"] += 1
                if i == selected:
                    observation.update(recommended_index=None, plan_status="partial",
                                       problems=(*review.problems, "recommendation_omitted"))
        if kept:
            kept.sort(key=lambda item: item["index"])
            return render()
        return '{"routes":[],"projection_omitted":"section_budget"}'
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
        return '{"routes":[],"projection_omitted":"invalid_observation"}'
