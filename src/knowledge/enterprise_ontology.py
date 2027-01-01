"""Enterprise Low-Carbon Ontology Knowledge Graph v2 (Neo4j + Offline Deterministic Fallback).

Stores strictly provenance-backed, structured reasoning knowledge in Neo4j under
`managed_by = 'green-agent-ontology-v2'` (never mutating non-green-agent nodes):
  - Regional/Provincial 2023 Electricity Emission Factors (MEE/NBS Notice [2025]47) & 2024 LCA Factor
  - Residential Tiered & Time-of-Use (TOU) Tariffs (Beijing, Shanghai, Guangdong, Jiangsu, Zhejiang, Sichuan)
  - 2025-2026 National Trade-In Subsidies (NDRC [2025]1745)
  - Appliance Efficiency Standards (GB 12021.2-2025, GB 21455, Air-Source Heat Pump COP)
  - China Transport Emission Factors (gCO2/pkm) & Extreme Weather Hard Constraints
  - City Carbon-Inclusive Platforms (Beijing, Shanghai, Guangdong, Shenzhen, Chengdu, Wuhan)
  - Behavioral Science Causal Graph (TTM 5-Stage -> Scaffold; 6 Barriers -> Mitigation; Gollwitzer If-Then)

Supports multi-hop reasoning queries over live Neo4j HTTP API (7474) with automatic
zero-latency offline deterministic graph fallback when Neo4j is unreachable or unconfigured.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import logging
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

ENTERPRISE_MANAGED_BY = "green-agent-ontology-v2"
ENTERPRISE_VERSION = "2.5.0"


@dataclass(frozen=True)
class EnterpriseEntity:
    id: str
    name: str
    entity_type: str
    domain: str
    properties: Dict[str, Any]
    source_ref: str
    authority_tier: str
    valid_from: str = "2024-01-01"


@dataclass(frozen=True)
class EnterpriseRelation:
    source_id: str
    relation: str
    target_id: str
    domain: str
    summary: str
    properties: Dict[str, Any]
    source_ref: str
    authority_tier: str


# ---------------------------------------------------------------------------
# Authoritative Structured Reasoning Knowledge Graph (v2.0)
# ---------------------------------------------------------------------------

PROVINCIAL_GRID_FACTORS_2023: Dict[str, Tuple[float, str]] = {
    "全国": (0.5306, "全国"),
    "北京": (0.5554, "华北"),
    "天津": (0.6796, "华北"),
    "河北": (0.6516, "华北"),
    "山西": (0.6634, "华北"),
    "内蒙古": (0.6479, "华北"),
    "辽宁": (0.4878, "东北"),
    "吉林": (0.4671, "东北"),
    "黑龙江": (0.5229, "东北"),
    "上海": (0.5737, "华东"),
    "江苏": (0.5827, "华东"),
    "浙江": (0.4974, "华东"),
    "安徽": (0.6553, "华东"),
    "福建": (0.4211, "华东"),
    "江西": (0.5836, "华东"),
    "山东": (0.6191, "华东"),
    "河南": (0.5897, "华中"),
    "湖北": (0.4044, "华中"),
    "湖南": (0.4976, "华中"),
    "广东": (0.4419, "南方"),
    "广西": (0.4476, "南方"),
    "海南": (0.3648, "南方"),
    "重庆": (0.5581, "西南"),
    "四川": (0.1564, "西南"),
    "贵州": (0.5683, "南方"),
    "云南": (0.1333, "南方"),
    "陕西": (0.6335, "西北"),
    "甘肃": (0.4471, "西北"),
    "青海": (0.1796, "西北"),
    "宁夏": (0.6187, "西北"),
    "新疆": (0.6021, "西北"),
}

REGIONAL_GRID_FACTORS_2023: Dict[str, float] = {
    "华北": 0.6361,
    "东北": 0.5122,
    "华东": 0.5500,
    "华中": 0.5271,
    "西北": 0.5543,
    "南方": 0.4042,
    "西南": 0.2472,
}

CITY_TO_PROVINCE: Dict[str, str] = {
    "北京": "北京", "上海": "上海", "天津": "天津", "重庆": "重庆",
    "广州": "广东", "深圳": "广东", "佛山": "广东", "东莞": "广东",
    "南京": "江苏", "苏州": "江苏", "无锡": "江苏",
    "杭州": "浙江", "宁波": "浙江", "温州": "浙江",
    "成都": "四川", "绵阳": "四川",
    "武汉": "湖北", "长沙": "湖南", "合肥": "安徽", "郑州": "河南",
    "西安": "陕西", "济南": "山东", "青岛": "山东", "厦门": "福建", "福州": "福建",
    "昆明": "云南", "贵阳": "贵州", "沈阳": "辽宁", "哈尔滨": "黑龙江", "长春": "吉林",
}

RESIDENTIAL_TARIFFS_2025: Dict[str, Dict[str, Any]] = {
    "北京": {
        "cycle": "annual", "tier1_limit_kwh": 2880, "tier1_price": 0.4883,
        "tier2_limit_kwh": 4800, "tier2_price": 0.5383, "tier3_price": 0.7883,
        "tou_peak_price": 0.4883, "tou_valley_price": 0.30,
        "tou_valley_window": "23:00-07:00", "tou_peak_window": "10:00-15:00, 18:00-21:00",
        "source": "北京市发改委居民阶梯与分时电价标准",
    },
    "上海": {
        "cycle": "annual", "tier1_limit_kwh": 3120, "tier1_price": 0.6170,
        "tier2_limit_kwh": 4800, "tier2_price": 0.6670, "tier3_price": 0.9170,
        "tou_peak_price": 0.6670, "tou_valley_price": 0.3670,
        "tou_valley_window": "22:00-06:00", "tou_peak_window": "06:00-22:00",
        "source": "上海市发改委居民阶梯与峰谷电价标准",
    },
    "广东": {
        "cycle": "monthly_seasonal", "tier1_limit_kwh": 260, "tier1_price": 0.59,
        "tier2_limit_kwh": 600, "tier2_price": 0.64, "tier3_price": 0.89,
        "tou_peak_price": 1.11, "tou_flat_price": 0.65, "tou_valley_price": 0.25,
        "tou_valley_window": "00:00-08:00", "tou_peak_window": "10:00-12:00, 14:00-19:00",
        "source": "广东省发改委居民阶梯与深圳/广州峰谷参考标准",
    },
    "江苏": {
        "cycle": "annual", "tier1_limit_kwh": 2760, "tier1_price": 0.5283,
        "tier2_limit_kwh": 4800, "tier2_price": 0.5783, "tier3_price": 0.8283,
        "tou_peak_price": 0.5583, "tou_valley_price": 0.3583,
        "tou_valley_window": "21:00-08:00", "tou_peak_window": "08:00-21:00",
        "source": "江苏省发改委居民阶梯与峰谷分时电价标准",
    },
    "浙江": {
        "cycle": "annual", "tier1_limit_kwh": 2760, "tier1_price": 0.5380,
        "tier2_limit_kwh": 4800, "tier2_price": 0.5880, "tier3_price": 0.8380,
        "tou_peak_price": 0.5680, "tou_valley_price": 0.2880,
        "tou_valley_window": "22:00-08:00", "tou_peak_window": "08:00-22:00",
        "source": "浙江省发改委居民阶梯与峰谷分时电价标准",
    },
    "四川": {
        "cycle": "monthly", "tier1_limit_kwh": 180, "tier1_price": 0.5224,
        "tier2_limit_kwh": 280, "tier2_price": 0.6224, "tier3_price": 0.8224,
        "tou_peak_price": 0.62, "tou_valley_price": 0.35,
        "tou_valley_window": "23:00-07:00", "tou_peak_window": "07:00-23:00",
        "source": "四川省发改委居民阶梯电价参考标准",
    },
    "天津": {
        "cycle": "annual", "tier1_limit_kwh": 2640, "tier1_price": 0.49,
        "tier2_limit_kwh": 4800, "tier2_price": 0.54, "tier3_price": 0.79,
        "tou_peak_price": 0.52, "tou_valley_price": 0.31,
        "tou_valley_window": "22:00-06:00", "tou_peak_window": "06:00-22:00",
        "source": "天津市发改委居民阶梯与分时电价标准",
    },
    "重庆": {
        "cycle": "annual", "tier1_limit_kwh": 2400, "tier1_price": 0.52,
        "tier2_limit_kwh": 4800, "tier2_price": 0.57, "tier3_price": 0.82,
        "tou_peak_price": 0.62, "tou_valley_price": 0.34,
        "tou_valley_window": "22:00-06:00", "tou_peak_window": "11:00-17:00, 20:00-22:00",
        "source": "重庆市发改委居民阶梯与分时电价标准",
    },
    "湖北": {
        "cycle": "annual", "tier1_limit_kwh": 2160, "tier1_price": 0.558,
        "tier2_limit_kwh": 4800, "tier2_price": 0.608, "tier3_price": 0.858,
        "tou_peak_price": 0.658, "tou_valley_price": 0.408,
        "tou_valley_window": "22:00-06:00", "tou_peak_window": "18:00-22:00",
        "source": "湖北省发改委居民阶梯与分时电价标准",
    },
    "陕西": {
        "cycle": "annual", "tier1_limit_kwh": 2160, "tier1_price": 0.4983,
        "tier2_limit_kwh": 4200, "tier2_price": 0.5483, "tier3_price": 0.7983,
        "tou_peak_price": 0.5483, "tou_valley_price": 0.2983,
        "tou_valley_window": "23:00-07:00", "tou_peak_window": "07:00-23:00",
        "source": "陕西省发改委居民阶梯与分时电价标准",
    },
    "山东": {
        "cycle": "annual", "tier1_limit_kwh": 2520, "tier1_price": 0.5469,
        "tier2_limit_kwh": 4800, "tier2_price": 0.5969, "tier3_price": 0.8469,
        "tou_peak_price": 0.5769, "tou_valley_price": 0.3769,
        "tou_valley_window": "22:00-08:00", "tou_peak_window": "08:00-22:00",
        "source": "山东省发改委居民阶梯与峰谷分时电价标准",
    },
    "湖南": {
        "cycle": "annual", "tier1_limit_kwh": 2400, "tier1_price": 0.588,
        "tier2_limit_kwh": 4200, "tier2_price": 0.638, "tier3_price": 0.888,
        "tou_peak_price": 0.688, "tou_valley_price": 0.488,
        "tou_valley_window": "22:00-06:00", "tou_peak_window": "18:00-22:00",
        "source": "湖南省发改委居民阶梯与分时电价标准",
    },
    "安徽": {
        "cycle": "annual", "tier1_limit_kwh": 2160, "tier1_price": 0.5653,
        "tier2_limit_kwh": 4200, "tier2_price": 0.6153, "tier3_price": 0.8653,
        "tou_peak_price": 0.5953, "tou_valley_price": 0.3153,
        "tou_valley_window": "22:00-08:00", "tou_peak_window": "08:00-22:00",
        "source": "安徽省发改委居民阶梯与峰谷分时电价标准",
    },
    "河南": {
        "cycle": "annual", "tier1_limit_kwh": 2160, "tier1_price": 0.56,
        "tier2_limit_kwh": 3120, "tier2_price": 0.61, "tier3_price": 0.86,
        "tou_peak_price": 0.59, "tou_valley_price": 0.44,
        "tou_valley_window": "22:00-08:00", "tou_peak_window": "08:00-22:00",
        "source": "河南省发改委居民阶梯与分时电价标准",
    },
    "福建": {
        "cycle": "monthly", "tier1_limit_kwh": 230, "tier1_price": 0.4983,
        "tier2_limit_kwh": 420, "tier2_price": 0.5483, "tier3_price": 0.7983,
        "tou_peak_price": 0.5283, "tou_valley_price": 0.2983,
        "tou_valley_window": "22:00-08:00", "tou_peak_window": "08:00-22:00",
        "source": "福建省发改委居民阶梯与峰谷分时电价标准",
    },
}

CPCD_LIFESTYLE_LCA_CHINA: Dict[str, Dict[str, Any]] = {
    "牛肉": {"low": 25.0, "high": 60.0, "unit": "kgCO2e/kg", "alt": "禽肉或豆制品", "note": "反刍动物肠道发酵占比高"},
    "猪肉": {"low": 6.0, "high": 12.0, "unit": "kgCO2e/kg", "alt": "鸡肉或豆腐", "note": "中国居民常见肉类参考区间"},
    "禽肉鸡蛋": {"low": 3.0, "high": 6.0, "unit": "kgCO2e/kg", "alt": "豆制品", "note": "较低碳动物蛋白来源"},
    "豆制品": {"low": 1.0, "high": 3.0, "unit": "kgCO2e/kg", "alt": "", "note": "高性价比低碳植物蛋白"},
    "纯棉T恤": {"low": 5.0, "high": 10.0, "unit": "kgCO2e/件", "alt": "延长穿着周期或二手", "note": "纺织印染阶段能耗较高"},
    "牛仔裤": {"low": 20.0, "high": 33.0, "unit": "kgCO2e/条", "alt": "多穿1倍降摊销40%+", "note": "水洗与棉纺全生命周期排放"},
    "智能手机": {"low": 50.0, "high": 80.0, "unit": "kgCO2e/台", "alt": "换电池延寿1-2年", "note": "生产制造阶段占75%以上"},
}

TRANSPORT_FACTORS_PKM: Dict[str, Dict[str, Any]] = {
    "步行": {"low": 0.0, "high": 0.0, "unit": "gCO2/pkm", "note": "直接运行零排放；≤500m默认优先"},
    "骑行": {"low": 0.0, "high": 0.0, "unit": "gCO2/pkm", "note": "直接运行零排放；碳普惠约40g/km"},
    "地铁": {"low": 20.0, "high": 40.0, "unit": "gCO2/pkm", "note": "电力牵引，依赖电网因子与满载率；碳普惠约170g/人次"},
    "高铁": {"low": 25.0, "high": 35.0, "unit": "gCO2/pkm", "note": "牵引约25、全过程约30.5；约为民航1/3.6-1/3.9"},
    "纯电动公交": {"low": 20.0, "high": 40.0, "unit": "gCO2/pkm", "note": "城市纯电公交；碳普惠约150g/人次"},
    "燃油公交": {"low": 50.0, "high": 80.0, "unit": "gCO2/pkm", "note": "传统燃油/燃气公交参考区间"},
    "纯电动汽车": {"low": 50.0, "high": 85.0, "unit": "gCO2/pkm", "note": "百公里电耗×当地电网因子÷载客数"},
    "民航": {"low": 100.0, "high": 115.0, "unit": "gCO2/pkm", "note": "纯飞行~95，全过程~108-113"},
    "燃油私家车": {"low": 130.0, "high": 200.0, "unit": "gCO2/pkm", "note": "单人驾乘碳排最高，拼车可线性摊薄"},
}

CARBON_PLATFORMS_CHINA: Dict[str, Dict[str, Any]] = {
    "北京": {"platform": "北京绿色生活季 / MaaS出行绿动全城", "rewards": "地铁卡、骑行卡、停车券、商超券", "transit_g": 170, "bus_g": 150, "bike_g_per_km": 40},
    "上海": {"platform": "上海碳普惠总平台（个人碳账户）", "rewards": "数字红包、现金券、商超权益", "transit_g": 170, "bus_g": 150, "bike_g_per_km": 40},
    "广东": {"platform": "广东省/广州市碳普惠平台（PHCER）", "rewards": "生活优惠、碳普惠商城兑换", "transit_g": 170, "bus_g": 150, "bike_g_per_km": 40},
    "深圳": {"platform": "深碳通 / 低碳星球 / 深圳通全民碳路", "rewards": "地铁券、礼品、红树林蓝碳公益金", "transit_g": 170, "bus_g": 150, "bike_g_per_km": 40},
    "成都": {"platform": "碳惠天府绿色公益平台", "rewards": "绿色消费券、商户代金券", "transit_g": 170, "bus_g": 150, "bike_g_per_km": 40},
    "武汉": {"platform": "武碳江湖（武汉碳普惠）", "rewards": "打车券、购物券、个人碳积分抵扣贷款利息", "transit_g": 170, "bus_g": 150, "bike_g_per_km": 40},
}


def build_enterprise_graph() -> Tuple[List[EnterpriseEntity], List[EnterpriseRelation]]:
    """Construct the complete deterministic Enterprise Low-Carbon Ontology v2 graph."""
    entities: Dict[str, EnterpriseEntity] = {}
    relations: List[EnterpriseRelation] = []

    def add_e(eid: str, name: str, etype: str, domain: str, props: Dict[str, Any], src: str, tier: str = "A"):
        entities[eid] = EnterpriseEntity(
            id=eid, name=name, entity_type=etype, domain=domain,
            properties=props, source_ref=src, authority_tier=tier,
        )

    def add_r(s: str, rel: str, t: str, domain: str, summary: str, props: Dict[str, Any], src: str, tier: str = "A"):
        relations.append(EnterpriseRelation(
            source_id=s, relation=rel, target_id=t, domain=domain,
            summary=summary, properties=props, source_ref=src, authority_tier=tier,
        ))

    # 1. Provincial & Regional 2023 Grid Factors
    mee_src = "生态环境部、国家统计局公告〔2025〕47号（2023年电力二氧化碳排放因子）"
    add_e("evidence:mee_2025_47", "公告2025第47号", "evidence", "energy",
          {"year": 2023, "national_avg_kg_per_kwh": 0.5306, "lca_2024_kg_per_kwh": 0.5777}, mee_src, "A")
    for region, val in REGIONAL_GRID_FACTORS_2023.items():
        rid = f"location:{region}"
        fid = f"metric:grid_factor_2023_{region}"
        add_e(rid, region, "location", "energy", {"scope": "regional_grid"}, mee_src, "A")
        add_e(fid, f"{region}区域电网2023排放因子", "metric", "energy",
              {"value": val, "unit": "kgCO2/kWh", "year": 2023}, mee_src, "A")
        add_r(rid, "has_factor", fid, "energy", f"{region}区域电网2023年电力平均排放因子为 {val} kgCO2/kWh",
              {"value": val, "unit": "kgCO2/kWh", "year": 2023}, mee_src, "A")
        add_r(fid, "supported_by", "evidence:mee_2025_47", "energy", f"{region}区域因子依据{mee_src}", {}, mee_src, "A")

    for prov, (val, region) in PROVINCIAL_GRID_FACTORS_2023.items():
        pid = f"location:{prov}"
        fid = f"metric:grid_factor_2023_{prov}"
        add_e(pid, prov, "location", "energy", {"region_grid": region}, mee_src, "A")
        add_e(fid, f"{prov}2023电力排放因子", "metric", "energy",
              {"value": val, "unit": "kgCO2/kWh", "year": 2023, "region_grid": region}, mee_src, "A")
        add_r(pid, "has_factor", fid, "energy", f"{prov}2023年电力平均二氧化碳排放因子为 {val} kgCO2/kWh（所属{region}电网）",
              {"value": val, "unit": "kgCO2/kWh", "year": 2023}, mee_src, "A")

    # 2. Residential Tiered & TOU Tariffs
    for prov, cfg in RESIDENTIAL_TARIFFS_2025.items():
        pid = f"location:{prov}"
        tid = f"policy:tariff_{prov}"
        add_e(tid, f"{prov}居民阶梯与峰谷电价", "policy", "energy", cfg, cfg["source"], "A")
        add_r(pid, "has_tariff_policy", tid, "energy",
              f"{prov}居民一档电价 {cfg['tier1_price']} 元/kWh（上限 {cfg['tier1_limit_kwh']} kWh），低谷时段 {cfg['tou_valley_window']} 约 {cfg['tou_valley_price']} 元/kWh",
              {"tier1_price": cfg["tier1_price"], "tou_valley_price": cfg["tou_valley_price"]}, cfg["source"], "A")

    # 3. 2025-2026 National Trade-In Subsidies & Standards
    sub_src = "国家发改委、财政部《关于2026年实施大规模设备更新和消费品以旧换新政策的通知》（发改环资〔2025〕1745号）"
    add_e("policy:trade_in_appliance_2026", "家电以旧换新1级能效15%国补", "policy", "policy",
          {"rate_pct": 15, "cap_cny": 1500, "energy_grade_required": "1级能效/1级水效"}, sub_src, "A")
    add_e("policy:trade_in_ev_2026", "新能源乘用车以旧换新国补", "policy", "policy",
          {"scrap_rate_pct": 12, "scrap_cap_cny": 20000, "replace_rate_pct": 8, "replace_cap_cny": 15000}, sub_src, "A")
    add_e("policy:gb_12021_2_2025", "GB 12021.2-2025 冰箱能效新国标", "policy", "energy",
          {"effective_date": "2026-06-01", "500L_grade1_kwh_day": 0.55, "smart_grid_response": True},
          "市场监管总局 GB 12021.2-2025", "A")
    add_e("policy:v2g_pilot_2025", "车网互动V2G规模化试点政策", "policy", "energy",
          {"pilot_cities": 9, "pilot_projects": 30}, "发改办能源〔2024〕718号", "A")

    for dev_name, dev_id in [
        ("冰箱", "device:冰箱"), ("空调", "device:空调"), ("热水器", "device:热水器"),
        ("洗衣机", "device:洗衣机"), ("空气源热泵", "device:空气源热泵"), ("充电桩", "device:充电桩"),
    ]:
        add_e(dev_id, dev_name, "household_device", "energy", {}, sub_src, "A")
        if dev_name in ("冰箱", "空调", "热水器", "洗衣机"):
            add_r(dev_id, "qualifies_for_subsidy", "policy:trade_in_appliance_2026", "policy",
                  f"选购1级能效{dev_name}可享2025–2026国家以旧换新 15% 补贴（单件上限1500元）",
                  {"rate_pct": 15, "cap_cny": 1500}, sub_src, "A")
    add_r("device:冰箱", "improves_efficiency_of", "policy:gb_12021_2_2025", "energy",
          "GB 12021.2-2025（2026年6月实施）将500L一级冰箱日耗电收紧至约0.55 kWh/天并引入智能电网响应",
          {"kwh_per_day": 0.55}, "市场监管总局 GB 12021.2-2025", "A")
    add_r("device:空气源热泵", "replaces", "device:热水器", "energy",
          "空气源热泵热水器 COP≈3.0–4.5，相比传统电热水器（COP≈1.0）节电约70%，相比传统燃气节能50%+",
          {"cop_low": 3.0, "cop_high": 4.5}, "国家能效标准与热泵工程参数", "B")
    add_r("device:充电桩", "co_benefits", "policy:v2g_pilot_2025", "energy",
          "家用慢充桩配合居民峰谷电价谷段充电可降费50%–70%，试点社区支持V2G车网互动获取价差收益",
          {}, "发改办能源〔2024〕718号", "A")

    # 4. Transport Emission Factors & Weather Safety Constraints
    tr_src = "生态环境部核算指南与北京交通大学/清华大学中国客运碳排参考区间"
    for mode, info in TRANSPORT_FACTORS_PKM.items():
        mid = f"transport:{mode}"
        fid = f"metric:transport_factor_{mode}"
        add_e(mid, mode, "transport_mode", "travel", info, tr_src, "B")
        add_e(fid, f"{mode}人公里排放因子", "metric", "travel", info, tr_src, "B")
        add_r(mid, "has_factor", fid, "travel",
              f"{mode}人公里碳排放参考区间 {info['low']}–{info['high']} {info['unit']}（{info['note']}）",
              info, tr_src, "B")
    add_r("transport:纯电动汽车", "qualifies_for_subsidy", "policy:trade_in_ev_2026", "policy",
          "报废旧车购新能源乘用车补贴12%（上限2万元），置换更新补贴8%（上限1.5万元）",
          {"scrap_cap_cny": 20000, "replace_cap_cny": 15000}, sub_src, "A")
    add_r("transport:高铁", "replaces", "transport:民航", "travel",
          "1000公里以内直达线路高铁（25–35 gCO2/pkm）替代民航（100–115 gCO2/pkm）可降碳约72%–74%",
          {"ratio_min": 3.6, "ratio_max": 3.9}, tr_src, "B")
    add_r("transport:地铁", "replaces", "transport:燃油私家车", "travel",
          "城市通勤地铁（20–40 gCO2/pkm）替代燃油私家车（130–200+ gCO2/pkm）可显著降低人公里碳排并积累碳普惠积分",
          {}, tr_src, "B")

    for wx in ("大雨", "暴雨", "雷暴", "冰雪", "严寒", "大风", "高温"):
        wid = f"weather:{wx}"
        add_e(wid, wx, "weather_condition", "travel", {"hard_safety_gate": True}, "气候安全出行硬守卫规范（含严寒≤0°C与大风≥38km/h）", "A")
        add_r(wid, "conflicts_with", "transport:骑行", "travel",
              f"实时气象出现{wx}时触发安全硬守卫，禁止将露天骑行设为首选，应自动切换地铁/公交",
              {"gate": "G1_weather_safety"}, "气候安全出行硬守卫规范（含严寒≤0°C与大风≥38km/h）", "A")

    # 4b. CPCD Lifestyle Product LCA & Winter Space Heating Comparison
    cpcd_src = "CPCD 2.0 / CPCD.2026 中国产品全生命周期温室气体排放系数库（ISO 14067）"
    for item_name, lca in CPCD_LIFESTYLE_LCA_CHINA.items():
        iid = f"product:{item_name}"
        add_e(iid, item_name, "lifestyle_product", "lifestyle", lca, cpcd_src, "A")
        add_r(iid, "has_factor", "evidence:mee_2025_47", "lifestyle",
              f"{item_name}全生命周期碳足迹参考区间 {lca['low']}–{lca['high']} {lca['unit']}（{lca['note']}）",
              lca, cpcd_src, "A")
    add_e("device:纯电阻电暖器", "纯电阻电暖器（小太阳/油汀）", "household_device", "energy", {"cop": 1.0}, "国家能效标准 GB 21455/29541", "A")
    add_r("device:空调", "replaces", "device:纯电阻电暖器", "energy",
          "冬季非集中供暖区采用一级变频空调制热（COP≈2.5–3.8）替代纯电阻电暖器（COP=1.0）可省电60%–70%",
          {"cop_low": 2.5, "cop_high": 3.8}, "国家能效标准 GB 21455-2019", "A")

    # 5. City Carbon-Inclusive Platforms
    cp_src = "T/ACEF031-2022 与各省市碳普惠平台管理办法（2024–2025）"
    for city, info in CARBON_PLATFORMS_CHINA.items():
        cid = f"platform:{city}"
        lid = f"location:{city}"
        if lid not in entities:
            add_e(lid, city, "location", "policy", {}, cp_src, "B")
        add_e(cid, info["platform"], "carbon_platform", "policy", info, cp_src, "B")
        add_r(cid, "valid_in", lid, "policy",
              f"{city}居民可通过「{info['platform']}」记录地铁({info['transit_g']}g/次)/公交({info['bus_g']}g/次)/骑行({info['bike_g_per_km']}g/km)减排并兑换：{info['rewards']}",
              info, cp_src, "B")

    # 6. Behavioral Science Intention-Behavior Gap Causal Graph
    beh_src = "TPB(Ajzen) / TTM(Prochaska) / COM-B(Michie) / If-Then(Gollwitzer, d≈0.65)"
    stage_scaffolds = [
        ("无意向", "认知重构", "零门槛个人化切入点与直观省钱/省心对比，不施压承诺"),
        ("意向", "透明权衡", "公开省钱/减碳/舒适/麻烦四维效用对比，降低首次选择后悔"),
        ("准备", "If-Then执行意图", "生成情境触发式「如果X—就Y」微计划与遇阻退路（元分析效应量 d≈0.65），支持导出.ics日历"),
        ("行动", "排障降摩擦", "诊断执行阻力（舒适/家人/遗忘/临时障碍），切换降幅替代动作维持节律"),
        ("维持", "自主巩固", "强化用户自主掌控感、防反弹并按 Beta-Bernoulli 能力阶梯解锁进阶项"),
    ]
    for st, sc, desc in stage_scaffolds:
        sid = f"stage:{st}"
        scid = f"scaffold:{sc}"
        add_e(sid, st, "behavior_stage", "behavior", {"framework": "TTM"}, beh_src, "B")
        add_e(scid, sc, "intervention_scaffold", "behavior", {"description": desc}, beh_src, "B")
        add_r(sid, "triggers_in_stage", scid, "behavior", f"TTM「{st}」阶段优先投放「{sc}」支架：{desc}",
              {"stage": st, "scaffold": sc}, beh_src, "B")

    barrier_mitigations = [
        ("舒适阻力", "软降权保留池", "不硬删高收益候选，改用热舒适软降权，将零舒适损失项（洗滤网/断待机/满载洗）置顶，同时允许降幅微调"),
        ("家人反对", "排障降摩擦", "自动提升个人可独立完成行动（个人插排、个人淋浴、个人通勤），零家庭协同冲突"),
        ("容易遗忘", "习惯叠加", "将微动作锚定至既有日常触发事件（如睡前关主灯时顺手按电视插排）并配合If-Then日历提醒"),
        ("临时障碍", "弹性打卡", "写入有时效/条件作用域约束（如本周出差/今日下雨），到期自动恢复且不计入失败"),
        ("硬件不支持", "认知重构", "更新客观事实账本F（如租房/无阳台），自动过滤硬件改造项仅保留零成本习惯调整"),
        ("已有习惯", "自主巩固", "回填既有习惯基线B0不再重复推荐，肯定既有行为并引导下一阶梯高潜力动作"),
    ]
    for bar, sc, desc in barrier_mitigations:
        bid = f"barrier:{bar}"
        scid = f"scaffold:{sc}"
        if scid not in entities:
            add_e(scid, sc, "intervention_scaffold", "behavior", {"description": desc}, beh_src, "B")
        add_e(bid, bar, "behavior_barrier", "behavior", {"framework": "COM-B"}, beh_src, "B")
        add_r(scid, "mitigates_barrier", bid, "behavior", f"针对「{bar}」，触发「{sc}」闭环机制：{desc}",
              {"barrier": bar, "scaffold": sc}, beh_src, "B")

    return list(entities.values()), relations


_UPSERT_ENTITIES = """UNWIND $rows AS row
MERGE (n:EnterpriseOntologyNode {id: row.id})
SET n.name = row.name,
    n.entity_type = row.entity_type,
    n.domain = row.domain,
    n.properties_json = row.properties_json,
    n.source_ref = row.source_ref,
    n.authority_tier = row.authority_tier,
    n.valid_from = row.valid_from,
    n.managed_by = $managed_by,
    n.ontology_version = $version"""

_UPSERT_RELATIONS = """UNWIND $rows AS row
MATCH (a:EnterpriseOntologyNode {id: row.source_id, managed_by: $managed_by})
MATCH (b:EnterpriseOntologyNode {id: row.target_id, managed_by: $managed_by})
MERGE (a)-[r:ONTOLOGY_REASONING_EDGE {managed_by: $managed_by, relation: row.relation, target_id: row.target_id}]->(b)
SET r.domain = row.domain,
    r.summary = row.summary,
    r.properties_json = row.properties_json,
    r.source_ref = row.source_ref,
    r.authority_tier = row.authority_tier,
    r.ontology_version = $version"""

_PRUNE_STALE_ENTITIES = """MATCH (n:EnterpriseOntologyNode {managed_by: $managed_by})
WHERE NOT n.id IN $ids
DETACH DELETE n"""

_QUERY_REASONING_CYPHER = """MATCH (a:EnterpriseOntologyNode {managed_by: $managed_by})-[r:ONTOLOGY_REASONING_EDGE {managed_by: $managed_by}]->(b:EnterpriseOntologyNode {managed_by: $managed_by})
WITH a, r, b,
     reduce(s = 0, kw IN $keywords |
       s + CASE WHEN a.name CONTAINS kw OR b.name CONTAINS kw THEN 3
                WHEN r.summary CONTAINS kw OR r.relation CONTAINS kw THEN 1
                ELSE 0 END) AS score
WHERE score > 0
RETURN a.id AS source_id, a.name AS source_name, a.entity_type AS source_type,
       r.relation AS relation, b.id AS target_id, b.name AS target_name, b.entity_type AS target_type,
       r.domain AS domain, r.summary AS summary, r.source_ref AS source_ref, r.authority_tier AS authority_tier
ORDER BY score DESC, r.authority_tier ASC, a.id ASC
LIMIT $limit"""


def project_enterprise_ontology(client) -> Dict[str, Any]:
    """Upsert the structured Enterprise Low-Carbon Ontology v2 graph into Neo4j cleanly."""
    import json

    entities, relations = build_enterprise_graph()
    e_rows = [
        {
            "id": e.id,
            "name": e.name,
            "entity_type": e.entity_type,
            "domain": e.domain,
            "properties_json": json.dumps(e.properties, ensure_ascii=False, separators=(",", ":")),
            "source_ref": e.source_ref,
            "authority_tier": e.authority_tier,
            "valid_from": e.valid_from,
        }
        for e in entities
    ]
    r_rows = [
        {
            "source_id": r.source_id,
            "relation": r.relation,
            "target_id": r.target_id,
            "domain": r.domain,
            "summary": r.summary,
            "properties_json": json.dumps(r.properties, ensure_ascii=False, separators=(",", ":")),
            "source_ref": r.source_ref,
            "authority_tier": r.authority_tier,
        }
        for r in relations
    ]
    for i in range(0, len(e_rows), 50):
        client.run(_UPSERT_ENTITIES, {
            "rows": e_rows[i:i + 50],
            "managed_by": ENTERPRISE_MANAGED_BY,
            "version": ENTERPRISE_VERSION,
        })
    for i in range(0, len(r_rows), 50):
        client.run(_UPSERT_RELATIONS, {
            "rows": r_rows[i:i + 50],
            "managed_by": ENTERPRISE_MANAGED_BY,
            "version": ENTERPRISE_VERSION,
        })
    client.run(_PRUNE_STALE_ENTITIES, {
        "managed_by": ENTERPRISE_MANAGED_BY,
        "ids": [e.id for e in entities],
    })
    return {
        "managed_by": ENTERPRISE_MANAGED_BY,
        "ontology_version": ENTERPRISE_VERSION,
        "enterprise_entities": len(entities),
        "enterprise_relations": len(relations),
    }


def _extract_reasoning_keywords(
    query: str,
    *,
    region: Optional[str] = None,
    stage: Optional[str] = None,
    barrier: Optional[str] = None,
) -> List[str]:
    text = str(query or "")
    kws: List[str] = []
    # Resolve city -> province
    for city, prov in CITY_TO_PROVINCE.items():
        if city in text or (region and city in str(region)):
            if city not in kws:
                kws.append(city)
            if prov not in kws:
                kws.append(prov)
    for prov in PROVINCIAL_GRID_FACTORS_2023:
        if prov != "全国" and (prov in text or (region and prov in str(region))):
            if prov not in kws:
                kws.append(prov)
    for term in (
        "电价", "阶梯", "峰谷", "补贴", "以旧换新", "冰箱", "空调", "热泵", "热水器", "洗衣机",
        "高铁", "地铁", "公交", "骑行", "步行", "民航", "飞机", "私家车", "纯电", "新能源",
        "大雨", "暴雨", "雷暴", "冰雪", "高温", "碳普惠", "积分", "V2G", "车网互动", "充电桩",
        "排放因子", "电网", "碳足迹", "天然气", "光伏",
        "无意向", "意向", "准备", "行动", "维持", "If-Then", "执行意图",
        "舒适", "家人", "遗忘", "忘记", "临时", "租房", "知行鸿沟",
    ):
        if term.lower() in text.lower() and term not in kws:
            kws.append(term)
    if stage and stage not in kws:
        kws.append(str(stage))
    if barrier and barrier not in kws:
        kws.append(str(barrier))
    return kws[:12]


def _local_ontology_reason(keywords: Sequence[str], *, limit: int = 8) -> List[Dict[str, Any]]:
    entities, relations = build_enterprise_graph()
    emap = {e.id: e for e in entities}
    scored: List[Tuple[int, Dict[str, Any]]] = []
    kws_lower = [k.lower() for k in keywords if k]
    for rel in relations:
        src = emap.get(rel.source_id)
        tgt = emap.get(rel.target_id)
        if not src or not tgt:
            continue
        blob = f"{src.name} {rel.relation} {tgt.name} {rel.summary} {rel.domain}".lower()
        hits = sum(2 if k in src.name.lower() or k in tgt.name.lower() else (1 if k in blob else 0) for k in kws_lower)
        if hits > 0:
            scored.append((hits, {
                "source_id": src.id,
                "source_name": src.name,
                "source_type": src.entity_type,
                "relation": rel.relation,
                "target_id": tgt.id,
                "target_name": tgt.name,
                "target_type": tgt.entity_type,
                "domain": rel.domain,
                "summary": rel.summary,
                "source_ref": rel.source_ref,
                "authority_tier": rel.authority_tier,
                "score": hits,
            }))
    scored.sort(key=lambda x: (-x[0], x[1]["authority_tier"], x[1]["source_id"]))
    return [item for _, item in scored[:limit]]


def query_ontology_reasoning(
    query: str,
    *,
    region: Optional[str] = None,
    stage: Optional[str] = None,
    barrier: Optional[str] = None,
    limit: int = 6,
    client=None,
    prefer_neo4j: bool = True,
) -> Dict[str, Any]:
    """Execute multi-hop reasoning over Neo4j Enterprise Ontology v2 with offline fallback."""
    keywords = _extract_reasoning_keywords(query, region=region, stage=stage, barrier=barrier)
    if not keywords:
        return {"status": "no_keywords", "backend": "none", "keywords": [], "paths": []}

    limit = max(1, min(int(limit), 15))
    if prefer_neo4j:
        neo_client = client
        if neo_client is None:
            user = os.environ.get("NEO4J_USER", "").strip()
            password = os.environ.get("NEO4J_PASSWORD", "")
            if user and password:
                try:
                    from knowledge.neo4j_projection import Neo4jHttp
                    neo_client = Neo4jHttp(
                        url=os.environ.get("NEO4J_HTTP_URL", "http://127.0.0.1:7474"),
                        database=os.environ.get("NEO4J_DATABASE", "neo4j"),
                        user=user,
                        password=password,
                        timeout=3.0,
                    )
                except Exception:
                    neo_client = None
        if neo_client is not None:
            try:
                payload = neo_client.run(_QUERY_REASONING_CYPHER, {
                    "managed_by": ENTERPRISE_MANAGED_BY,
                    "keywords": keywords,
                    "limit": limit,
                })
                rows = (payload.get("results") or [{}])[0].get("data") or []
                paths = []
                for rec in rows:
                    r = rec.get("row") or []
                    if len(r) == 11:
                        paths.append({
                            "source_id": r[0], "source_name": r[1], "source_type": r[2],
                            "relation": r[3], "target_id": r[4], "target_name": r[5],
                            "target_type": r[6], "domain": r[7], "summary": r[8],
                            "source_ref": r[9], "authority_tier": r[10],
                        })
                if paths:
                    return {
                        "status": "ok",
                        "backend": "neo4j_live",
                        "ontology_version": ENTERPRISE_VERSION,
                        "keywords": keywords,
                        "paths": paths,
                    }
            except Exception as exc:
                log.warning("enterprise_ontology_neo4j_fallback: %s", type(exc).__name__)

    local_paths = _local_ontology_reason(keywords, limit=limit)
    return {
        "status": "ok" if local_paths else "no_hits",
        "backend": "local_ontology_fallback",
        "ontology_version": ENTERPRISE_VERSION,
        "keywords": keywords,
        "paths": local_paths,
    }


def lookup_provincial_grid_factor(region_or_city: str) -> Dict[str, Any]:
    """Exact deterministic lookup of 2023 MEE/NBS electricity emission factor by city/province."""
    text = str(region_or_city or "").strip()
    for city, prov in CITY_TO_PROVINCE.items():
        if city in text:
            val, grid = PROVINCIAL_GRID_FACTORS_2023[prov]
            return {
                "province": prov, "region_grid": grid, "factor_kg_per_kwh": val,
                "year": 2023, "unit": "kgCO2/kWh",
                "source_ref": "生态环境部、国家统计局公告〔2025〕47号",
            }
    for prov, (val, grid) in PROVINCIAL_GRID_FACTORS_2023.items():
        if prov != "全国" and prov in text:
            return {
                "province": prov, "region_grid": grid, "factor_kg_per_kwh": val,
                "year": 2023, "unit": "kgCO2/kWh",
                "source_ref": "生态环境部、国家统计局公告〔2025〕47号",
            }
    return {
        "province": "全国", "region_grid": "全国", "factor_kg_per_kwh": 0.5306,
        "year": 2023, "unit": "kgCO2/kWh",
        "source_ref": "生态环境部、国家统计局公告〔2025〕47号",
    }


_EN_CITY_MAP: Dict[str, str] = {
    "beijing": "北京", "shanghai": "上海", "tianjin": "天津", "chongqing": "重庆",
    "guangzhou": "广州", "shenzhen": "深圳", "nanjing": "南京", "suzhou": "苏州",
    "hangzhou": "杭州", "chengdu": "成都", "wuhan": "武汉", "changsha": "长沙",
    "hefei": "合肥", "zhengzhou": "郑州", "xian": "西安", "jinan": "济南",
    "qingdao": "青岛", "xiamen": "厦门", "fuzhou": "福州", "kunming": "昆明",
}


def summarize_local_green_context(city_or_province: str) -> Dict[str, Any]:
    """Deterministic local green policy & carbon context for Profile Wiki (zero LLM calls)."""
    raw = str(city_or_province or "").strip()
    cn_name = _EN_CITY_MAP.get(raw.lower(), raw)
    grid = lookup_provincial_grid_factor(cn_name)
    prov = grid["province"]
    tariff = RESIDENTIAL_TARIFFS_2025.get(prov)
    platform = None
    for ck, info in CARBON_PLATFORMS_CHINA.items():
        if ck in cn_name or ck == prov:
            platform = {"city": ck, **info}
            break
    return {
        "query_location": cn_name or "全国",
        "province": prov,
        "grid_factor": grid,
        "tariff": tariff,
        "carbon_platform": platform,
        "national_subsidy": {
            "appliance_grade1_pct": 15,
            "appliance_cap_cny": 1500,
            "source_ref": "发改环资〔2025〕1745号",
        },
        "ontology_version": ENTERPRISE_VERSION,
    }


__all__ = [
    "ENTERPRISE_MANAGED_BY",
    "ENTERPRISE_VERSION",
    "EnterpriseEntity",
    "EnterpriseRelation",
    "PROVINCIAL_GRID_FACTORS_2023",
    "REGIONAL_GRID_FACTORS_2023",
    "CITY_TO_PROVINCE",
    "RESIDENTIAL_TARIFFS_2025",
    "CPCD_LIFESTYLE_LCA_CHINA",
    "TRANSPORT_FACTORS_PKM",
    "CARBON_PLATFORMS_CHINA",
    "build_enterprise_graph",
    "project_enterprise_ontology",
    "query_ontology_reasoning",
    "lookup_provincial_grid_factor",
    "summarize_local_green_context",
]
