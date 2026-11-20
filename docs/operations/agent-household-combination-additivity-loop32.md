# 第三十二轮：家庭措施组合可加性

2026-11-02，Asia/Shanghai。承接第三十一轮，依据[先行设计及反例补强](../design/agent-household-combination-additivity-loop32.md)。A06首个有限切片状态：**已设计、已实现、隔离验证通过、未部署**。设备端用途实测基线、联合效果公式和完整A06仍未完成；11项与心跳`automation`保持ACTIVE。

## 实际改动

新增纯`energy/combination.py`。按原quantified_fields口径分别处理钱、碳、电、水，保留独立行动参考和、已量化/未知数量；原单行动合规值及真0保持。两个及以上行动没有已分摊共同基线/联合模型时，combined_value全部为None，即使不同设备或只有一项能量化，也不把未知当0或假定已证明独立。

exact既有模板ID给出可能共享scope及原1-based位置：空调、燃气灶、淋浴流量/时长、电热水等；短淋浴只有原指标明确量化电热kWh时才进入电热水scope，不猜热源。待机仅提示设备用量边界未分摊，不归到某台设备；未知/重复ID保原位置和计数，不回显自由ID或丢掉后声称覆盖完整。参考和溢出保持None，严格JSON无NaN/Infinity。baseline_status=not_allocated、joint_model_status=not_calibrated、verified_savings=None，不是已测端用途分布或确定重叠量。

`variants.summarize_actions`的annual_saving_cny/co2改为安全组合值，原参考和另存independent_action_reference_sum_*，附combination_assessment。原quantified_fields、候选/变体筛选、顺序、权重、单行动估算及Jev均保持。EnergyPlan保legacy total_*列式值，增加明确totals_basis；to_dict按实际actions派生full/variant summary，随原plan_json保存。旧load不信任旧摘要，按原行动重算，无DDL。

HTML报告重算full及实际variant摘要，不接受旧预先求和值；header/variant/类别图的未知组合显示“暂不合计”、图值None，不从legacy total复活。单项公式、数值和真0仍可看。独立energy API变体保原picks/legacy total并附实际子集摘要。门户normal/echo/level2同一守卫：仅实际1项、新schema/count/metric状态计数、outer annual=inner combined=原行动有限非负值一致时显示单项参考；多项、旧或矛盾摘要均不显示合计，null不reduce回填。

WeeklyEnergy仅在原snapshot替换所选1–3件后重算新saving_summary，原幂等、换周、自报反馈不改。**周快照的旧total和原variant元数据仍是legacy全方案数据，不能将整个周JSON称为统一子集产物。**TodayCard和冷历史卡本无组合合计，本轮不扩schema。聊天保原“年度参考/尚未实测/非保证收益”提示，并按真实行动数说明多行动暂不合计；原command/JSON/SSE/jobs与保存正文保持。

## 实际验证及失败

[最终结果](evidence/architecture-loop32/cycle32-result.json)、[完整SHA](evidence/architecture-loop32/evidence-sha256.json)、[本轮diff](evidence/architecture-loop32/cycle32.diff)。

- 修前2个真实反例失败：同空调两行动直接汇总30；门户null总量回退求和。[修前XML](evidence/architecture-loop32/baseline-tests.xml)。首次JS夹具未stub window，原错误另保，修正夹具后才取这两项真实失败，不将fixture错误伪称产品证据。
- 新增正式38例，含单项真0/非有限/年度口径、四指标、多行动仅一量化/不同设备、exact共享scope/未知重复位置、无热源不猜、溢出、隔离plan_json/旧摘要重开/原command重放、周子集、报告伪summary重算、三HTTP入口和门户旧/矛盾摘要。[完整候选中提取的新例](evidence/architecture-loop32/new-tests-from-candidate.xml)，不重复计重跑。
- 首相关269过；门户和聊天补强后最终9模块**284通过、83既有弃用警告，29.96秒**，[相关XML](evidence/architecture-loop32/related-tests.xml)。原fast_response十例保持原断言全过。
- 实现者自测30通过，[规则报告](evidence/architecture-loop32/combination-review/implementation-review.md)；消费者初15及补强3通过，内部Node13/25场景分别计在单个pytest内，[消费报告](evidence/architecture-loop32/consumer-review/consumer-review.md)。这些是实施自测，不称独立任务质量金标。
- 独立最终**18项候选路径守卫下通过，0.94秒**，[报告](evidence/architecture-loop32/independent-audit/independent-review.md)、[最终XML](evidence/architecture-loop32/independent-audit/final-candidate-tests.xml)。10输入/9本轮产品SHA与候选一致；明确读取候选web。原14通过及后来发现的旧summary边界反例保留，不以初通过掩盖新发现。冻结旧web在normal/echo/level2三入口各assert失败，新web同输入各通过；单项13.12345不因reference_sum的三位舍入而误拒。
- actual-release累计限定候选**62文件（33新增，含2离线evaluation）/72模块/1976项：1972通过、4跳过、99弃用警告，289.14秒**，[最终XML](evidence/architecture-loop32/candidate-tests.xml)。99为原94加本轮5个受控方案触发的既有utcnow警告。loop累计新增1146专项；不是成功率或真实节能收益。
- [foundation](evidence/architecture-loop32/task-gate-report.json)8类39条件通过，11模型/10工具admission、65受控传输；contract_passed=true、**release_eligible=false**，真实服务与独立质量门禁仍待。

首次完整候选1971例为1965过/2失败/4跳过，299.05秒，[原XML](evidence/architecture-loop32/before-portal-revalidation-candidate-tests.xml)：chat_summary替换提示漏掉既有“尚未实测/保证收益”含义，已先补设计再恢复原可读提示；原测试未放宽。独立另发现旧summary有数值但无新assessment，或outer与inner矛盾仍显示组合值，虽新API已重算安全，跨版本输入也须拒绝；修前来源/脚本/输出和补强前材料完整保留，再按新SHA跑最终完整套。

根新测试初31过/2错为load_plan调用夹具误传2参数，仅修成原单参并核对owner；一次相关命令引用不存在的报告模块，收集0项，改为已核对的9模块；原日志保留。独立初13导入错误/1 Node过仅因纯脚本未设PYTHONPATH，命令补src后原14过，后来实证仍推翻其初次无阻断结论。没有为绿化改原计算、排序、权限或预算。

主命令：

```text
.venv/Scripts/python.exe -m pytest tests/test_household_combination_loop32.py tests/test_household_constraints_loop30.py tests/test_profile_energy_experience_20261028.py tests/test_energy_personalization.py tests/test_energy_no_hallucination.py tests/test_carbon_scenario_estimation.py tests/test_energy_weekly.py tests/test_energy_handler_loop12.py tests/test_energy_fast_response.py -q --junitxml=.dev-run/architecture-loop32/related-tests.xml
.venv/Scripts/python.exe .dev-run/architecture-loop32/verify_compatibility.py
.venv/Scripts/python.exe .dev-run/architecture-loop32/build_candidate.py
.venv/Scripts/python.exe .dev-run/architecture-loop32/run_candidate.py
```

完整套因上述新产品修正运行2次，分别保原来源/失败和最终结果，不额外重复已过套。本机传输/Node/子进程沿正常审批，无拒绝/绕过；全部隔离合成库/账号与受控模型工具，没有真实模型/地图请求或旧4次额度复用。原生JS渲染函数通过不等于浏览器布局或真实用户交互验收，未做新的浏览器布局验证。

## 基线、发布和回退

冻结8既有来源，与loop31候选/实际release一致；其他53累计来源SHA保持，Python指定函数之外AST相同，门户渲染区外文本相同，[核对](evidence/architecture-loop32/compatibility-check.json)。`policies.py`唯一已知workspace dirty仍不带入，候选取实际release，碳因子、检索/Jev、模型参数/排序不改。原single action及legacy totals兼容，不将新None伪记为0。

没有部署、生产schema迁移或受管重启；实际release仍`20261013-002655-93aa2b`，greenagent.top/data-prod/8001/命名隧道/网络保持。限定候选和备份/回退源码已准备，不把本地验证称发布证据，不消耗剩余重启授权。

回退仅恢复本轮8冻结来源、停用新combination模块及专项接线，保其他dirty与任务/Run/消息/动作。新摘要为派生JSON，旧读可忽略，不删除数据或盲目重放。生产未改，无线上回退操作。

A06实测设备/端用途Baseline、季节/人数/电价与联合效果公式、采购成本净额仍待；A04字段版本/token、A05全天可行性、A09统一PlanArtifact/各视图/跨库交付、A10可比自然人基线及A11真实provider/可选引擎/独立质量与受管发布仍未完成。既有auth超时、家庭pre-model异常延迟仍未定位，不因本轮通过称已修。后续需用户审阅的公式参数/模型/阈值/检索/Jev先列具体表，真实服务先列新载荷和预算；继续其他独立工作，不编造实测或关闭心跳。
