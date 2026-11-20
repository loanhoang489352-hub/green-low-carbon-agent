"""出行碳排证据边界与计划情景估算。

路线服务只提供距离、时长和路段，并不提供车辆能源类型、能耗、载客量等
活动数据。缺少这些数据时，以可追溯的历史参数计算明确标注的粗估情景，
不能称为当前全国统一因子或经核证减排。
"""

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
            result.append({"mode": "rail_conventional", "distance_km": None})
        if parts["taxi"]:
            result.append({"mode": "taxi", "distance_km": None})
    return result


def _route_scenario(route_type, distance_km, city, segments, occupancy=None):
    """情景粗估：优先全国平均（生命周期口径）交通参考因子，自驾/出租沿用历史代理。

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
    calculation_terms = []

    def term(mode, length, rate, boundary, divisor=1):
        return {"mode": mode, "distance_km": length, "factor": rate,
                "factor_unit": (national if boundary == national.get('boundary') else reference)["factor_unit"] if rate else 'kgCO2/person-km',
                "divisor": divisor, "emission_kg": length * rate / divisor,
                "boundary": boundary}

    # 模式 → (来源, 键)。公交/地铁/高铁/航空用全国平均生命周期参考；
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
            "geography": source["geography"],
            "reporting_year": source["reporting_year"],
            "historical_reference": historical,
            "geography_transfer": False,
            "requested_geography": city or "未提供",
        }

    def _base_assumptions(historical):
        if historical:
            return ["按每名乘客的一次计划出行计算，不代表实际行程或核证减排。",
                    "参考2018年北京交通参数（2020年公开项目文件），是历史情景，未校准当前车辆、能源结构与载客率。"]
        return ["按每名乘客的一次计划出行计算，不代表实际行程或核证减排。",
                "使用已注册交通参考因子（CO2e口径）；原始版本年份和地区适用性待复核，非现行部级统一因子，未校准当地车辆/载客率/能源结构。"]

    if route_type == "公交+地铁":
        # 分段求和：公交/地铁因子取全国平均（公交缺省按柴油，保守）。
        if any(not isinstance(part, dict) or part.get("mode") not in {"walk", "bus", "metro"}
               for part in (segments or [])):
            return None
        parts = segments or []
        complete = bool(parts) and all(part.get("distance_km") is not None for part in parts)
        try:
            lengths = [validate_nonnegative_amount(part.get("distance_km")) for part in parts] if complete else []
        except ValueError:
            lengths, complete = [], False
        seg_rates = {"walk": 0.0,
                     "bus": national_rates.get("bus_diesel", historical_rates["bus"]),
                     "metro": national_rates.get("metro", historical_rates["metro"])}
        if complete and abs(sum(lengths) - distance) <= max(.15, distance * .05):
            value = sum(length * seg_rates[part["mode"]] for length, part in zip(lengths, parts))
            low, high = value, value
            calculation_terms = [term(part["mode"], length, seg_rates[part["mode"]],
                                     DIRECT_OPERATION_BOUNDARY if part["mode"] == 'walk' else (national or reference)["boundary"])
                                 for length, part in zip(lengths, parts)]
            formula = "Σ(高德分段距离km × 全国平均步行/公交/地铁参考因子)"
            extra = "已按高德分段长度分别计算，步行段按直接运行0计，排除步行的生命周期排放；同一段备选公交线路只取一条；公交能源类型未知，参考柴油车情景，不能代表本线路实测。"
        else:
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
            assumptions.append("城际方式使用全国平均生命周期参考因子；实际因线路、车型、客座率而异。")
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
            "method": "segment_sum" if route_type == '公交+地铁' and calculation_terms else "composition_range" if route_type == '公交+地铁' else "distance_factor",
            "terms": calculation_terms, "result_kg": round(value, 4), "rounding_digits": 4,
            "covered_distance_km": sum(t['distance_km'] for t in calculation_terms) if calculation_terms else None,
            "distance_residual_km": distance - sum(t['distance_km'] for t in calculation_terms) if calculation_terms else None,
            "factor_version": source['version'], "source_url": source['source_url'],
            "evidence_status": "registered_reference_not_independently_verified" if source is national else "historical_document_reference",
            **({"corroborating_source_url": "https://zxd.catarc.org.cn/kfs/file/downportal?md5=f9720617a9321ebd31e5363d922a77b8",
                "corroborating_source_title": "汽车发动机制造企业温室气体排放核算与报告要求（2025年4月征求意见稿）",
                "corroborating_source_locator": "附录F表F.1，印刷页30 / PDF页33",
                "corroborating_note": "公交0.015、地铁0.04314可在该表核对；脚注引用CCG2022。此为旁证，不证明原注册2024版本，也不是已发布标准。"}
               if source is national and route_type in {'公交', '地铁', '公交+地铁'} else {}),
            "note": "因子版本为注册标识，不等于已核实发布年份。部分参考来源的年份/地区适用性仍待原文复核。" if source is national else "历史高碳出行加权参数作为代理，不是当前车辆实测。",
        },
        "carbon_note": "情景粗估（全国平均生命周期参考或历史参考，非实测）；不是碳信用或已完成减排",
    }
