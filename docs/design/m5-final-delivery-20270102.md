# Wave 4（最终收官波次）设计方案：M5 绿色消费、低碳饮食、8/8 全量技能包与毕业论文三大实验评测

- **日期**：2027-01-02
- **任务 ID**：`task_3e42ba6d03e5`
- **依据**：[green-agent-delivery-20270102.md](green-agent-delivery-20270102.md) · [green-agent-research-20270102.md](green-agent-research-20270102.md)
- **范围**：本地全量实现、隔离 Python 回归与 4 视口 Playwright 验收（本波不上线、不 `git push`，验收完成后等待群主统一批准发布）。

## 1. 四条无重叠并行轨道

| 轨道 | 目标与核心契约 | 独占文件集合 |
|---|---|---|
| Track 1 (M5: 绿色消费 LCA) | 并行评估 `keep_or_repair`/`secondhand`/`new_high_efficiency` 年化碳排区间（二手隐含碳 `[0.20, 0.30]` 禁记 0）、缺品牌 PCF 标 `category_average`+`is_estimated=True`、反漂绿硬护栏拦截「绝对零碳/零排放/100%环保/完全无碳」、14 寸笔记本手算基准与用电重叠边界 | `src/agent/tools/green_consumption_lca.py`, `tests/test_m5_green_consumption_lca_20270102.py` |
| Track 2 (M5: 低碳饮食 LCA) | 7 大类中国食材 LCA 区间 + 每周 `1 <= K <= 2` 餐温和替换（禁全周强制全素）+ 过敏原/忌口硬排除 + 蛋白下限 `P_swap >= max(20g, 0.85 * P_orig)` + 严格减碳过滤 + 不可覆盖 `medical_disclaimer` 常量（拦截临床/治疗/替代药物）+ 150g 牛肉盖饭手算基准 | `src/agent/tools/low_carbon_diet_lca.py`, `tests/test_m5_low_carbon_diet_lca_20270102.py` |
| Track 3 (第 7/8 号包上线 -> 8/8 全上线) | 补齐 2 个 M5 真实 3 层原子技能（共 27 个）、上线 `green-consumption-pack` 与 `low-carbon-diet-pack`（8/8 全部上线可 4-Tab CoW 编辑且首步可跑通）、前端 M5 反漂绿与非医学声明卡片及 4 视口 Playwright 验收 | `packs/green-consumption-pack/*`, `packs/low-carbon-diet-pack/*`, `skills/{green-consumption-lca,low-carbon-diet-swap}/*`, `src/skill_market/{catalog,files,packs}.py`, `web/skills.js`, `tests/m5_final_verify_20270102.cjs` |
| Track 4 (毕业论文三大实验评测) | `m5-thesis-eval-v1` 可复现离线评测协议（`dataset_sha256`、`random_seed=42`、`git_commit`），覆盖实验一（多目标决策）、实验二（动态干预与三态坚持率解耦）、实验三（IPMVP Option C 四门禁），生成 `docs/operations/thesis-eval-sample-20270102.json` | `src/evaluation/thesis_eval_protocol.py`, `scripts/run_thesis_eval_m5_20270102.py`, `docs/operations/thesis-eval-sample-20270102.json`, `tests/test_m5_thesis_eval_protocol_20270102.py` |
