---
title: 2018年北京交通因子的历史计划情景参考
slug: beijing_transport_reference_2018
category: evidence
source_url: https://sthjj.beijing.gov.cn/bjhrb/index/xxgk69/sthjlyzwg/ydqhbh/10904800/2020121408540347470.pdf
publisher: 北京市生态环境局公开；项目文件编制方北京百度网讯科技有限公司
published_at: '2020-12-14'
retrieved_at: '2026-10-14'
authority_tier: A
entity_type: metric
factor_data_year: 2018
valid_from: '2018-01-01'
valid_to: '2018-12-31'
validity_status: historical_verified
region: 北京
gas_scope: CO2
accounting_boundary: 历史交通运行能源参考情景
---

# 2018年北京交通因子的历史计划情景参考

[《百度北京低碳出行项目设计文件》](https://sthjj.beijing.gov.cn/bjhrb/index/xxgk69/sthjlyzwg/ydqhbh/10904800/2020121408540347470.pdf)报告日期2020年11月30日，第11页表8列出以2018年度数据计算的参数：公交0.054、轨道0.0286、出租车0.27、高碳出行加权平均0.25 kgCO2/(人·km)。这不是2026年全国通用因子，也不是每辆燃油车的当前实测能耗。

## 计划粗估公式

`一次出行CO2情景kg = 该方式真实线路距离km × 历史参考因子kgCO2/(人·km)`

高德提供预计路线，不能证明已经完成行程。每个方案使用自己的线路长度；不能给所有方案套同一段直线距离。自驾能源、能耗和乘员数未知时，0.25仅作为明确标注的高碳代理情景，电动车及多人合乘可能明显更低。北京以外地点使用这一参考时，需提醒存在地区迁移误差。

## 公交和地铁分段

已取得完整分段时：`Σ(分段km × 分段方式参考因子)`。同一段的多条备选公交线路只选一条，不能重复相加。步行连接段按车辆直接运行0计；该边界不包含人体代谢、车辆制造或基础设施。

没有完整组成时，展示从全程步行到全程公交的组成情景范围；区间不是统计置信区间，中值只是演示量级。铁路等尚未接入的方式不能套公交因子。普通骑行的车辆直接运行0也不代表全生命周期0；历史项目表中的骑行参数属于另一方法边界，不能混用。

## 当前核证标准边界

现行已接入知识条目[DB11/T 3043—2024正式标准](https://sthjj.beijing.gov.cn/bjhrb/index/xxgk69/zfxxgk43/fdzdgknr2/zcfb/dfbz87/543356664/2024071011234084400.pdf)以综合出行情景为基线，方式因子需由主管部门发布，需监测及去重。当前历史计划情景不会自动满足该核证标准，不进入实际排放或实际减排账本。
