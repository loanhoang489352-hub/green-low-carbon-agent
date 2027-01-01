# RAG 检索质量评估报告 — subset=curated

- 集合: `green_agent_knowledge`
- 总 query 数: **33**

## 总体指标

| 指标 | 值 |
|---|---|
| hit_rate@5 | 0.7879 |
| mrr@10 | 0.6296 |
| ndcg@10 | 0.6906 |

## 分类 hit_rate@5

| 类目 | hit_rate@5 |
|---|---|
| CCER | 1.0000 |
| 出行 | 1.0000 |
| 认证 | 1.0000 |
| 适应气候变化 | 1.0000 |
| 补贴 | 1.0000 |
| 省级低碳 | 0.8000 |
| 碳交易 | 0.6667 |
| 垃圾分类 | 0.6667 |
| 政策 | 0.3333 |
| 碳足迹 | 0.3333 |

## 未命中明细(7 条)

- **query**: `全国碳排放权交易市场最新管理通知`  (类目: 碳交易)
  - 期望 slug: `2026_national_carbon_market_notice`
  - top-3 实际: ['中国碳排放交易网_更新_20260614_180502', '中国碳排放交易网_更新_20260614_180502', '中国碳排放交易网_更新_20260614_180502']
- **query**: `发电行业核查工作要求`  (类目: 政策)
  - 期望 slug: `2026_power_sector_carbon_guide_update`
  - top-3 实际: ['2026_national_carbon_market_notice', '中国碳排放交易网_更新_20260614_180502', '中国碳排放交易网_更新_20260614_180502']
- **query**: `国家双碳战略主要方向`  (类目: 政策)
  - 期望 slug: `national_policy`
  - top-3 实际: ['b1999a4845a38569', '中国碳排放交易网_更新_20260614_180502', '中国碳排放交易网_更新_20260614_180502']
- **query**: `家庭日常低碳生活习惯`  (类目: 垃圾分类)
  - 期望 slug: `daily_living`
  - top-3 实际: ['green_travel_guide', 'shanghai_low_carbon', 'shanghai_low_carbon']
- **query**: `产品碳足迹核算标准`  (类目: 碳足迹)
  - 期望 slug: `carbon_footprint_standard`
  - top-3 实际: ['national_policy', '6f747fb7421e877f', '0257_节能与综合利用司']
- **query**: `温室气体排放因子数据库 v2`  (类目: 碳足迹)
  - 期望 slug: `2026_ghg_emission_factor_db_v2`
  - top-3 实际: ['2025_provincial_ghg_inventory_guide', '2025_provincial_ghg_inventory_guide', '2026_national_emission_factor_database_v2']
- **query**: `广东省低碳发展规划`  (类目: 省级低碳)
  - 期望 slug: `guangdong_low_carbon`
  - top-3 实际: ['beijing_2026_low_carbon_call', '中国碳排放交易网_更新_20260614_180502', '中国碳排放交易网_更新_20260614_180502']