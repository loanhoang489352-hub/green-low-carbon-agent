# 画像动态更新、阶段模型与个性化现状只读核查

日期：2026-12-06。用户问题：当前画像是否动态更新、阶段模型是否正式发挥作用、绿色低碳智能体是否个性化。本轮仅核查与归档；产品源码、配置、生产数据和部署均未修改。

## 范围与依据

- 先读 `docs/PROJECT_MEMORY.md` 和既有记忆/出行/Agent 差距实施记录，再核对实际代码。受管运行状态 `run_id=84b4667e034647ad96edc31805812810`，`running`、`local_ready=true`，服务和隧道重启均为 0；指向 release `.public-run/releases/20261120-222250-7dff60`。这只是只读状态，不是本轮公网交互验收。
- 工作区与该 release 的 10 个关键文件 SHA256 相同：`agent/core.py`、`agent/response.py`、`llm/client.py`、`user_profile/user_profile.py`、`dynamic_updater.py`、`inferred_updates.py`、`theory_profile.py`、`personalized_recommender.py`、`agent/travel/route_handler.py`、`agent/energy/handler.py`。
- 测试：`$env:PYTHONPATH='src'; python -m pytest tests/test_p4d_stage_prompts.py tests/test_theory_profile_b2_20261117.py tests/test_energy_personalization.py tests/test_travel_advice_20261206.py -q -p no:cacheprovider`，86 passed、4 个 `datetime.utcnow()` deprecation warnings。首次在只读沙箱运行因 Python 无可写临时目录失败，授权环境中重跑成功。测试使用合成用户和临时存储；未调用真实用户画像、模型或公网。

## 发现

1. **画像确实按事件动态更新，但有证据分层。** `core.chat_enhanced` 先执行 `apply_explicit_profile_updates`，在允许保存的模式下把明确自述通过主画像事务写入，随后刷新读取；`dynamic_updater.analyze_message` 抽取话题兴趣和行动报告，`apply_inferred_learning` 将兴趣写为 `inferred`，并可把符合规则的自报行动写入行动历史。问卷答案可更新正式 `eco_profile.behavior_stage`。只看不存模式不落本轮个人信息。画像不是每轮都发生事实变更，解析失败或表达不明确时不应声称已保存。
2. **阶段有两套边界。** 全局五阶段默认 `意向`，可由问卷/明确更新改变。`get_suggestion_strategy` 返回各阶段不同的重点、强度、复杂度、语气；`PersonalizedRecommendationEngine.generate_recommendations` 根据阶段筛选行动难度和数量。针对具体行为的 B2 阶段证据由 `theory_profile.mine/merge` 记录：明确自述可接受，派生推断需审核；`prompt_context` 只给相关目标的已确认自述，不把泛话题关键词提升为全局阶段。`dynamic_updater.analyze_message` 的 `behavior_indicators` 初始化为空且没有填充调用，故一般聊天不会自动改正式全局阶段。
3. **旧 P4-D Prompt 测试不足以证明主模型回答按五阶段生成。** `core.py` 将阶段策略字段合并进 `personalization_ctx` 并返回响应元数据；但主普通增强路径 `ResponseGenerator.generate_with_llm` 调用 `llm.build_chat_prompt`，该构造器接收原始 `user_profile` 而没有接收 `personalization_ctx`，实际没有调用 `llm.build_system_prompt`。`build_system_prompt` 的单元测试仅证明遗留构造器能输出五阶段字段。主 Prompt 仍携带历史全局阶段标签、当前目标相关已确认 B2 自述和回答长度偏好；ReAct 分支也携带全局阶段标签。没有证据显示 `focus/suggestion_intensity/action_complexity/tone/example_focus` 在主模型分支直接驱动生成。离线模板分支的阶段后缀及推荐卡确实有阶段差异。
4. **个性化已在部分业务决策落地。** 一条日常行动和推荐卡按阶段、确认/推测兴趣、拒绝话题、反馈、省钱偏好、收入/家庭等筛选；家庭节能每轮刷新主画像，合并家庭人数、设备、本轮任务优先级与明确约束，排除已完成和不适用措施；点到点出行在路线核验后按本次方式/天气/已存通勤习惯给有限建议。通用模型 Prompt 使用画像摘要、相关证据、Wiki、工作/长期记忆和本轮消息。出行路线主体不由五阶段策略排序；家庭节能 Planner 的家庭参数与优先级也不读取全局五阶段作为核心排序条件。
5. **效果尚无自然人证据。** 本轮 86 个测试说明代码路径在合成场景下可用；没有检验实际用户是否理解、采纳、持续行动或真实减碳。已有 `agent-gap-priorities-2026-12-06.md` 也把业务结果闭环列为未验证项。

## 状态、限制与下一步

本轮状态：只读分析完成；源码/配置/生产数据/部署变更 0，回退不适用。尤其不能用响应元数据中存在阶段策略来宣称模型已经按策略生成。若后续要优化，应先设计并验证：把阶段策略以目标相关、带来源和审核状态的方式送进当前真实 Prompt；在路线和家庭领域分别定义阶段可影响的决策环节；用独立任务与原成功场景对照，观察最终建议差异与退化，再研究用户采纳效果。
