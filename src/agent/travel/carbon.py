"""出行碳排证据边界与计划情景估算。

路线服务只提供距离、时长和路段，并不提供车辆能源类型、能耗、载客量等
活动数据。缺少这些数据时，以可追溯的历史参数计算明确标注的粗估情景，
不能称为当前全国统一因子或经核证减排。
"""

import re
from typing import Any, Dict, Optional

from carbon.accounting import factor_registry, validate_nonnegative_amount


DIRECT_OPERATION_BOUNDARY = "direct_vehicle_operation_only"


def assess_route_carbon(route_type: str, distance_km: Optional[float] = None,
                        city: Optional[str] = None, segments=None,
                        occupancy: Optional[float] = None) -> Dict[str, Any]:
    """Return an evidence-aware carbon assessment for a route mode.

    Walking and conventional cycling have no vehicle energy consumption during
    the trip, so zero is valid only for the direct operation boundary. Lifecycle
    emissions (food, bicycle manufacture and infrastructure) are excluded.

    Transit and driving with distance have a disclosed reference scenario
    (national-average lifecycle factors where available, otherwise the historical
    Beijing reference). ``occupancy`` (人数, ≥1) splits a private car/taxi trip
    across occupants. Missing distances or unsupported transport modes remain
    unquantified.
    """
    if route_type in {"步行", "骑行"}:
        return {
            "carbon_kg": 0.0,
            "carbon_status": "available_boundary_limited",
            "carbon_boundary": DIRECT_OPERATION_BOUNDARY,
            "carbon_factor": None,
            "carbon_factor_unit": None,
            "carbon_factor_source": None,
            "carbon_assumptions": [
                "按车辆直接运行阶段核算",
                "不含人体代谢、车辆制造、基础设施和生命周期排放",
                "骑行指普通自行车，不含电动自行车充电",
            ],
            "carbon_note": "直接运行排放为 0；不代表全生命周期零排放",
        }

    scenario = _route_scenario(route_type, distance_km, city, segments, occupancy=occupancy)
    if scenario is not None:
        return scenario
    if route_type == "公共交通（含铁路）" and segments:
        subtotal = _partial_rail(distance_km, segments)
        if subtotal:
            return subtotal
    requirements = {
        "自驾": "需要车辆能源类型、实际能耗和乘员人数",
        "公交": "需要线路车型、能源消耗和载客量",
        "地铁": "需要当地轨道用电量、客运周转量和适用电力排放因子",
        "公交+地铁": "需要各分段交通方式、能源消耗和客运周转量",
        "高铁": "需要线路能耗强度、客运周转量和适用电力排放因子",
        "飞机": "需要机型、客座率和航段",
    }
    return {
        "carbon_kg": None,
        "carbon_status": "unavailable_missing_activity_data",
        "carbon_boundary": None,
        "carbon_factor": None,
        "carbon_factor_unit": None,
        "carbon_factor_source": None,
        "carbon_assumptions": [],
        "carbon_note": requirements.get(route_type, "缺少适用排放因子和活动数据"),
    }


def _activity_assumptions(modes):
    notes = []
    if 'taxi' in modes:
        notes.append('出租车接驳的能源类型未知，按柴油出租车情景估算，每人公里计，无需再次按乘员数分摊。')
    if 'bus' in modes:
        notes.append('公交按柴油车情景估算，实际车型未知。')
    if 'high_speed_rail' in modes:
        notes.append('高铁和动车采用北京地区均值作参考，跨地区应用存在偏差。')
    if 'rail_conventional' in modes:
        notes.append('普速铁路暂按全国铁路综合客运均值估算。')
    return notes


def _partial_rail(distance_km, segments):
    """Preserve supported, observed sublegs. Never fill an unsupported gap."""
    source = factor_registry()['transport_passenger']['national_reference']
    rates = source['values']
    terms = []
    try:
        distance = validate_nonnegative_amount(distance_km)
        for part in segments:
            if not isinstance(part, dict) or part.get('distance_km') is None:
                continue
            length = validate_nonnegative_amount(part['distance_km'])
            mode = part.get('mode')
            if mode not in ('bus','metro','high_speed_rail','rail_conventional','taxi') or not 0 < length <= distance:
                continue
            rate = rates[mode + '_diesel' if mode in ('bus', 'taxi') else mode]
            terms.append(dict(mode=mode, distance_km=length, factor=rate,
                              factor_unit=source['factor_unit'], boundary=source['boundary'],
                              divisor=1, emission_kg=length * rate))
    except (ValueError, KeyError):
        return None
    covered = sum(t['distance_km'] for t in terms)
    if not terms or covered > distance:
        return None
    return dict(carbon_kg=None, carbon_status='partial',
                known_carbon_kg=round(sum(t['emission_kg'] for t in terms), 4),
                carbon_boundary=source['boundary'], carbon_unit='kg' + source['gas'] + '/人次',
                carbon_factor_source=source['source_url'], carbon_factor_version=source['version'],
                carbon_factor_unit=source['factor_unit'], carbon_factor=None,
                carbon_note='仅计可核对的乘车段，其他方式或里程不明，未计全程',
                carbon_assumptions=['按附录F表F.1的情景值单列，未计全程。'] + _activity_assumptions({t['mode'] for t in terms}),
                carbon_calculation=dict(method='partial_segment_sum', terms=terms,
                                        covered_distance_km=covered, distance_residual_km=distance-covered,
                                        factor_version=source['version'], source_url=source['source_url'],
                                        evidence_status='registered_reference_not_independently_verified'))


def provider_distance_km(value):
    """Parse an API distance in metres without turning absent data into zero."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return validate_nonnegative_amount(float(value)) / 1000
    except (ValueError, TypeError, OverflowError):
        return None


def has_transport_activity(value, _depth=0):
    """AMap empty nested arrays/objects describe no ride; unknown data stay active."""
    if _depth > 12:
        return True  # Do not erase an unrecognised/deep activity.
    if isinstance(value, dict):
        return any(has_transport_activity(v, _depth + 1) for v in value.values())
    if isinstance(value, list):
        return any(has_transport_activity(v, _depth + 1) for v in value)
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None and value is not False


def transit_carbon_segments(segments):
    """Use one offered busline per segment, never sum alternative services."""
    result = []
    for segment in segments or []:
        if not isinstance(segment, dict):
            result.append({"mode": "unsupported", "distance_km": None})
            continue
        parts = {k: segment.get(k) if has_transport_activity(segment.get(k)) else {}
                 for k in ("walking", "bus", "metro", "railway", "taxi")}
        if any(not isinstance(v, dict) for v in parts.values()):
            result.append({"mode": "unsupported", "distance_km": None})
            continue
        walking = parts["walking"]
        distance = walking.get("distance")
        if distance is None and walking.get("steps"):
            lengths = [provider_distance_km(s.get("distance")) if isinstance(s, dict) else None
                       for s in walking["steps"]]
            distance = sum(lengths) * 1000 if all(length is not None for length in lengths) else None
        if walking:
            result.append({"mode": "walk", "distance_km": provider_distance_km(distance)})
        lines = parts["bus"].get("buslines") or []
        line = lines[0] if lines else parts["metro"]
        if line:
            label = str(line.get("type", "")) + str(line.get("name", ""))
            if any(word in label for word in ("高铁", "动车")):
                mode = "high_speed_rail"
            elif any(word in label for word in ("铁路", "火车")):
                mode = "rail_conventional"
            elif any(word in label for word in ("渡轮", "索道")):
                mode = "unsupported"
            else:
                mode = "metro" if any(word in label for word in ("地铁", "轻轨", "轨道")) or not lines else "bus"
            result.append({"mode": mode, "distance_km": provider_distance_km(line.get("distance"))})
        if parts["railway"]:
            rail = parts["railway"]
            name = f"{rail.get('trip') or ''} {rail.get('name') or ''}".upper()
            if re.search(r'(?<![A-Z])[GDC]\d+|高铁|动车|城际', name):
                mode = 'high_speed_rail'
            elif re.search(r'(?<![A-Z])[ZKTYS]\d+|普速|特快|直达特快|普通列车', name):
                mode = 'rail_conventional'
            else:
                mode = 'rail_unknown'
            # A zero rail distance cannot establish a zero-emission ride.
            result.append({"mode": mode, "distance_km": provider_distance_km(rail.get("distance")) or None})
        if parts["taxi"]:
            result.append({"mode": "taxi", "distance_km": provider_distance_km(parts["taxi"].get("distance")) or None})
    return result


def _route_scenario(route_type, distance_km, city, segments, occupancy=None):
    """情景粗估：优先采用有地域说明的生命周期交通参考因子，自驾/出租沿用历史代理。

    所有结果都标注为 estimated_scenario，不是核证减排。载客数 occupancy≥1 时，
    自驾/出租按乘员人数线性均摊（简化分摊，忽略增重油耗）。
    """
    try:
        distance = validate_nonnegative_amount(distance_km, "distance_km")
    except ValueError:
        return None
    if city is not None and not isinstance(city, str):
        raise ValueError("city must be a string")

    national = (factor_registry().get("transport_passenger") or {}).get("national_reference") or {}
    national_rates = national.get("values") or {}
    reference = factor_registry()["transport_reference"]
    historical_rates = reference["values"]
    modes = {p.get("mode") for p in segments or [] if isinstance(p, dict) and isinstance(p.get("mode"), str)}
    if route_type in ("高铁", "动车"):
        modes.add("high_speed_rail")
    if route_type in ("铁路", "普速铁路"):
        modes.add("rail_conventional")
    has_hsr = "high_speed_rail" in modes
    calculation_terms = []

    def term(mode, length, rate, boundary, divisor=1):
        return {"mode": mode, "distance_km": length, "factor": rate,
                "factor_unit": (national if boundary == national.get('boundary') else reference)["factor_unit"] if rate else 'kgCO2/person-km',
                "divisor": divisor, "emission_kg": length * rate / divisor,
                "boundary": boundary}

    # 公交、地铁与航空采用全国参考，高铁采用北京地区均值。
    # 自驾/出租沿用历史高碳代理（无当前车辆能源/能耗/载客实测）。
    mode_sources = {
        "公交": ("national", "bus_diesel"),
        "地铁": ("national", "metro"),
        "高铁": ("national", "high_speed_rail"),
        "动车": ("national", "high_speed_rail"),
        "铁路": ("national", "rail_conventional"),
        "普速铁路": ("national", "rail_conventional"),
        "飞机": ("national", "air_medium"),
        "自驾": ("historical", "high_carbon_proxy"),
        "出租车": ("historical", "taxi"),
        "打车": ("historical", "taxi"),
    }

    def _scope(source, historical):
        return {
            "geography": "北京（高铁），其他按全国参考" if has_hsr else source["geography"],
            "reporting_year": source["reporting_year"],
            "historical_reference": historical,
            "geography_transfer": has_hsr,
            "requested_geography": city or "未提供",
        }

    def _base_assumptions(historical):
        if historical:
            return ["按每名乘客的一次计划出行计算，不代表实际行程或核证减排。",
                    "参考2018年北京交通参数（2020年公开项目文件），是历史情景，未校准当前车辆、能源结构与载客率。"]
        return ["按每名乘客的一次计划出行计算，不代表实际行程或核证减排。",
                "采用征求意见稿附录F表F.1引用的CCG 2022生命周期参考值，未校准当地车辆、载客率与能源结构。"] + _activity_assumptions(modes)

    if route_type in {"公交+地铁", "公共交通（含铁路）"}:
        # 分段求和：铁路不得套用公交/地铁因子。仅当唯一缺失的
        # 活动距离类别为铁路时，可由提供方总里程扣除已知分段作情景推算。
        if route_type == "公共交通（含铁路）" and not any(
                isinstance(part, dict) and part.get('mode') in ('high_speed_rail', 'rail_conventional')
                for part in segments or []):
            return None
        allowed_modes = {"walk", "bus", "metro"}
        if route_type == "公共交通（含铁路）":
            allowed_modes.update({"high_speed_rail", "rail_conventional", "taxi"})
        if any(not isinstance(part, dict) or not isinstance(part.get("mode"), str) or part.get("mode") not in allowed_modes
               for part in (segments or [])):
            return None
        parts = [dict(part) for part in (segments or [])]
        # A missing access ride cannot be attributed to a rail leg. Preserve
        # the known portions even if the overall distance looks plausible.
        if any(p["mode"] == "taxi" and not p.get("distance_km") for p in parts):
            return None
        unknown = [part for part in parts if part.get("distance_km") is None]
        inferred_rail = False
        if unknown and all(part["mode"] in {"high_speed_rail", "rail_conventional"} for part in unknown):
            try:
                known = sum(validate_nonnegative_amount(part["distance_km"])
                            for part in parts if part.get("distance_km") is not None)
            except ValueError:
                known = distance + 1
            residual = distance - known
            if len(unknown) == 1 and residual > 0 and residual <= distance:
                unknown[0]["distance_km"] = residual
                inferred_rail = True
        complete = bool(parts) and all(part.get("distance_km") is not None for part in parts)
        try:
            lengths = [validate_nonnegative_amount(part.get("distance_km")) for part in parts] if complete else []
        except ValueError:
            lengths, complete = [], False
        seg_rates = {"walk": 0.0,
                     "bus": national_rates.get("bus_diesel", historical_rates["bus"]),
                     "metro": national_rates.get("metro", historical_rates["metro"]),
                     "high_speed_rail": national_rates.get("high_speed_rail"),
                     "taxi": national_rates.get("taxi_diesel"),
                     "rail_conventional": national_rates.get("rail_conventional")}
        if any(seg_rates[part["mode"]] is None for part in parts):
            return None
        tolerance = max(.15, distance * .05)
        if route_type == "公共交通（含铁路）":
            tolerance = min(1., max(.05, distance * .001))
            if any(part['mode'] != 'walk' and length <= 0 for part, length in zip(parts, lengths)):
                return None
        if complete and abs(sum(lengths) - distance) <= tolerance:
            value = sum(length * seg_rates[part["mode"]] for length, part in zip(lengths, parts))
            low, high = value, value
            calculation_terms = [term(part["mode"], length, seg_rates[part["mode"]],
                                     DIRECT_OPERATION_BOUNDARY if part["mode"] == 'walk' else (national or reference)["boundary"])
                                 for length, part in zip(lengths, parts)]
            formula = "Σ(分段距离km × 对应步行/公交/地铁/铁路/出租车接驳参考因子)"
            extra = "已按交通方式分段计算，步行段仅计车辆直接运行。"
            delta = distance - sum(lengths)
            if abs(delta) >= .001:
                extra += f"总里程与分段合计相差 {abs(delta):.3f} 公里，按分段里程计算，差额未折算。"
            if inferred_rail:
                extra += "铁路段未返回距离，按高德总里程减去其余已知段推算铁路距离；须核对实际车次里程。"
        else:
            if any(part["mode"] in {"high_speed_rail", "rail_conventional"} for part in parts):
                try:
                    known_parts = [(part, validate_nonnegative_amount(part["distance_km"]))
                                   for part in parts if part.get("distance_km") is not None]
                except ValueError:
                    return None
                known_length = sum(length for _, length in known_parts)
                residual = distance - known_length
                missing_modes = [part["mode"] for part in parts if part.get("distance_km") is None]
                if not missing_modes or residual <= 0 or residual > distance:
                    return None
                known_emission = sum(length * seg_rates[part["mode"]] for part, length in known_parts)
                low = known_emission + residual * min(seg_rates[mode] for mode in missing_modes)
                high = known_emission + residual * max(seg_rates[mode] for mode in missing_modes)
                source = national if national else reference
                return {
                    "carbon_kg": None,
                    "carbon_kg_range": {"low": round(low, 4), "high": round(high, 4)},
                    "carbon_status": "estimated_range",
                    "carbon_unit": "kg" + source["gas"] + "/人次",
                    "carbon_boundary": source["boundary"],
                    "carbon_factor_unit": source["factor_unit"],
                    "carbon_factor_source": source["source_url"],
                    "carbon_factor_version": source["version"],
                    "carbon_reference_scope": _scope(source, not bool(national)),
                    "carbon_formula": "已知段排放 + 未知里程 × 未知方式中的最低/最高参考因子",
                    "carbon_assumptions": _base_assumptions(not bool(national)) + [
                        "部分铁路或接驳段缺少距离，按高德总里程扣除已知段计算剩余里程；"
                        "下上界仅覆盖已识别的交通方式，不是置信区间，也不是精确总量。"],
                    "carbon_calculation": {
                        "method": "bounded_residual",
                        "terms": [term(part["mode"], length, seg_rates[part["mode"]],
                                       DIRECT_OPERATION_BOUNDARY if part["mode"] == "walk" else source["boundary"])
                                  for part, length in known_parts],
                        "covered_distance_km": known_length,
                        "distance_residual_km": residual,
                        "factor_version": source["version"], "source_url": source["source_url"],
                        "evidence_status": "reference_scenario_with_missing_segment_distances",
                    },
                    "carbon_note": "情景范围（部分分段距离缺失，非实测或核证减排）",
                }
            low, high = 0.0, distance * max(seg_rates["bus"], seg_rates["metro"])
            value = (low + high) / 2
            highest = '地铁' if seg_rates['metro'] > seg_rates['bus'] else '公交'
            formula = f"组成情景范围（下界全程步行，上界全程{highest}）取中值；仅用于方案排序"
            extra = f"未取得完整交通分段：下界按全程步行，上界按全程{highest}，中值仅作方案排序；这是组成情景范围，不是置信区间。"
        source = national if national else reference
        historical = not bool(national)
        assumptions = _base_assumptions(historical) + [extra]
    elif route_type in mode_sources:
        src_kind, key = mode_sources[route_type]
        source = national if src_kind == "national" else reference
        historical = src_kind == "historical" or not bool(national)
        rate = source["values"][key]
        if route_type in {"自驾", "出租车", "打车"} and occupancy is not None and occupancy > 1:
            value = distance * rate / float(occupancy)
            formula = "路线距离km × 历史代理因子kgCO2/(人·km) ÷ 合乘人数"
        else:
            value = distance * rate
            formula = "路线距离km × 参考因子" + source["factor_unit"]
        divisor = float(occupancy) if route_type in {"自驾", "出租车", "打车"} and occupancy is not None and occupancy > 1 else 1
        calculation_terms = [term(route_type, distance, rate, source['boundary'], divisor)]
        low, high = value, value
        assumptions = _base_assumptions(historical)
        if route_type in {"自驾", "出租车", "打车"} and occupancy is not None and occupancy > 1:
            assumptions.append(f"按 {occupancy:.0f} 人合乘线性均摊车辆运行排放（简化分摊，未考虑增重带来的额外油耗）。")
        if route_type == "自驾":
            assumptions.append("车辆能源和能耗未知，暂以历史高碳出行加权因子作自驾代理；电动车及多人合乘可能明显更低。")
        if route_type in {"高铁", "动车", "铁路", "普速铁路", "飞机"}:
            assumptions.append("城际方式使用生命周期参考因子，实际因线路、车型、客座率而异。")
    else:
        return None
    return {
        "carbon_kg": round(value, 4), "carbon_kg_range": {"low": round(low, 4), "high": round(high, 4)},
        "carbon_status": "estimated_scenario", "carbon_unit": "kg" + source["gas"] + "/人次",
        "carbon_boundary": source["boundary"],
        "carbon_factor": round(value / distance, 8) if distance else 0.0,
        "carbon_factor_unit": source["factor_unit"], "carbon_factor_source": source["source_url"],
        "carbon_factor_version": source["version"], "carbon_reference_scope": _scope(source, historical),
        "carbon_formula": formula, "carbon_assumptions": assumptions,
        "carbon_activity_distance_km": distance,
        "carbon_calculation": {
            "method": "segment_sum" if calculation_terms else "composition_range",
            "terms": calculation_terms, "result_kg": round(value, 4), "rounding_digits": 4,
            "covered_distance_km": sum(t['distance_km'] for t in calculation_terms) if calculation_terms else None,
            "distance_residual_km": distance - sum(t['distance_km'] for t in calculation_terms) if calculation_terms else None,
            "factor_version": source['version'], "source_url": source['source_url'],
            "evidence_status": "registered_reference_not_independently_verified" if source is national else "historical_document_reference",
            **({"corroborating_source_url": "https://zxd.catarc.org.cn/kfs/file/downportal?md5=f9720617a9321ebd31e5363d922a77b8",
                "corroborating_source_title": "汽车发动机制造企业温室气体排放核算与报告要求（2025年4月征求意见稿）",
                "corroborating_source_locator": "附录F表F.1，印刷页30 / PDF页33",
                "corroborating_note": "公交0.015、地铁0.04314可在该表核对；脚注引用CCG2022。本表与登记来源均为征求意见稿，不能当成现行核证标准。"}
               if source is national and route_type in {'公交', '地铁', '公交+地铁'} else {}),
            "note": "因子版本为本地登记标识。来源为征求意见稿附录 F 表 F.1，PDF 第 34 页，脚注引用 CCG 2022。地区与车型假设见分段说明。" if source is national else "历史高碳出行加权参数作为代理，不是当前车辆实测。",
        },
        "carbon_note": "情景粗估（生命周期参考或历史参考，非实测），不可作为已完成减排",
    }
