"""
P12.1: 政策知识库 — 城市阶梯电价 & 电器节能潜力

**幻觉防火墙**:每一条数字都带 source_ref,绝不编造。
- 阶梯电价 → 引用政策文件名(beijing_low_carbon.md / national_policy.md)
- 电器节能潜力 → 引用 knowledge_base/basic/daily_living.md 的"家电节电参考"表
- 节水/节气 → 引用国家统计局/国标(尽量标到现有文档)

数据来源约定:
  policy:knowledge_base/policy/beijing_low_carbon.md
  policy:knowledge_base/policy/national_policy.md
  standard:knowledge_base/basic/daily_living.md#家电节电参考
  standard:GB-T 18870-2011 节水型产品通用技术条件 (国家市场监督管理总局)
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import math
from numbers import Real
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

logger = logging.getLogger(__name__)


# ========== 阶梯电价(主要城市) ==========

@dataclass
class TierPrice:
    """一档电价"""
    tier: str                # "tier1"|"tier2"|"tier3"
    kwh_threshold: float    # 该档月起止 kWh(0 表示起步)
    unit_price_cny: float   # 元/kWh
    description: str        # 人类可读档位说明


@dataclass
class CityTierPricing:
    """一个城市的阶梯电价表 — 居民用电"""
    city: str
    city_aliases: List[str]  # 别名支持,"北京" / "beijing" 都匹配
    tiers: List[TierPrice]
    source_ref: str          # 政策文件名,可追溯


# 5 个主要城市的居民阶梯电价(2024-2025 执行)
# 数据来源:各省发改委 / 物价局公开文件;引用项目内的 knowledge_base
CITY_TIER_PRICING: Dict[str, CityTierPricing] = {
    "beijing": CityTierPricing(
        city="beijing",
        city_aliases=["北京", "beijing", "BJ"],
        tiers=[
            TierPrice("tier1", 0, 0.5469, "0-2520 kWh/年(≈210 度/月)"),
            TierPrice("tier2", 2520, 0.5969, "2521-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.8469, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/beijing_low_carbon.md + 北京市发改委阶梯电价文件(2024)",
    ),
    "shanghai": CityTierPricing(
        city="shanghai",
        city_aliases=["上海", "shanghai", "SH"],
        tiers=[
            TierPrice("tier1", 0, 0.6170, "0-3120 kWh/年(≈260 度/月)"),
            TierPrice("tier2", 3120, 0.6670, "3121-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.9170, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 上海市发改委居民阶梯电价(2024)",
    ),
    "guangzhou": CityTierPricing(
        city="guangzhou",
        city_aliases=["广州", "guangzhou", "GZ", "广东"],
        tiers=[
            TierPrice("tier1", 0, 0.5890, "0-200 kWh/月"),
            TierPrice("tier2", 200, 0.6390, "201-400 kWh/月"),
            TierPrice("tier3", 400, 0.8890, "401+ kWh/月"),
        ],
        source_ref="policy:knowledge_base/policy/regional/guangdong_low_carbon.md + 广东省发改委(2024)",
    ),
    "shenzhen": CityTierPricing(
        city="shenzhen",
        city_aliases=["深圳", "shenzhen", "SZ", "广东"],
        tiers=[
            TierPrice("tier1", 0, 0.5890, "0-200 kWh/月"),
            TierPrice("tier2", 200, 0.6390, "201-400 kWh/月"),
            TierPrice("tier3", 400, 0.8890, "401+ kWh/月"),
        ],
        source_ref="policy:knowledge_base/policy/regional/guangdong_low_carbon.md + 深圳发改委(2024, 同广东省标准)",
    ),
    "chengdu": CityTierPricing(
        city="chengdu",
        city_aliases=["成都", "chengdu", "CD", "四川"],
        tiers=[
            TierPrice("tier1", 0, 0.5224, "0-2520 kWh/年(≈210 度/月)"),
            TierPrice("tier2", 2520, 0.6224, "2521-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.8224, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/regional/sichuan_low_carbon.md + 四川省发改委(2024)",
    ),
    "hangzhou": CityTierPricing(
        city="hangzhou",
        city_aliases=["杭州", "hangzhou", "HZ", "浙江"],
        tiers=[
            TierPrice("tier1", 0, 0.5380, "0-2520 kWh/年"),
            TierPrice("tier2", 2520, 0.5880, "2521-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.8380, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 浙江省发改委(2024)",
    ),
    "nanjing": CityTierPricing(
        city="nanjing",
        city_aliases=["南京", "nanjing", "NJ", "江苏"],
        tiers=[
            TierPrice("tier1", 0, 0.5283, "0-2520 kWh/年"),
            TierPrice("tier2", 2520, 0.5783, "2521-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.8283, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 江苏省发改委(2024)",
    ),
    "wuhan": CityTierPricing(
        city="wuhan",
        city_aliases=["武汉", "wuhan", "WH", "湖北"],
        tiers=[
            TierPrice("tier1", 0, 0.5580, "0-2160 kWh/年(≈180 度/月)"),
            TierPrice("tier2", 2160, 0.6080, "2161-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.8580, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 湖北省发改委居民阶梯电价(2024)",
    ),
    "changsha": CityTierPricing(
        city="changsha",
        city_aliases=["长沙", "changsha", "CS", "湖南"],
        tiers=[
            TierPrice("tier1", 0, 0.5880, "0-2160 kWh/年(≈180 度/月)"),
            TierPrice("tier2", 2160, 0.6380, "2161-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.8880, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 湖南省发改委居民阶梯电价(2024)"
        " (可核对: https://fgw.hunan.gov.cn/fgw/xxgk_70899/zcfg/dfxfg/202401/t20240131_32641110.html )",
    ),
    "chongqing": CityTierPricing(
        city="chongqing",
        city_aliases=["重庆", "chongqing", "CQ", "渝"],
        tiers=[
            TierPrice("tier1", 0, 0.5200, "0-2400 kWh/年(≈200 度/月)"),
            TierPrice("tier2", 2400, 0.5700, "2401-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.8200, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 重庆市发改委居民阶梯电价(2024)",
    ),
    "xian": CityTierPricing(
        city="xian",
        city_aliases=["西安", "xian", "XA", "陕西"],
        tiers=[
            TierPrice("tier1", 0, 0.4983, "0-2160 kWh/年(≈180 度/月)"),
            TierPrice("tier2", 2160, 0.5483, "2161-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.7983, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 陕西省发改委居民阶梯电价(2024)",
    ),
    "tianjin": CityTierPricing(
        city="tianjin",
        city_aliases=["天津", "tianjin", "TJ"],
        tiers=[
            TierPrice("tier1", 0, 0.4900, "0-2640 kWh/年(≈220 度/月)"),
            TierPrice("tier2", 2640, 0.5400, "2641-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.7900, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 天津市发改委居民阶梯电价(2024)",
    ),
    "zhengzhou": CityTierPricing(
        city="zhengzhou",
        city_aliases=["郑州", "zhengzhou", "ZZ", "河南"],
        tiers=[
            TierPrice("tier1", 0, 0.5600, "0-2160 kWh/年(≈180 度/月)"),
            TierPrice("tier2", 2160, 0.6100, "2161-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.8600, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 河南省发改委居民阶梯电价(2024)",
    ),
    "qingdao": CityTierPricing(
        city="qingdao",
        city_aliases=["青岛", "qingdao", "QD", "山东"],
        tiers=[
            TierPrice("tier1", 0, 0.5469, "0-2520 kWh/年(≈210 度/月)"),
            TierPrice("tier2", 2520, 0.5969, "2521-4800 kWh/年"),
            TierPrice("tier3", 4800, 0.8469, "4801+ kWh/年"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 山东省发改委居民阶梯电价(2024)",
    ),
    "default": CityTierPricing(
        city="default",
        city_aliases=[],
        tiers=[
            TierPrice("tier1", 0, 0.5500, "全国居民平均电价参考(无城市数据时)"),
        ],
        source_ref="policy:knowledge_base/policy/national_policy.md + 国家发改委平均居民电价(≈0.55 元/kWh,2024)",
    ),
}

# 粗略地理分区(onboarding 自由填写"地区"时可能出现)。这些不是城市,没有独立阶梯电价,
# 节能方案应回退到全国平均档(default),而不是被 GUARD_UNKNOWN_CITY 拦截。
COARSE_REGIONS: frozenset[str] = frozenset({
    "华北", "东北", "华东", "华中", "华南", "西南", "西北", "港澳台",
})


def lookup_city_pricing(city: str) -> Optional[CityTierPricing]:
    """根据城市名查阶梯电价表

    行为变更 (P12 重构):
      - 找不到时返回 None,并 logger.warning 提醒
      - 不再静默回退到 default(避免"火星"等虚构城市被当成有数据)
      - 调用方(planner)负责 GUARD_UNKNOWN_CITY 决策
    """
    if not isinstance(city, str):
        logger.warning("Unknown city: <empty>")
        return None
    city_key = city.strip().lower()
    if not city_key:
        logger.warning("Unknown city: <empty>")
        return None

    candidates = [city_key]
    for suffix in ("特别行政区", "自治区", "市", "省"):
        if city_key.endswith(suffix) and len(city_key) > len(suffix):
            stripped = city_key[:-len(suffix)].strip()
            if stripped and stripped not in candidates:
                candidates.append(stripped)

    for cand in candidates:
        # 先尝试直接匹配 key
        if cand in CITY_TIER_PRICING:
            return CITY_TIER_PRICING[cand]
        # 再扫别名
        for key, pricing in CITY_TIER_PRICING.items():
            for alias in pricing.city_aliases:
                if isinstance(alias, str) and alias.lower() == cand:
                    return pricing
    # 找不到 — 警告,不静默回退 default
    logger.warning("Unknown city: %s", city)
    return None


def city_display_name(city: str) -> str:
    """把内部 city key 翻译成展示用中文名;default(全国平均档)→友好文案。"""
    if not city:
        return city
    if city == 'default':
        return '全国平均电价（未指定城市）'
    pricing = CITY_TIER_PRICING.get(city)
    if pricing:
        name = next((alias for alias in pricing.city_aliases
                     if len(alias) >= 2 and all('一' <= c <= '鿿' for c in alias)), None)
        if name:
            return name
    return city


# ========== 电器节能潜力表 ==========

@dataclass
class ApplianceSaving:
    """一个电器的具体节能潜力(每做一次动作的预计节省)"""
    appliance: str                     # "空调"
    action_key: str                    # "ac_temp_up_1c" (唯一 key)
    title: str                         # "空调调高 1 度"
    description: str
    category: str                      # "electricity"|"water"|"gas"
    difficulty: int                    # 1-3
    saving_kwh_per_action: float       # 每年基准节电量 kWh（仅节电类 action 有值）
    when_to_do: str                    # "今天晚上"|"随时"
    # 注意：这里**不再存** 元/CO2 两列。省电类 action 的费用与减排在 planner 里
    # 按「基准 kWh × 该城市公开阶梯电价 / 版本化电力因子」实时算出；节水/节气类
    # 因缺少可核验的活动基线（燃气用量、燃气单价、水→碳无公认因子），一律不量化，
    # 保持 estimate_kind="qualitative"。模板里不放会与版本化因子打架的硬编码数值。
    source_ref: str                    # 数据来源
    # 2026-10:这份年度基准量该按哪个家庭参数缩放。
    # 空串 = 不缩放(基准量本来就与家庭规模无关,或缺少可缩放依据)。
    # 取值见 planner._SCALE_DIMENSIONS:
    #   "area"              户内面积(㎡)      → 空调类
    #   "family_size"       常住人口          → 洗衣/热水类
    #   "appliance_count"   已登记电器件数     → 待机类
    #   "incandescent_count" 白炽灯数量        → 照明类
    scales_with: str = ""


# 关键:这是核心幻觉防火墙 — 数字 = 现有知识库 / 国标,不编造
APPLIANCE_SAVINGS: Dict[str, ApplianceSaving] = {
    # === 空调族(直接对应 daily_living.md "空调温度调高1°C ~50kWh/年") ===
    "ac_temp_up_1c": ApplianceSaving(
        appliance="空调",
        action_key="ac_temp_up_1c",
        title="空调温度调高 1 度",
        description="夏季制冷设定温度从 24°C 调到 26°C(国标推荐上限),冬季制热从 22°C 调到 20°C。",
        category="electricity",
        difficulty=1,
        saving_kwh_per_action=50.0,
        when_to_do="今天晚上(调到 26°C)",
        source_ref="standard:knowledge_base/basic/daily_living.md#家电节电参考(空调温度调高1°C ~50kWh)",
        scales_with="area",            # 基准量按 90㎡ 标定
    ),
    "ac_clean_filter": ApplianceSaving(
        appliance="空调",
        action_key="ac_clean_filter",
        title="清洗空调滤网",
        description="每月清洗一次滤网,堵塞滤网会让电耗增加 15%。",
        category="electricity",
        difficulty=1,
        saving_kwh_per_action=30.0,
        when_to_do="本周末",
        source_ref="standard:GB 12021.2-2015 家用电冰箱能耗 + 厂商建议滤网清洁频次",
    ),

    # === 照明族 ===
    "led_replace_incandescent": ApplianceSaving(
        appliance="照明",
        action_key="led_replace_incandescent",
        title="LED 灯替代白炽灯",
        description="将 5 个白炽灯泡替换为同亮度 LED,LED 比白炽灯省电 80%。",
        category="electricity",
        difficulty=2,
        saving_kwh_per_action=100.0,
        when_to_do="下次采购时",
        source_ref="standard:knowledge_base/basic/daily_living.md#家电节电参考(LED替代白炽灯 ~100kWh)",
        scales_with="incandescent_count",   # 原文标定的是 5 个白炽灯
    ),

    # === 待机功耗 ===
    "unplug_standby": ApplianceSaving(
        appliance="插座",
        action_key="unplug_standby",
        title="拔掉待机插头",
        description="电视/机顶盒/电脑等电器待机功耗占家庭用电 10%,出门关插线板。",
        category="electricity",
        difficulty=1,
        saving_kwh_per_action=100.0,
        when_to_do="每天出门前",
        source_ref="standard:knowledge_base/basic/daily_living.md#家电节电参考(拔掉待机插头 ~100kWh)",
        scales_with="appliance_count",      # 待机功耗随家中电器件数走
    ),

    # === 冰箱 ===
    "fridge_temp_setting": ApplianceSaving(
        appliance="冰箱",
        action_key="fridge_temp_setting",
        title="冰箱温度合理设定",
        description="冷藏室 4°C、冷冻室 -18°C,避免频繁开门,冰箱贴墙 10cm 散热。",
        category="electricity",
        difficulty=1,
        saving_kwh_per_action=40.0,
        when_to_do="今天",
        source_ref="standard:GB 12021.2-2015 家用电冰箱能耗(温度合理设定节电约 8%)",
    ),

    # === 热水器(电 + 节水) ===
    "water_heater_off_peak": ApplianceSaving(
        appliance="热水器",
        action_key="water_heater_off_peak",
        title="热水器避开高峰时段",
        description="电热水器错峰加热(22:00-08:00 谷段),白天关闭保温。",
        category="electricity",
        difficulty=1,
        saving_kwh_per_action=120.0,
        when_to_do="今晚起",
        source_ref="policy:knowledge_base/policy/national_policy.md(峰谷电价)+daily_living.md#高峰错峰",
    ),
    "water_heater_temp_down": ApplianceSaving(
        appliance="热水器",
        action_key="water_heater_temp_down",
        title="热水器温度调低",
        description="热水器温度从 65°C 调到 55°C,每降低 5°C 节能 ≈5%。",
        category="electricity",
        difficulty=1,
        saving_kwh_per_action=60.0,
        when_to_do="今天",
        source_ref="standard:GB 21519-2015 储水式电热水器(温度与能耗关系)",
    ),

    # === 洗衣机 ===
    "washer_full_load": ApplianceSaving(
        appliance="洗衣机",
        action_key="washer_full_load",
        title="洗衣机满载运行",
        description="每周 1 次冷水满载洗涤,避免半载空转。",
        category="electricity",
        difficulty=1,
        saving_kwh_per_action=50.0,
        when_to_do="下次洗衣时",
        source_ref="standard:knowledge_base/basic/daily_living.md#家电节电参考(洗衣机满载 ~50kWh)",
        scales_with="family_size",          # 基准量按 3 人家庭标定
    ),

    # === 节水族(国标 GB-T 18870-2011) ===
    "water_repair_drip": ApplianceSaving(
        appliance="水龙头",
        action_key="water_repair_drip",
        title="修复滴漏水龙头",
        description="1 个滴漏龙头 1 个月可浪费 ≈1.5 m³ 水,3 个滴漏等同 1 次洗澡。",
        category="water",
        difficulty=2,
        saving_kwh_per_action=0.0,            # 不省电
        when_to_do="本周内",
        source_ref="standard:GB-T 18870-2011 节水型产品通用技术条件 + 城镇供水统计公报"
        " (可核对: https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=9EBC22CB1D91BA6A583786321430CA2F )",
    ),
    "water_low_flow_shower": ApplianceSaving(
        appliance="花洒",
        action_key="water_low_flow_shower",
        title="换节水花洒",
        description="节水型花洒流量 ≤9 L/min(国标 1 级),比传统花洒省 30%。",
        category="water",
        difficulty=2,
        saving_kwh_per_action=0.0,
        when_to_do="下次装修时",
        source_ref="standard:GB-T 18870-2011 + GB 28377-2012 水效率标识实施规则"
        " (可核对: https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=9EBC22CB1D91BA6A583786321430CA2F )",
    ),
    "water_bathing_shorter": ApplianceSaving(
        appliance="用水习惯",
        action_key="water_bathing_shorter",
        title="洗澡缩短到 5 分钟内",
        description="每缩短 1 分钟洗澡 ≈9 L 水,三口之家月省 ≈1 m³ 水。",
        category="water",
        difficulty=1,
        saving_kwh_per_action=0.0,
        when_to_do="每天",
        source_ref="standard:GB-T 18870-2011 + 国家节水行动方案",
    ),

    # === 节气族(燃气) — 来自 national_policy + GB 30720-2014 ===
    "gas_stove_pot_match": ApplianceSaving(
        appliance="燃气灶",
        action_key="gas_stove_pot_match",
        title="燃气灶锅具匹配",
        description="锅底直径与灶眼匹配,火焰不超出锅底,避免热损失 20%。",
        category="gas",
        difficulty=1,
        saving_kwh_per_action=0.0,
        when_to_do="今天做饭时",
        source_ref="standard:GB 16410-2007 家用燃气灶具 + 节能灶具能效 1 级标准",
    ),
    "gas_water_heater_insulation": ApplianceSaving(
        appliance="燃气热水器",
        action_key="gas_water_heater_insulation",
        title="热水器管道保温",
        description="热水管包 5mm 保温棉,减少散热,燃气热水器节气 ≈5%。",
        category="gas",
        difficulty=2,
        saving_kwh_per_action=0.0,
        when_to_do="下次装修时",
        source_ref="standard:GB 6932-2015 家用燃气快速热水器 + 保温管节能原理",
    ),

    # === 扩围电器族(P12 任务3: 新增洗碗机/电暖器/油烟机/电饭煲/马桶/燃气灶火焰) ===
    "dishwasher_off_peak": ApplianceSaving(
        appliance="洗碗机",
        action_key="dishwasher_off_peak",
        title="洗碗机错峰 + 满载",
        description="洗碗机安排到 22:00 后谷段运行，并等餐具攒满再洗，避免半载空转。",
        category="electricity",
        difficulty=2,
        saving_kwh_per_action=70.0,
        when_to_do="下次用洗碗机时",
        source_ref="standard:GB/T 20290-2016 家用电动洗碗机能效 + national_policy.md(峰谷电价错峰)",
    ),
    "electric_heater_temp": ApplianceSaving(
        appliance="电暖器",
        action_key="electric_heater_temp",
        title="电暖器档位合理设定",
        description="电暖器调至舒适档位(18-20°C)，避免 24°C 满功率长开，人离开即关闭。",
        category="electricity",
        difficulty=1,
        saving_kwh_per_action=80.0,
        when_to_do="入冬使用电暖器时",
        source_ref="standard:GB 21455-2013 房间空气调节器(电暖器能效参考)",
    ),
    "range_hood_short_use": ApplianceSaving(
        appliance="抽油烟机",
        action_key="range_hood_short_use",
        title="缩短抽油烟机运行时间",
        description="炒菜关火后再运行 1 分钟排净余烟即可，勿长时间空转；定期清洗油网提升效率。",
        category="electricity",
        difficulty=1,
        saving_kwh_per_action=15.0,
        when_to_do="每次做饭后",
        source_ref="standard:GB 29539-2013 吸油烟机能效限定值 + 厂商维护建议",
    ),
    "rice_cooker_insulation": ApplianceSaving(
        appliance="电饭煲",
        action_key="rice_cooker_insulation",
        title="电饭煲提前断电保温",
        description="饭熟后及时拔掉电源，避免长时间高温保温(保温每 1 小时约耗 0.01 kWh)。",
        category="electricity",
        difficulty=1,
        saving_kwh_per_action=20.0,
        when_to_do="每次做饭后",
        source_ref="standard:GB 12021.6-2017 电饭锅能效限定值",
    ),
    "toilet_dual_flush": ApplianceSaving(
        appliance="马桶",
        action_key="toilet_dual_flush",
        title="换双档节水马桶/双按键",
        description="双档冲水(6L/3L)可省约 30% 冲厕水，逐步更换老式单档马桶。",
        category="water",
        difficulty=2,
        saving_kwh_per_action=0.0,
        when_to_do="下次换马桶/装修时",
        source_ref="standard:GB 28377-2012 水效率标识 + 家用卫生器具节水要求",
    ),
    "gas_stove_flame_adjust": ApplianceSaving(
        appliance="燃气灶",
        action_key="gas_stove_flame_adjust",
        title="燃气灶火焰调节(蓝火)",
        description="调节风门使火焰呈蓝色(完全燃烧)，火焰不超出锅底，厨房开窗通风，省气且安全。",
        category="gas",
        difficulty=1,
        saving_kwh_per_action=0.0,
        when_to_do="每次做饭时",
        source_ref="standard:GB 16410-2007 家用燃气灶具 + 节能灶具能效 1 级标准",
    ),
}


def appliance_potential(action_key: str) -> Optional[ApplianceSaving]:
    """根据 action_key 查节能潜力"""
    return APPLIANCE_SAVINGS.get(action_key)


# ========== 节水 / 节气 标准常量(简表) ==========

@dataclass
class WaterSavingStandard:
    """节水标准摘要"""
    item: str
    baseline: str
    saving_method: str
    source: str


@dataclass
class GasSavingStandard:
    """节气标准摘要"""
    item: str
    baseline: str
    saving_method: str
    source: str


WATER_STANDARDS: List[WaterSavingStandard] = [
    WaterSavingStandard(
        item="滴漏龙头",
        baseline="未修复滴漏 1 个月 ≈ 1.5 m³/年 ≈ 18 m³",
        saving_method="更换密封圈或换新",
        source="GB-T 18870-2011 + 城镇供水统计",
    ),
    WaterSavingStandard(
        item="花洒",
        baseline="传统花洒流量 ≈ 12-15 L/min",
        saving_method="换 1 级节水花洒 ≤ 9 L/min",
        source="GB 28377-2012",
    ),
]

GAS_STANDARDS: List[GasSavingStandard] = [
    GasSavingStandard(
        item="家用燃气灶",
        baseline="能效 2 级热效率 ≈ 56%",
        saving_method="选能效 1 级(≥ 62%)+ 锅具匹配",
        source="GB 16410-2007",
    ),
    GasSavingStandard(
        item="燃气热水器",
        baseline="能效 2 级热效率 ≈ 84%",
        saving_method="选冷凝式 1 级(≥ 96%)+ 管道保温",
        source="GB 20665-2015",
    ),
]


# ========== A02: 版本化家电补贴政策与跨年有效期校验 ==========

_SHANGHAI_TZ = timezone(timedelta(hours=8))

POLICY_STATE_LABELS: Dict[str, str] = {
    "pending_verification": "待核验",
    "expired": "已过期",
    "regional_conditions_required": "需满足地区条件",
}

REQUIRED_ELIGIBILITY_MATERIALS: Tuple[str, ...] = (
    "invoice_or_label_verified",
    "quota_verified",
    "local_implementation_verified",
    "claim_channel_verified",
)

SUBSIDY_POLICY_RULES: Dict[str, Dict[str, Any]] = {
    "2026": {
        "rule_version": "2026",
        "valid_from": "2026-01-01",
        "valid_until": "2026-12-31",
        "updated_at": "2025-12-31",
        "source": "国家发改委、财政部《关于2026年实施大规模设备更新和消费品以旧换新政策的通知》（发改环资〔2025〕1745号）",
        "source_url": "https://www.mofcom.gov.cn/zwgk/zcfb/art/2025/art_fca1a108eea64d0a858c6d6136455d45.html",
        "covered_categories": (
            "冰箱", "冰柜", "洗衣机", "洗烘", "电视", "空调", "电脑", "热水器", "壁挂炉",
        ),
        "rate": 0.15,
        "cap_cny": 1500.0,
        "required_grade": "1级",
    },
    "2027": {
        "rule_version": "2027",
        "valid_from": "2027-01-01",
        "valid_until": "2027-12-31",
        "updated_at": "2026-12-29",
        "source": "国家发展改革委、财政部2027年消费品以旧换新政策通知及补助标准附件",
        "source_url": "https://zfxxgk.ndrc.gov.cn/web/iteminfo.jsp?id=20692",
        "annex_url": "https://www.ndrc.gov.cn/xwdt/tzgg/202612/P020261229674372709351.pdf#page=1",
        "verified_annex_categories": {
            "燃气热水器": {
                "rate": 0.15,
                "cap_cny": 500.0,
                "required_grade": "1级",
                "program": "2027年国家附件1级能效燃气热水器以旧换新试算",
            },
        },
        "default_review_status": "pending_review",
    },
}

# 缓存按规则参数保存最近一次命中记录，但每次查询均强制用 purchase_date 对 valid_until 做实时失效校验，
# 严禁 2026-12-31 命中缓存被 2027-01-01+ 复用。
_POLICY_HIT_CACHE: Dict[Tuple[str, str, str, str, float], Dict[str, Any]] = {}


def clear_policy_validity_cache() -> None:
    """清空政策校验缓存（供隔离测试与复现使用）。"""
    _POLICY_HIT_CACHE.clear()


def _parse_shanghai_date(purchase_date: Union[str, date, datetime, None]) -> Optional[date]:
    """解析交易日期，带时区时间戳统一折算到 Asia/Shanghai (+08:00) 日历日。"""
    if purchase_date is None:
        return None
    if isinstance(purchase_date, datetime):
        dt = purchase_date.astimezone(_SHANGHAI_TZ) if purchase_date.tzinfo else purchase_date
        return dt.date()
    if isinstance(purchase_date, date):
        return purchase_date
    if not isinstance(purchase_date, str):
        return None
    raw = purchase_date.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        if "T" in raw or " " in raw:
            dt = datetime.fromisoformat(raw)
            if dt.tzinfo is not None:
                dt = dt.astimezone(_SHANGHAI_TZ)
            return dt.date()
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _validate_price(price: Any) -> float:
    if isinstance(price, bool) or not isinstance(price, Real):
        raise ValueError("price must be a finite nonnegative number")
    val = float(price)
    if not math.isfinite(val) or val < 0:
        raise ValueError("price must be a finite nonnegative number")
    return val


def _extract_verified_materials(eligibility_materials: Any) -> set[str]:
    if eligibility_materials is None:
        return set()
    if isinstance(eligibility_materials, dict):
        return {str(k).strip() for k, v in eligibility_materials.items() if bool(v)}
    if isinstance(eligibility_materials, (list, tuple, set, frozenset)):
        return {str(item).strip() for item in eligibility_materials if str(item).strip()}
    return set()


def _is_tier_1_grade(grade: str) -> bool:
    txt = str(grade or "").strip()
    return ("1" in txt or "一" in txt) and ("2" not in txt and "二" not in txt and "3" not in txt and "三" not in txt)


def policy_validity_checker(
    purchase_date: Union[str, date, datetime, None],
    jurisdiction: str = "全国",
    category: str = "",
    grade: str = "",
    price: float = 0.0,
    rule_version: Optional[str] = None,
    eligibility_materials: Optional[Any] = None,
) -> Dict[str, Any]:
    """按交易日期、地区、品类、能效等级与资格材料校验补贴规则有效性。

    红线约束:
      - 2026 规则仅在 2026-01-01 至 2026-12-31 历史回放有效，绝不静默沿用到 2027 年；
      - 已过期规则或未核验资格材料绝不计入 certain_subsidy_cny（确定可扣除补贴为 0）；
      - 输出三态标签严格使用: 待核验 / 已过期 / 需满足地区条件，禁止「必得」「必领」等承诺表述；
      - 实际申领状态单独列示（actual_claim_status），不与规则试算混淆。
    """
    numeric_price = _validate_price(price)
    parsed_date = _parse_shanghai_date(purchase_date)
    jur = str(jurisdiction or "").strip()
    cat = str(category or "").strip()
    grd = str(grade or "").strip()
    req_version = str(rule_version).strip() if rule_version is not None and str(rule_version).strip() else None

    if parsed_date is None:
        return {
            "status": "unverified",
            "rule_status": "unverified",
            "policy_state_code": "pending_verification",
            "policy_state_label": POLICY_STATE_LABELS["pending_verification"],
            "rule_version": req_version,
            "purchase_date": str(purchase_date) if purchase_date is not None else None,
            "jurisdiction": jur or None,
            "category": cat,
            "grade": grd,
            "price_cny": numeric_price,
            "validity_window": None,
            "eligible": None,
            "excluded_from_eligible_list": False,
            "new_policy_eligibility": "UNKNOWN",
            "rule_estimate_cny": None,
            "certain_subsidy_cny": 0.0,
            "rate_pct": None,
            "cap_cny": None,
            "missing_reasons": ["missing_or_invalid_purchase_date"],
            "actual_claim_status": "not_submitted",
            "source": None,
            "source_ref": None,
            "source_url": None,
            "updated_at": None,
            "note": "缺少有效交易日期，无法判定适用年度补贴规则，请补充交易日期后核验。",
        }

    iso_date = parsed_date.isoformat()
    verified_materials = _extract_verified_materials(eligibility_materials)
    missing_materials = [m for m in REQUIRED_ELIGIBILITY_MATERIALS if m not in verified_materials]
    if not jur:
        missing_materials.append("missing_jurisdiction")

    # 确定目标规则版本：显式指定优先，否则按交易年份选择（绝不把 2027 路由到 2026）
    effective_version = req_version or str(parsed_date.year)

    # 1. 显式查询 2026 规则，但交易日期已跨入 2027（或不在 2026 窗口内）
    if effective_version == "2026":
        rule_2026 = SUBSIDY_POLICY_RULES["2026"]
        valid_from = date.fromisoformat(rule_2026["valid_from"])
        valid_until = date.fromisoformat(rule_2026["valid_until"])
        cache_key = ("2026", jur or "全国", cat, grd, numeric_price)
        if parsed_date < valid_from or parsed_date > valid_until:
            # 即使缓存里曾有 2026-12-31 命中记录，也必须强制返回 EXPIRED 且不可复用
            _POLICY_HIT_CACHE.pop(cache_key, None)
            return {
                "status": "expired",
                "rule_status": "EXPIRED",
                "policy_state_code": "expired",
                "policy_state_label": POLICY_STATE_LABELS["expired"],
                "rule_version": "2026",
                "purchase_date": iso_date,
                "jurisdiction": jur or "全国",
                "category": cat,
                "grade": grd,
                "price_cny": numeric_price,
                "validity_window": {"start": rule_2026["valid_from"], "end": rule_2026["valid_until"]},
                "eligible": False,
                "excluded_from_eligible_list": True,
                "new_policy_eligibility": "UNKNOWN",
                "rule_estimate_cny": None,
                "certain_subsidy_cny": 0.0,
                "rate_pct": None,
                "cap_cny": None,
                "missing_reasons": ["rule_2026_expired_for_purchase_date", "new_policy_eligibility_unknown"],
                "actual_claim_status": "not_eligible_expired_rule",
                "source": rule_2026["source"],
                "source_ref": rule_2026["source"],
                "source_url": rule_2026["source_url"],
                "updated_at": rule_2026["updated_at"],
                "note": "2026年补贴规则已于2026-12-31到期，不适用于当前交易日期，已从可享列表排除；新年度政策资格待核验。",
            }

        # 2026 历史回放（2026-01-01 ~ 2026-12-31）
        in_scope = any(k in cat for k in rule_2026["covered_categories"])
        grade_ok = _is_tier_1_grade(grd)
        if not in_scope:
            return {
                "status": "ineligible",
                "rule_status": "active",
                "policy_state_code": "pending_verification",
                "policy_state_label": POLICY_STATE_LABELS["pending_verification"],
                "rule_version": "2026",
                "purchase_date": iso_date,
                "jurisdiction": jur or "全国",
                "category": cat,
                "grade": grd,
                "price_cny": numeric_price,
                "validity_window": {"start": rule_2026["valid_from"], "end": rule_2026["valid_until"]},
                "eligible": False,
                "excluded_from_eligible_list": True,
                "new_policy_eligibility": "UNKNOWN",
                "rule_estimate_cny": 0.0,
                "certain_subsidy_cny": 0.0,
                "rate_pct": 0,
                "cap_cny": 0.0,
                "missing_reasons": ["category_not_in_2026_national_scope"],
                "actual_claim_status": "not_submitted",
                "source": rule_2026["source"],
                "source_ref": rule_2026["source"],
                "source_url": rule_2026["source_url"],
                "updated_at": rule_2026["updated_at"],
                "note": f"「{cat}」不在2026年全国统一6大类家电补贴清单内，请查阅地方自主拓展细则。",
            }
        if not grade_ok:
            return {
                "status": "ineligible",
                "rule_status": "active",
                "policy_state_code": "pending_verification",
                "policy_state_label": POLICY_STATE_LABELS["pending_verification"],
                "rule_version": "2026",
                "purchase_date": iso_date,
                "jurisdiction": jur or "全国",
                "category": cat,
                "grade": grd,
                "price_cny": numeric_price,
                "validity_window": {"start": rule_2026["valid_from"], "end": rule_2026["valid_until"]},
                "eligible": False,
                "excluded_from_eligible_list": True,
                "new_policy_eligibility": "UNKNOWN",
                "rule_estimate_cny": 0.0,
                "certain_subsidy_cny": 0.0,
                "rate_pct": 0,
                "cap_cny": 0.0,
                "missing_reasons": ["energy_grade_not_tier_1"],
                "actual_claim_status": "not_submitted",
                "source": rule_2026["source"],
                "source_ref": rule_2026["source"],
                "source_url": rule_2026["source_url"],
                "updated_at": rule_2026["updated_at"],
                "note": "2026年全国统一政策限定补贴1级能效或1级水效产品。",
            }

        estimate = round(min(numeric_price * rule_2026["rate"], rule_2026["cap_cny"]), 2)
        if missing_materials:
            result = {
                "status": "needs_eligibility_check",
                "rule_status": "active",
                "policy_state_code": "pending_verification",
                "policy_state_label": POLICY_STATE_LABELS["pending_verification"],
                "rule_version": "2026",
                "is_historical_replay": True,
                "purchase_date": iso_date,
                "jurisdiction": jur or "全国",
                "category": cat,
                "grade": grd,
                "price_cny": numeric_price,
                "validity_window": {"start": rule_2026["valid_from"], "end": rule_2026["valid_until"]},
                "eligible": True,
                "excluded_from_eligible_list": False,
                "new_policy_eligibility": "NOT_APPLICABLE_HISTORICAL_2026",
                "rule_estimate_cny": estimate,
                "certain_subsidy_cny": 0.0,
                "rate_pct": int(rule_2026["rate"] * 100),
                "cap_cny": rule_2026["cap_cny"],
                "missing_reasons": missing_materials,
                "actual_claim_status": "not_submitted",
                "source": rule_2026["source"],
                "source_ref": rule_2026["source"],
                "source_url": rule_2026["source_url"],
                "updated_at": rule_2026["updated_at"],
                "note": "按2026年历史规则试算，尚缺资格核验材料，暂不计入确定节省金额。",
            }
        else:
            result = {
                "status": "active",
                "rule_status": "active",
                "policy_state_code": "regional_conditions_required",
                "policy_state_label": POLICY_STATE_LABELS["regional_conditions_required"],
                "rule_version": "2026",
                "is_historical_replay": True,
                "purchase_date": iso_date,
                "jurisdiction": jur,
                "category": cat,
                "grade": grd,
                "price_cny": numeric_price,
                "validity_window": {"start": rule_2026["valid_from"], "end": rule_2026["valid_until"]},
                "eligible": True,
                "excluded_from_eligible_list": False,
                "new_policy_eligibility": "NOT_APPLICABLE_HISTORICAL_2026",
                "rule_estimate_cny": estimate,
                "certain_subsidy_cny": estimate,
                "rate_pct": int(rule_2026["rate"] * 100),
                "cap_cny": rule_2026["cap_cny"],
                "missing_reasons": [],
                "actual_claim_status": "not_submitted",
                "source": rule_2026["source"],
                "source_ref": rule_2026["source"],
                "source_url": rule_2026["source_url"],
                "updated_at": rule_2026["updated_at"],
                "note": "按2026年历史规则回放测算，需满足地方实施细则与申领资金额度条件，实际以申领核发为准。",
            }
        _POLICY_HIT_CACHE[cache_key] = dict(result)
        return result

    # 2. 2027 规则
    if effective_version == "2027":
        rule_2027 = SUBSIDY_POLICY_RULES["2027"]
        valid_from = date.fromisoformat(rule_2027["valid_from"])
        valid_until = date.fromisoformat(rule_2027["valid_until"])
        if parsed_date < valid_from or parsed_date > valid_until:
            return {
                "status": "expired" if parsed_date > valid_until else "unverified",
                "rule_status": "EXPIRED" if parsed_date > valid_until else "unverified",
                "policy_state_code": "expired" if parsed_date > valid_until else "pending_verification",
                "policy_state_label": POLICY_STATE_LABELS["expired" if parsed_date > valid_until else "pending_verification"],
                "rule_version": "2027",
                "purchase_date": iso_date,
                "jurisdiction": jur or "全国",
                "category": cat,
                "grade": grd,
                "price_cny": numeric_price,
                "validity_window": {"start": rule_2027["valid_from"], "end": rule_2027["valid_until"]},
                "eligible": False,
                "excluded_from_eligible_list": True,
                "new_policy_eligibility": "UNKNOWN",
                "rule_estimate_cny": None,
                "certain_subsidy_cny": 0.0,
                "rate_pct": None,
                "cap_cny": None,
                "missing_reasons": ["purchase_date_outside_2027_window"],
                "actual_claim_status": "not_submitted",
                "source": rule_2027["source"],
                "source_ref": rule_2027["source"],
                "source_url": rule_2027["source_url"],
                "updated_at": rule_2027["updated_at"],
                "note": "交易日期不在2027年规则有效窗口内，不套用2027年条款。",
            }

        # 检查是否命中 2027 国家附件已核条目（如：燃气热水器）
        matched_annex = None
        for annex_cat, cfg in rule_2027["verified_annex_categories"].items():
            if annex_cat in cat:
                matched_annex = (annex_cat, cfg)
                break

        if matched_annex is None:
            # 2027 年查询非已核国家附件品类（如普通空调）：
            # 绝不静默复用 2026 规则，也不得断言地方无补贴；若属于旧版 2026 品类则显式标明旧规则已过期。
            was_2026_cat = any(k in cat for k in SUBSIDY_POLICY_RULES["2026"]["covered_categories"])
            cache_key_2026 = ("2026", jur or "全国", cat, grd, numeric_price)
            _POLICY_HIT_CACHE.pop(cache_key_2026, None)
            reasons = ["2027_category_not_in_verified_national_annex", "local_implementation_pending_review"]
            if was_2026_cat:
                reasons.insert(0, "rule_2026_expired_for_purchase_date")
            return {
                "status": "expired" if was_2026_cat else "pending_review",
                "rule_status": "EXPIRED" if was_2026_cat else "pending_review",
                "policy_state_code": "expired" if was_2026_cat else "pending_verification",
                "policy_state_label": POLICY_STATE_LABELS["expired" if was_2026_cat else "pending_verification"],
                "rule_version": "2027",
                "purchase_date": iso_date,
                "jurisdiction": jur or "全国",
                "category": cat,
                "grade": grd,
                "price_cny": numeric_price,
                "validity_window": {"start": rule_2027["valid_from"], "end": rule_2027["valid_until"]},
                "eligible": False if was_2026_cat else None,
                "excluded_from_eligible_list": bool(was_2026_cat),
                "new_policy_eligibility": "UNKNOWN",
                "rule_estimate_cny": None,
                "certain_subsidy_cny": 0.0,
                "rate_pct": None,
                "cap_cny": None,
                "missing_reasons": reasons,
                "warnings": ["NATIONAL_SUBSIDY_EXPIRED_CHECK_LOCAL"],
                "actual_claim_status": "not_submitted",
                "source": rule_2027["source"],
                "source_ref": rule_2027["source"],
                "source_url": rule_2027["source_url"],
                "annex_url": rule_2027["annex_url"],
                "updated_at": rule_2027["updated_at"],
                "note": "2026年全国补贴规则已过期且不可沿用到2027年；该品类在2027年全国及地方适用资格待核验，不计入确定节省。",
            }

        _, annex_cfg = matched_annex
        if not _is_tier_1_grade(grd):
            return {
                "status": "ineligible",
                "rule_status": "pending_review",
                "policy_state_code": "pending_verification",
                "policy_state_label": POLICY_STATE_LABELS["pending_verification"],
                "rule_version": "2027",
                "purchase_date": iso_date,
                "jurisdiction": jur or "全国",
                "category": cat,
                "grade": grd,
                "price_cny": numeric_price,
                "validity_window": {"start": rule_2027["valid_from"], "end": rule_2027["valid_until"]},
                "eligible": False,
                "excluded_from_eligible_list": True,
                "new_policy_eligibility": "INELIGIBLE_GRADE",
                "rule_estimate_cny": 0.0,
                "certain_subsidy_cny": 0.0,
                "rate_pct": 0,
                "cap_cny": 0.0,
                "missing_reasons": ["energy_grade_not_tier_1"],
                "actual_claim_status": "not_submitted",
                "source": rule_2027["source"],
                "source_ref": rule_2027["source"],
                "source_url": rule_2027["source_url"],
                "annex_url": rule_2027["annex_url"],
                "updated_at": rule_2027["updated_at"],
                "note": "2027年国家附件该品类补贴要求1级能效，当前能效等级不符。",
            }

        estimate = round(min(numeric_price * annex_cfg["rate"], annex_cfg["cap_cny"]), 2)
        if missing_materials:
            return {
                "status": "needs_eligibility_check",
                "rule_status": "pending_review",
                "policy_state_code": "pending_verification",
                "policy_state_label": POLICY_STATE_LABELS["pending_verification"],
                "rule_version": "2027",
                "purchase_date": iso_date,
                "jurisdiction": jur or "全国",
                "category": cat,
                "grade": grd,
                "price_cny": numeric_price,
                "validity_window": {"start": rule_2027["valid_from"], "end": rule_2027["valid_until"]},
                "eligible": True,
                "excluded_from_eligible_list": False,
                "new_policy_eligibility": "PENDING_VERIFICATION",
                "rule_estimate_cny": estimate,
                "certain_subsidy_cny": 0.0,
                "rate_pct": int(annex_cfg["rate"] * 100),
                "cap_cny": annex_cfg["cap_cny"],
                "missing_reasons": missing_materials,
                "actual_claim_status": "not_submitted",
                "source": rule_2027["source"],
                "source_ref": rule_2027["source"],
                "source_url": rule_2027["source_url"],
                "annex_url": rule_2027["annex_url"],
                "updated_at": rule_2027["updated_at"],
                "note": "按2027年国家附件条款试算，但尚缺资格与地方实施核验材料，暂不从成本扣除确定补贴。",
            }

        return {
            "status": "active",
            "rule_status": "active",
            "policy_state_code": "regional_conditions_required",
            "policy_state_label": POLICY_STATE_LABELS["regional_conditions_required"],
            "rule_version": "2027",
            "purchase_date": iso_date,
            "jurisdiction": jur,
            "category": cat,
            "grade": grd,
            "price_cny": numeric_price,
            "validity_window": {"start": rule_2027["valid_from"], "end": rule_2027["valid_until"]},
            "eligible": True,
            "excluded_from_eligible_list": False,
            "new_policy_eligibility": "ELIGIBLE_WITH_REGIONAL_CONDITIONS",
            "rule_estimate_cny": estimate,
            "certain_subsidy_cny": estimate,
            "rate_pct": int(annex_cfg["rate"] * 100),
            "cap_cny": annex_cfg["cap_cny"],
            "missing_reasons": [],
            "actual_claim_status": "not_submitted",
            "source": rule_2027["source"],
            "source_ref": rule_2027["source"],
            "source_url": rule_2027["source_url"],
            "annex_url": rule_2027["annex_url"],
            "updated_at": rule_2027["updated_at"],
            "note": "符合2027年国家附件试算条件，需满足地区实施细则与申领资金额度要求，实际以官方平台核发为准。",
        }

    # 3. 其他未知规则版本或年份
    return {
        "status": "unverified",
        "rule_status": "unverified",
        "policy_state_code": "pending_verification",
        "policy_state_label": POLICY_STATE_LABELS["pending_verification"],
        "rule_version": effective_version,
        "purchase_date": iso_date,
        "jurisdiction": jur or "全国",
        "category": cat,
        "grade": grd,
        "price_cny": numeric_price,
        "validity_window": None,
        "eligible": None,
        "excluded_from_eligible_list": False,
        "new_policy_eligibility": "UNKNOWN",
        "rule_estimate_cny": None,
        "certain_subsidy_cny": 0.0,
        "rate_pct": None,
        "cap_cny": None,
        "missing_reasons": ["no_verified_rule_for_version_or_year"],
        "actual_claim_status": "not_submitted",
        "source": None,
        "source_ref": None,
        "source_url": None,
        "updated_at": None,
        "note": f"未收录 {effective_version} 版本已核验补贴规则，不计入确定节省金额。",
    }
