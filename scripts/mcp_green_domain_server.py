# -*- coding: utf-8 -*-
r"""
Green Domain MCP Server —— 低碳生活领域增强 MCP 服务 (stdio JSON-RPC 2.0)

提供 5 个零外部付费依赖、严格可溯源的绿色低碳专属工具:
  1. tariff_calculator          — 全国重点省市居民阶梯电价 + 峰谷分时电价错峰省费测算
  2. subsidy_matcher            — 2025-2026 国家以旧换新（1级能效家电15%/上限1500元；新能源车报废12%/置换8%）匹配测算
  3. carbon_inclusive_estimator — 六大重点城市个人碳普惠减排量与积分权益折算（T/ACEF031-2022）
  4. ics_action_reminder        — 将 Gollwitzer If-Then 执行意图转化为标准 .ics 手机系统日历提醒
  5. ontology_reasoner          — 查询 Neo4j 企业级低碳本体知识库多跳推理路径（离线自动降级本地本体）
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import sys
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from knowledge.enterprise_ontology import (
    CARBON_PLATFORMS_CHINA,
    CITY_TO_PROVINCE,
    RESIDENTIAL_TARIFFS_2025,
    lookup_provincial_grid_factor,
    query_ontology_reasoning,
)
from agent.energy.policies import policy_validity_checker


def _resolve_province(city_or_province: str) -> str:
    txt = str(city_or_province or "北京").strip()
    for city, prov in CITY_TO_PROVINCE.items():
        if city in txt:
            return prov
    for prov in RESIDENTIAL_TARIFFS_2025:
        if prov in txt:
            return prov
    return "北京"


def _tariff_calculator(
    city: str = "北京",
    monthly_kwh: float = 260.0,
    valley_share: float = 0.35,
) -> Dict[str, Any]:
    prov = _resolve_province(city)
    cfg = RESIDENTIAL_TARIFFS_2025.get(prov, RESIDENTIAL_TARIFFS_2025["北京"])
    kwh = max(0.0, float(monthly_kwh))
    v_share = max(0.0, min(float(valley_share), 0.85))
    annual_kwh = kwh * 12.0

    # Tiered cost estimate (simplified annual/monthly transparent formula)
    if cfg["cycle"] == "annual":
        t1_lim, t2_lim = cfg["tier1_limit_kwh"], cfg["tier2_limit_kwh"]
        b1 = min(annual_kwh, t1_lim)
        b2 = max(0.0, min(annual_kwh, t2_lim) - t1_lim)
        b3 = max(0.0, annual_kwh - t2_lim)
        annual_flat = b1 * cfg["tier1_price"] + b2 * cfg["tier2_price"] + b3 * cfg["tier3_price"]
        tier_status = "第一档" if annual_kwh <= t1_lim else ("第二档" if annual_kwh <= t2_lim else "第三档")
    else:
        t1_lim, t2_lim = cfg["tier1_limit_kwh"], cfg["tier2_limit_kwh"]
        b1 = min(kwh, t1_lim)
        b2 = max(0.0, min(kwh, t2_lim) - t1_lim)
        b3 = max(0.0, kwh - t2_lim)
        annual_flat = 12.0 * (b1 * cfg["tier1_price"] + b2 * cfg["tier2_price"] + b3 * cfg["tier3_price"])
        tier_status = "第一档" if kwh <= t1_lim else ("第二档" if kwh <= t2_lim else "第三档")

    peak_p = float(cfg.get("tou_peak_price", cfg["tier1_price"]))
    valley_p = float(cfg.get("tou_valley_price", cfg["tier1_price"] * 0.6))
    annual_tou_base = annual_kwh * ((1.0 - v_share) * peak_p + v_share * valley_p)
    # Add tier surcharge delta above tier1
    surcharge = max(0.0, annual_flat - annual_kwh * cfg["tier1_price"])
    annual_tou = annual_tou_base + surcharge
    annual_diff = round(annual_flat - annual_tou, 2)

    grid = lookup_provincial_grid_factor(prov)
    annual_co2_kg = round(annual_kwh * grid["factor_kg_per_kwh"], 1)

    return {
        "province": prov,
        "monthly_kwh": round(kwh, 1),
        "annual_kwh": round(annual_kwh, 1),
        "tier_status": tier_status,
        "annual_flat_cny": round(annual_flat, 2),
        "annual_tou_cny": round(annual_tou, 2),
        "tou_estimated_saving_cny_year": annual_diff,
        "tou_recommended": annual_diff > 20.0,
        "tou_valley_window": cfg["tou_valley_window"],
        "tou_valley_price": valley_p,
        "grid_factor_kg_per_kwh": grid["factor_kg_per_kwh"],
        "estimated_annual_co2_kg": annual_co2_kg,
        "source_ref": f"{cfg['source']}；{grid['source_ref']}",
        "note": "为基于公开居民电价与用户假设谷段占比的情景测算，非电网账单实测值。",
    }


def _subsidy_matcher(
    category: str = "空调",
    price_cny: float = 4000.0,
    energy_grade: str = "1级",
    trade_in_mode: str = "appliance",
    purchase_date: str | None = None,
    jurisdiction: str = "全国",
    rule_version: str | None = None,
    eligibility_materials: Any = None,
) -> Dict[str, Any]:
    price = max(0.0, float(price_cny))
    cat = str(category or "").strip()
    mode = str(trade_in_mode or "appliance").strip().lower()
    src = "国家发改委、财政部《关于2026年实施大规模设备更新和消费品以旧换新政策的通知》（发改环资〔2025〕1745号）"

    if mode not in ("ev_scrap", "car_scrap", "scrap", "ev_replace", "car_replace", "replace"):
        if purchase_date is not None or rule_version is not None:
            checked = policy_validity_checker(
                purchase_date=purchase_date,
                jurisdiction=jurisdiction,
                category=cat,
                grade=energy_grade,
                price=price,
                rule_version=rule_version,
                eligibility_materials=eligibility_materials,
            )
            est = checked.get("rule_estimate_cny")
            checked["estimated_subsidy_cny"] = est if est is not None else 0.0
            checked["net_price_cny"] = (
                round(max(0.0, price - checked["certain_subsidy_cny"]), 2)
                if checked.get("certain_subsidy_cny")
                else round(price, 2)
            )
            return checked

    if mode in ("ev_scrap", "car_scrap", "scrap"):
        is_ev = any(k in cat for k in ("新能源", "纯电", "插混", "EV", "ev"))
        rate = 0.12 if is_ev else 0.10
        cap = 20000.0 if is_ev else 15000.0
        subsidy = round(min(price * rate, cap), 2)
        return {
            "eligible": True,
            "program": "汽车报废更新国补",
            "category": cat,
            "rate_pct": int(rate * 100),
            "cap_cny": cap,
            "estimated_subsidy_cny": subsidy,
            "certain_subsidy_cny": 0.0,
            "policy_state_code": "pending_verification",
            "policy_state_label": "待核验",
            "missing_reasons": ["missing_purchase_date", "unverified_eligibility_materials"],
            "net_price_cny": round(max(0.0, price - subsidy), 2),
            "source_ref": src,
            "updated_at": "2025-12-31",
        }
    if mode in ("ev_replace", "car_replace", "replace"):
        is_ev = any(k in cat for k in ("新能源", "纯电", "插混", "EV", "ev"))
        rate = 0.08 if is_ev else 0.06
        cap = 15000.0 if is_ev else 13000.0
        subsidy = round(min(price * rate, cap), 2)
        return {
            "eligible": True,
            "program": "汽车置换更新国补",
            "category": cat,
            "rate_pct": int(rate * 100),
            "cap_cny": cap,
            "estimated_subsidy_cny": subsidy,
            "certain_subsidy_cny": 0.0,
            "policy_state_code": "pending_verification",
            "policy_state_label": "待核验",
            "missing_reasons": ["missing_purchase_date", "unverified_eligibility_materials"],
            "net_price_cny": round(max(0.0, price - subsidy), 2),
            "source_ref": src,
            "updated_at": "2025-12-31",
        }

    covered = ("冰箱", "冰柜", "洗衣机", "洗烘", "电视", "空调", "电脑", "热水器", "壁挂炉")
    in_scope = any(k in cat for k in covered)
    grade_ok = "1" in str(energy_grade) or "一" in str(energy_grade)
    if not in_scope:
        return {
            "eligible": False,
            "reason": f"「{cat}」不在2026年全国统一6大类家电补贴清单（冰箱/洗衣机/电视/空调/电脑/热水器）内，请查阅地方自主拓展补贴。",
            "estimated_subsidy_cny": 0.0,
            "certain_subsidy_cny": 0.0,
            "rule_version": "2026",
            "policy_state_code": "pending_verification",
            "policy_state_label": "待核验",
            "missing_reasons": ["missing_purchase_date", "category_not_in_2026_national_scope"],
            "source_ref": src,
            "updated_at": "2025-12-31",
        }
    if not grade_ok:
        return {
            "eligible": False,
            "reason": "2026年全国统一政策限定补贴1级能效或1级水效绿色智能产品。",
            "estimated_subsidy_cny": 0.0,
            "certain_subsidy_cny": 0.0,
            "rule_version": "2026",
            "policy_state_code": "pending_verification",
            "policy_state_label": "待核验",
            "missing_reasons": ["missing_purchase_date", "energy_grade_not_tier_1"],
            "source_ref": src,
            "updated_at": "2025-12-31",
        }
    subsidy = round(min(price * 0.15, 1500.0), 2)
    return {
        "eligible": True,
        "program": "家电以旧换新1级能效国补（2026历史参考）",
        "rule_version": "2026",
        "category": cat,
        "energy_grade": "1级能效/水效",
        "rate_pct": 15,
        "cap_cny": 1500.0,
        "estimated_subsidy_cny": subsidy,
        "certain_subsidy_cny": 0.0,
        "policy_state_code": "pending_verification",
        "policy_state_label": "待核验",
        "missing_reasons": ["missing_purchase_date", "unverified_eligibility_materials"],
        "net_price_cny": round(max(0.0, price - subsidy), 2),
        "source_ref": src,
        "updated_at": "2025-12-31",
        "note": "未提供交易日期，按2026年规则作历史参考试算；跨年交易请使用 policy_validity_checker 核验有效年度与地区条件。",
    }


def _policy_validity_checker(
    purchase_date: str | None = None,
    jurisdiction: str = "全国",
    category: str = "",
    grade: str = "",
    price: float = 0.0,
    rule_version: str | None = None,
    eligibility_materials: Any = None,
) -> Dict[str, Any]:
    return policy_validity_checker(
        purchase_date=purchase_date,
        jurisdiction=jurisdiction,
        category=category,
        grade=grade,
        price=price,
        rule_version=rule_version,
        eligibility_materials=eligibility_materials,
    )


def _carbon_inclusive_estimator(
    city: str = "北京",
    transit_trips: int = 20,
    bus_trips: int = 10,
    bike_km: float = 15.0,
) -> Dict[str, Any]:
    matched_city = "北京"
    for c in CARBON_PLATFORMS_CHINA:
        if c in str(city or ""):
            matched_city = c
            break
    info = CARBON_PLATFORMS_CHINA[matched_city]
    t_g = max(0, int(transit_trips)) * info["transit_g"]
    b_g = max(0, int(bus_trips)) * info["bus_g"]
    k_g = round(max(0.0, float(bike_km)) * info["bike_g_per_km"], 1)
    total_g = round(t_g + b_g + k_g, 1)
    return {
        "city": matched_city,
        "platform": info["platform"],
        "rewards": info["rewards"],
        "breakdown_g": {"subway_g": t_g, "bus_g": b_g, "cycling_g": k_g},
        "total_credit_g": total_g,
        "total_credit_kg": round(total_g / 1000.0, 3),
        "methodology_ref": "T/ACEF031-2022 及地方碳普惠方法学参考值（最终以平台实时核发为准）",
    }


def _ics_action_reminder(
    title: str,
    if_cue: str,
    then_action: str,
    fallback_action: str = "",
    hour: int = 21,
    minute: int = 30,
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    start_dt = (now + timedelta(days=1)).replace(hour=max(0, min(int(hour), 23)), minute=max(0, min(int(minute), 59)), second=0, microsecond=0)
    end_dt = start_dt + timedelta(minutes=15)
    uid = f"green-agent-{int(now.timestamp())}@greenagent.top"
    desc = f"如果：{if_cue}\\n就：{then_action}" + (f"\\n遇阻退路：{fallback_action}" if fallback_action else "")
    ics = "\r\n".join([
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Green Agent//If-Then Action Closure//ZH",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{now.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART:{start_dt.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%SZ')}",
        f"SUMMARY:🌿 低碳微行动：{title}",
        f"DESCRIPTION:{desc}",
        "RRULE:FREQ=DAILY;COUNT=7",
        "END:VEVENT",
        "END:VCALENDAR",
        "",
    ])
    return {
        "filename": "green_action_if_then.ics",
        "mime_type": "text/calendar;charset=utf-8",
        "ics_content": ics,
        "summary": f"已生成 7 天 If-Then 日历提醒（{title}），可导入手机系统日历破除遗忘障碍。",
    }


def handle_request(request: Dict[str, Any]) -> Dict[str, Any] | None:
    method = request.get("method", "")
    req_id = request.get("id")
    params = request.get("params") or {}

    if req_id is None and method.startswith("notifications/"):
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "green-domain-mcp-server", "version": "2.0.0"},
                "capabilities": {"tools": {}},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "tariff_calculator",
                        "description": "测算中国重点省市居民阶梯电价与峰谷分时电价错峰省钱效益及对应电网碳排",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "city": {"type": "string", "default": "北京"},
                                "monthly_kwh": {"type": "number", "minimum": 0},
                                "valley_share": {"type": "number", "minimum": 0, "maximum": 0.85},
                            },
                        },
                    },
                    {
                        "name": "subsidy_matcher",
                        "description": "按年度规则匹配国家家电/汽车以旧换新补贴比例与上限；传入 purchase_date 时自动按版本化政策防跨年误用",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "category": {"type": "string"},
                                "price_cny": {"type": "number", "minimum": 0},
                                "energy_grade": {"type": "string", "default": "1级"},
                                "trade_in_mode": {"type": "string", "default": "appliance"},
                                "purchase_date": {"type": "string"},
                                "jurisdiction": {"type": "string", "default": "全国"},
                                "rule_version": {"type": "string"},
                                "eligibility_materials": {"type": ["object", "array"]},
                            },
                            "required": ["category", "price_cny"],
                        },
                    },
                    {
                        "name": "policy_validity_checker",
                        "description": "按交易日期、地区、品类、能效与资格材料校验2026/2027家电补贴规则有效性，阻断跨年过期规则误用",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "purchase_date": {"type": "string"},
                                "jurisdiction": {"type": "string", "default": "全国"},
                                "category": {"type": "string"},
                                "grade": {"type": "string"},
                                "price": {"type": "number", "minimum": 0},
                                "rule_version": {"type": "string"},
                                "eligibility_materials": {"type": ["object", "array"]},
                            },
                            "required": ["purchase_date", "category", "grade", "price"],
                        },
                    },
                    {
                        "name": "carbon_inclusive_estimator",
                        "description": "按北京/上海/广东/深圳/成都/武汉碳普惠方法学估算个人绿色出行碳积分与可兑换权益",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "city": {"type": "string", "default": "北京"},
                                "transit_trips": {"type": "integer", "minimum": 0},
                                "bus_trips": {"type": "integer", "minimum": 0},
                                "bike_km": {"type": "number", "minimum": 0},
                            },
                        },
                    },
                    {
                        "name": "ics_action_reminder",
                        "description": "将 Gollwitzer If-Then 执行意图转化为标准 .ics 日历提醒文件，帮助跨越遗忘障碍",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "if_cue": {"type": "string"},
                                "then_action": {"type": "string"},
                                "fallback_action": {"type": "string"},
                                "hour": {"type": "integer"},
                                "minute": {"type": "integer"},
                            },
                            "required": ["title", "if_cue", "then_action"],
                        },
                    },
                    {
                        "name": "ontology_reasoner",
                        "description": "查询 Neo4j 企业级低碳本体知识库多跳推理路径（排放因子/电价/补贴/天气安全/知行闭环）",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "query": {"type": "string"},
                                "region": {"type": "string"},
                                "stage": {"type": "string"},
                                "barrier": {"type": "string"},
                                "limit": {"type": "integer", "default": 5},
                            },
                            "required": ["query"],
                        },
                    },
                ]
            },
        }
    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        try:
            if name == "tariff_calculator":
                data = _tariff_calculator(**args)
            elif name == "subsidy_matcher":
                data = _subsidy_matcher(**args)
            elif name == "policy_validity_checker":
                data = _policy_validity_checker(**args)
            elif name == "carbon_inclusive_estimator":
                data = _carbon_inclusive_estimator(**args)
            elif name == "ics_action_reminder":
                data = _ics_action_reminder(**args)
            elif name == "ontology_reasoner":
                data = query_ontology_reasoning(
                    query=str(args.get("query") or ""),
                    region=args.get("region"),
                    stage=args.get("stage"),
                    barrier=args.get("barrier"),
                    limit=int(args.get("limit") or 5),
                )
            else:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {name}"}}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]},
            }
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": f"{type(exc).__name__}: {exc}"}}

    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown method: {method}"}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
