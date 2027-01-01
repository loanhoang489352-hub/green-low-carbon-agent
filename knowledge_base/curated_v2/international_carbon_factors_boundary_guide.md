---
title: 国际权威排放因子库（IPCC EFDB / UK DESNZ / US EPA / OWID）与中国本土口径边界对照
domain: policy
category: carbon
authority_tier: A
evidence_status: verified_current
storage_class: vector_text
source: IPCC TFI / UK DESNZ / US EPA / Our World in Data
source_url: https://www.ipcc-nggip.iges.or.jp/EFDB/main.php
valid_from: 2025-01-01
verified_at: 2026-12-27
---

# 国际权威排放因子库与中国本土口径边界对照

## 1. 四大国际开放基准库概览

1. **IPCC EFDB（政府间气候变化专门委员会排放因子数据库）**
   - 入口：`https://www.ipcc-nggip.iges.or.jp/EFDB/main.php`
   - 定位：全球国家温室气体清单基准方法学（2006 指南与 2019 修订版）与同行评审排放因子总库，用于国际核算方法学校验与缺省参数兜底。
2. **UK DESNZ / DEFRA GHG Conversion Factors（2024/2025）**
   - 入口：`https://www.gov.uk/government/collections/government-conversion-factors-for-company-reporting`
   - 定位：全球最细分的 Scope 1/2/3 活动转换因子（开放 XLSX），涵盖城际铁路、地铁、公交、航空（短途/长途含辐射强迫）、纯电/混动/燃油车按排量细分、酒店住宿与废弃物处理。
3. **US EPA GHG Emission Factors Hub**
   - 入口：`https://www.epa.gov/climateleadership/ghg-emission-factors-hub`
   - 定位：美国组织级碳核算基准表（对齐 IPCC AR5/AR6 全球变暖潜势 GWP），涵盖固定燃烧、移动源、eGRID 分区电力与供应链运输。
4. **Our World in Data (`owid/co2-data`, CC BY) & Climatiq OEFDB**
   - 入口：`https://github.com/owid/co2-data`
   - 定位：开放协议（CC BY）机器可读 CSV/JSON 宏观能源结构与全球各国电力碳强度对比数据集。

## 2. 跨国因子严禁混用的 3 条核算红线

1. **电力因子严禁跨国套用**：英国电网清洁度高（约 `0.20 kgCO₂e/kWh`）、美国 eGRID 差异大，中国家庭与境内电动车核算**必须使用中国生态环境部 2023 省级/区域电力因子**（全国平均 `0.5306 kgCO₂/kWh`），绝不可套用欧美电网因子。
2. **交通因子优先中国本土实测**：中国高铁、城市纯电公交与地铁满载率高于欧美，优先采用中国交通排放参考区间与生态环境部核算指南；仅当国内尚无细分项（如国际跨洲航班辐射强迫因子或特定酒店住宿因子）时，方可引用 UK DESNZ / IPCC 并**显式注明「采用 UK DESNZ/IPCC 国际参考口径，非中国本土实测」**。
3. **GWP 口径一致性**：比较甲烷（CH₄）、氧化亚氮（N₂O）与 CO₂e 总量时，须说明采用 IPCC AR5 还是 AR6 100 年期 GWP 口径，避免不同报告间直接相减。
