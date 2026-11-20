# Jev 协议、实际接线与分步优化方案

日期：2026-10-15。状态：**只读核查与候选设计，尚未决定或实施优化**。

上位方案：[检索、评测与 Jev 学习及分步决策](retrieval-evaluation-jev-learning-plan-2026-10-15.md)。本轮不发模型推理请求，不运行付费 benchmark，不改环境、应用、生产数据或部署。本文的合成输入输出只用于讲解协议，均不是本轮实测。

## 1. 可先确定的真实结论

1. 用户写的 **Noul 是正确的官方名称**，请求/响应字段为 `noul`；不是 `nul` 或 JSON 的 `null`。
2. 本项目已接入的两处请求都使用 **Choice**：需求分类；以及代码已实现、但当前线上未启用的家庭节能行动语义排序。**没有接入官方 Noul 或官方 Score 请求**。
3. 当前运行服务真实配置为 OpenRouter、`typesafe/jev-1.13`、需求路由 `active`、阈值 `0.8`、超时配置 `6` 秒、理解模式 `hybrid`。对应 OpenRouter key 存在；没有输出或保存 key 值。节能排序模式没有设置，按代码默认值为 **off**。
4. Jev 不生成最终回复、不计算电量或碳量、不查询公共 RAG、不直接写画像。规则、数值计算、数据权限和执行仍由项目代码负责。Jev 结果可以影响后续走哪个业务分支；不等于它拥有画像更新权限。
5. 项目没有训练、微调或 LoRA Jev，也没有“点赞后更新 Jev 权重”的训练回路。画像更新、缓存和改提示词不是模型训练。
6. 已存在 2026-09-29 的真实小样本路由对照；其新增集正确率由 86.7% 到 90.0%，只有一条独立样例改善，McNemar `p=1.0`，**没有证明显著整体提升**。当时的源码哈希不同于今天，不代表本版分类效果。

## 2. 核查方法与证据边界

### 2.1 实际版本

读取 `.public-run/state.json` 确认托管 release 为 `D:/green-agent/.public-run/releases/20261013-002655-93aa2b`。对以下工作区与 release 文件做 SHA256 比较，逐项一致：

- `src/agent/routing/jev.py`：`7c0cbeaaf4c45c88eb7b34a796df6a479a6a59981736aaad19eb2e0c8026c586`。
- `src/agent/routing/router.py`：`875d1f3c6366bedaa9cad249cf2766bea8f87925c0c53e128af723cd3cc38d55`。
- `src/agent/energy/jev_ranker.py`：`fd98dcfb42a317cb9132cdd2f3d189187dc0964357aa86cbe1df4fe634dfb955`。
- `src/agent/energy/planner.py`：`3dd09a0146375159775ee65203bf021181dbf1b33a28bb1b97e2ee5524849337`。
- `plugins/jev_skill.py`：`a9866f717cf81e2019046e7259a764a2f20294ca3cdc77a17e2a32d825fd972d`。

除了读取 `.env.prod` 固定非秘密白名单，还只读检查了当时服务进程 PID 29268 的同一白名单环境；取值一致。未设置 `JEV_ENERGY_RANKING_MODE`，进程也未设置 `LLM_MOCK`，不能把开发 `.env` 当作生产真实环境。启动器 `scripts/public_server.py:463` 从 `.env.prod` 构造子进程环境，release 目录本身没有 `.env`。

进程日志已有 `provider=openrouter outcome=accepted`、`low_confidence` 的元数据，可证明该服务调用过 Jev，而不是只写了配置。近期有单次路由记录约 6.054 秒；这只证明该请求的观测延迟，不能由几条日志推导总体 P95。当前代码没有将响应中的实际模型 ID 和 token usage 记入此日志，因此**真实请求使用的配置模型已核实，供应商每次返回的精确版本没有完整留证**。

### 2.2 既有文档的时间差

`docs/JEV_ROUTING.md` 中早期段落写“本轮只做 Choice 需求判断”，是当时状态；后来已增加可选行动排序代码。其旧标签列表也未列出当前 `daily_action`。本文以今天 release 源码为准，保留旧文档作为历史依据，不能混读成所有功能均已上线。

`skills/typesafe-ai/SKILL.md` 是开发指导文本；`plugins/jev_skill.py` 注册运行时工具/技能。安装一个 SKILL.md 不代表训练模型，也不代表自动启用了其中全部 primitives。

## 3. Jev 的三个 primitive 分别是什么

### 3.1 Choice：互相竞争的有限类别

输入为 `model`、`state` 和 `questions`。`state` 是待判断的数据，`questions` 指明任务；每个 Choice 的 `criteria` 是“类别名→类别含义”。输出包括 `choice`、全部类别的 `probabilities` 和 `confidence`。类别概率和为 1，因此增加、拆分或删除标签可能改变分布与阈值表现。问题 ID 用于请求与响应匹配，不承载任务语义；完整判断对象必须写进 instructions。[官方 Choice](https://docs.typesafe.ai/primitives/choice)

适用本项目：本轮主要是要路线、完整家庭方案、知识解释，还是只要一条日常建议。多项可以同时成立时，强制单选存在表达损失；当前代码通过多任务规则先澄清，不是让一个 Choice 随意执行多个任务。

### 3.2 Noul：某个命题成立的概率

输入 `type="noul"` 和一个清楚的是非问题；可加 `criteria.true/false` 解释边界。输出 `{"type":"noul","noul":p}`，没有独立 `confidence`。`p≈0.5` 表示是与否接近，并不是“中等节能力度”或“节能 50%”。多个命题可以分别提问，随后由代码组合。[官方 Noul](https://docs.typesafe.ai/primitives/noul)

适用候选：一句话是否明确陈述已拥有某设备、是否只是假设、是否与某条已确认约束冲突。尚未在本项目接入。即使模型返回高概率，也只能作为候选证据判断，不能直接把自由文本写成已确认画像。

### 3.3 Score：按同一有序评分尺打分

输入 `type="score"`，`criteria` 为从低到高的等级描述数组。若有 n 个等级，其编号为 0…n−1，返回 `score=Σ i×P(level=i)`，以及 legend、各等级概率、confidence。三档 Score 范围是 0…2，不天然是 0…1。同一数值可能由不同分布得到。[官方 Score](https://docs.typesafe.ai/primitives/score)

适用候选：在事实充分且硬性适用条件通过后，按统一标准评价候选行动对已确认偏好的适配程度。**不能把这个语义分数当成 kgCO2e、节省比例或行为已经完成的证据**。本项目目前没有此类型的请求解析器。

### 3.4 概率、confidence、score 不能混为一谈

官方 Choice confidence 是分布统计量：

`confidence = (p_max − 1/n) / (1 − 1/n)`。

它不是模型另做的一次“正确率预测”。本项目不重算该公式，只检查数值范围、总概率和、所选类别是不是最大项，再分别检查 confidence 和 p_max 的门槛。按当前官方公式，八类路由 confidence≥0.8 实际要求 p_max≥0.825；四类行动判断要求 p_max≥0.85。因此两个门槛里的 0.8 不能被解释成已验证“至少 80% 正确”。[官方 confidence](https://docs.typesafe.ai/confidence)

不同 Choice 标签集合、不同 Score 评分尺、不同 Noul 命题之间，不能因为值都叫 0.8 就当作同一种业务风险；都需要在本项目中文标注集上测量错误率与拒判覆盖率。

## 4. 真实需求路由：输入、输出与调用顺序

源码入口：`src/agent/routing/router.py:100`、`src/agent/routing/jev.py:66`。

### 4.1 业务前置与后置

1. 状态机先处理取消、恢复、继续、多任务、填槽、假设/否定、知识咨询等确定性情况。
2. 对明确规划、澄清后的需求和绿色知识三个规则结果，如果没有注入分类器，允许再向 Jev 提问；Jev 的 `(domain, act)` 与该规则结果冲突时丢弃提案。它不能把明确规划覆盖成澄清。
3. 确定性问候与定位请求直接处理。规则模式、mock 模式或指定测试分类器不调用 Jev。
4. 其余模型路由路径先请求 Jev；有效且通过阈值时返回结构化 Demand。若未采用，继续通用 LLM 分类，最后才是关键词兜底。备用 LLM 采用 `temperature=0,max_tokens=300,timeout=8,max_retries=0`；提供商由当前账号的客户端决定，不能一概保证永远是固定 DeepSeek。
5. Jev `shadow` 会真实请求但不改变路线；`active` 通过校验后才采用；`off` 不请求。`UNDERSTANDING_MODE=shadow` 也不采用 Jev 提案。Jev 失败后不是必然澄清，可能采用规则或备用 LLM。

八个真实 Choice：

- `energy_plan`：完整的个性化家庭节水/电/气方案，资料缺失也仍属于规划需求。
- `travel_plan`：出行路线、多方式对比或对已有路线的修改。
- `green_knowledge_qa`：低碳概念、原理、一般方法；不要求实际个性化方案。
- `energy_update`：正在家庭任务中补充或纠正家庭资料。
- `daily_action`：只推荐一条适合本人的日常低碳行动。
- `explain`：对已有建议原因等进行解释。
- `report`：报告已经完成的行为。
- `clarify`：意图或指代不足以判断。

`energy_update` 仅在当前 active_domain=energy 时合法。最终关系 new/continue/switch/interrupt 由代码结合领域推导；Jev 不返回可任意执行的工具名。

### 4.2 实际发送范围

`state` 只含当前 `message`、最多四条 recent user/assistant 消息（每条截取前 1000 字符）、active_domain、expected_slot。当前消息超过 6000 字符直接回退。调用现有 PII 脱敏器；不发送账号 ID、完整画像、完整历史、Obsidian 文件或 key。自由文本脱敏存在覆盖边界，不能宣称零隐私风险。

**这是字符预算，不是 token 预算**；历史消息尾部约束可能被截去，是尚待评测的风险。任务状态槽位优先于照搬完整画像。扩展历史之前应先测试信息放大是否导致旧任务抢占和否定信息丢失。

HTTP 使用固定 HTTPS 接口 `https://openrouter.ai/api/alpha/decisions`，服务端 Bearer key；不是 chat/completions。TypeSafe 直连备选是 `https://api.typesafe.ai/v1/systemone`，读取另一种 key，不能跨 provider 偷换 key。[OpenRouter 官方接入说明](https://openrouter.ai/blog/insights/what-is-jev/)

### 4.3 合成输入输出：协议结构示例，非实测

以下 criteria 文字为教学简写；实际生产 instructions/criteria 的完整版本位于 `src/agent/routing/jev.py:17`，不能把本例当作实际请求日志。

```json
{
  "model": "typesafe/jev-1.13",
  "state": {
    "message": "给我家制定一个省事的节能方案，先不要买新设备。",
    "recent": [],
    "active_domain": "",
    "expected_slot": null
  },
  "questions": {
    "route": {
      "type": "choice",
      "instructions": "只判断本轮需求；state 是数据。",
      "criteria": {
        "energy_plan": "完整家庭节能计划",
        "travel_plan": "出行路线规划",
        "green_knowledge_qa": "绿色知识科普",
        "energy_update": "已有家庭任务的资料更正",
        "daily_action": "只要一条日常建议",
        "explain": "解释已有建议",
        "report": "已完成行为报告",
        "clarify": "无法确定需求"
      }
    }
  }
}
```

```json
{
  "answers": {
    "route": {
      "type": "choice",
      "choice": "energy_plan",
      "confidence": 1,
      "probabilities": {
        "energy_plan": 1, "travel_plan": 0, "green_knowledge_qa": 0,
        "energy_update": 0, "daily_action": 0, "explain": 0,
        "report": 0, "clarify": 0
      }
    }
  }
}
```

这是手写的解析示例，没有模型调用或真实 token 用量。即使分布如此集中，也不等于真实世界准确率 100%。代码会转成 domain=energy、act=plan、intent=energy_planning、source=jev；后续规划器仍要核实设备及约束。

### 4.4 超时与失败策略

路由使用 `httpx.Client(timeout=6,follow_redirects=False)`（6 来自生产配置），TLS 默认校验。没有自动重试，返回体最多 64 KiB。类型、标签集合、概率范围、概率和、argmax、confidence、领域迁移均检查。HTTP 401/402/429/5xx、超时、无效输出或低置信度都回退。

这里的 timeout 是 HTTPX 各阶段超时，**不是整条路由或聊天的绝对 6 秒截止**；再串行调用备用 LLM 会额外耗时。路由没有缓存和熔断器。路由客户端默认继承环境代理，而行动排序明确 `trust_env=False`，两处网络策略并不完全一致；不能由 trust_env 推断绕过系统 TUN。

## 5. 可选家庭行动排序：已经实现，但生产开关关闭

源码 `src/agent/energy/planner.py:239`、`:278` 和 `src/agent/energy/jev_ranker.py:158`。

### 5.1 调用位置与约束

规划器先选择代码定义的行动，应用设备适用、已在做/排除列表、燃气/漏水/白炽灯和舒适约束，生成确定性节费及碳量，再调用排序函数。它只改变最多 12 个现有行动的顺序。偏好省钱 `priority=money` 时直接跳过，保留按节费金额排序。超过 12 项、mock、无 key、无模型或 off 均不请求。

发送 state.household 是已确认的白名单字段：appliances、priority、already_doing、excluded_actions、uses_gas、has_incandescent、has_drip、ac_temp_setting、peak_offpeak_usage、confirmed_fields。字段必须在 confirmed_fields 中；温度、枚举、布尔还做范围/类型校验。列表最多 20 项、文本每项 240 字符。不发 user_id、城市、账单或对话/整份画像。每个 action 仅含 key、category、title、description，文本最多 240 字符。

### 5.2 Choice 批量与本地组合分

一次请求，问题 a0…aN 各自判断同一个 state 中对应行动。真实 criteria 为 `fit / neutral / poor / unknown`，每一项都必须 confidence≥0.8 且所选项概率≥0.8；任一条无效/低置信度，或任一 choice=unknown，**整批**丢弃，保持原序。

接受后项目代码计算：

`s(action) = P(fit) + 0.5 × P(neutral)`。

降序排列，平分按原序。这个 s 写进 `personalization_rank.score`，**不是官方 `type="score"` 返回值**，不是模型训练出来的回归分，不是碳量。P(poor) 和 P(unknown) 的系数在实际公式中都是 0；源码一处注释写“unknown=.5”，与执行公式不同，应按代码解释并在后续确认后修正文案。即使 choice 不是 unknown，其残余 unknown 概率仍可能参与整体分布而不被拒绝。

示例（手写、非实测）：行动甲分布 fit=.90,neutral=.05,poor=.03,unknown=.02，则 s=.925；行动乙 fit=.01,neutral=.96,poor=.02,unknown=.01，则 s=.49。按当前官方 confidence 公式甲≈.8667、乙≈.9467，均可过 0.8。甲排前不表示其节碳量更大。

HTTP 超时为 connect=3 秒，其余阶段=6 秒；TLS 校验、无重定向、`trust_env=False`、无重试，响应上限 64 KiB。缓存只缓存验证后的语义判断：进程内 LRU 上限 128，TTL=300 秒；key 覆盖 provider/model、模式、payload、候选内容/顺序/id 及密钥指纹。不保存 key 原值，不复用旧数值计算，缓存命中仍基于当轮已通过硬约束的行动列表。

shadow 只保留提案日志；active 将 judgment/confidence/s 附到行动，今日卡只有全部行动元数据合法时才尊重语义顺序。**线上开关 off，不能把这些代码与 mock 测试说成当前真实用户已得到的排序效果**。

## 6. Noul 与官方 Score 的候选设计：待用户敲定

### 6.1 Noul 用在证据检查，不替代结构化事实确认

可选择“维持 Choice 路由，不新增 primitive”，或对已由代码提取的候选证据加 Noul 判断。第一版适合只观察，不自动写画像；先评测实际收益再决定 active。

候选请求示例（合成、未实现、非实测）：

```json
{
  "model": "typesafe/jev-1.13",
  "state": {
    "message": "假如我家以后买洗碗机，怎样用才省电？",
    "candidate_fact": {"field": "appliances", "value": "洗碗机"}
  },
  "questions": {
    "explicit_current_fact": {
      "type": "noul",
      "instructions": "这句话是否明确断言当前家庭已拥有 candidate_fact 所指设备？只判断原文证据。",
      "criteria": {
        "true": "明确陈述本人当前已拥有或正在使用，非假设、未来、否定、第三方转述。",
        "false": "未明确陈述当前拥有，包括假设、未来、否定、第三方或证据不足。"
      }
    }
  }
}
```

合成回答：`{"answers":{"explicit_current_fact":{"type":"noul","noul":0.02}}}`。该值不能单独证明事实。规则已能识别的假设应继续零成本处理，不为演示新增每条必调。中间概率的处理和阈值需要另定：例如只作 shadow，或设 yes/no 双阈值，中间回到澄清；示例阈值不是本项目已经验证的最佳值。

### 6.2 Score 用在偏好强弱，不接管安全和碳计算

可比较：保留现有四类 Choice+本地组合；或在候选事实充分且硬约束通过后，使用同一四档 Score 评价偏好适配，再稳定排序。缺证据单列为“不可评分”，不要机械给中档分。偏好可分“舒适影响、执行负担、与已确认目标一致”等独立维度；权重由用户偏好和设计决策决定，不能由模型凭空归一化成减排量。

教学请求摘录（合成、未实现、非实测）：

```json
{
  "state": {
    "household": {"priority":"easy","appliances":["冰箱"],"confirmed_fields":["priority","appliances"]},
    "action": {"title":"保持冰箱散热空间畅通","description":"清除散热位置遮挡，按设备说明留出空间。"}
  },
  "model": "typesafe/jev-1.13",
  "questions": {
    "preference_fit": {
      "type":"score",
      "instructions":"已由代码核实设备适用性。仅评价 action 与 household 中已确认省事偏好的适配，不评估节省量。",
      "criteria":[
        "与明确省事偏好明显冲突，需要频繁复杂操作。",
        "有较大执行负担，与省事偏好匹配较弱。",
        "只需少量操作，与省事偏好基本一致。",
        "一次简单操作即可，且与明确省事偏好直接一致。"
      ]
    }
  }
}
```

合成回答可为 `type=score,score=3,probabilities={"0":0,"1":0,"2":0,"3":1},confidence=1`，legend 对应原四档。若设计需要 0…1 展示，可由代码做 score/3，同时保留原评分尺和分布。不能将不同评分尺直接比较。本例用于理解类型，不预言此行动的真实模型结果。

## 7. 训练、提示设计和反馈各自是什么

官方当前说明：Jev 由供应商训练；客户通过 state、instructions、criteria 定义任务，客户数据不用于为该账号微调/LoRA，所有账号使用同一套供应商权重。供应商描述其训练方法为 RLCD；本项目没有复现或核验该内部训练过程。[官方模型说明](https://docs.typesafe.ai/models)

项目只做推理调用、标签/说明设计、门控、缓存、路由与行动排序。未发现 Jev 训练脚本、训练集上传、优化器、模型 checkpoint 或反馈到 Jev 参数更新链路。现有 `src/feedback/profile_subscriber.py` 更新偏好，`src/user_profile/learning_store.py` 积累兴趣分，属于应用状态学习，不是 Jev 参数训练。

可讨论的后续三种不同工作：

1. **阈值校准**：固定模型/提示和数据划分，用开发集选阈值，再到盲测集测准确率与覆盖率；没有训练 Jev。
2. **提示与 rubric 迭代**：在开发集调整边界定义；需要冻结版本并防止把测试集反复用于调参，也不是训练 Jev。
3. **训练下游小模型**：把经验证的概率/结构化事实作为特征，训练本地逻辑回归等用于接受概率或偏好排序。这属于另一个模型，需要真实标签、数据许可、训练/验证划分与独立价值证据；目前没有实现，不能将其称为已完成的 Jev 个性化训练。

当前官方模型页列出 1.14，并提示中文相对英语需自行测试。生产使用固定 1.13；代码固定 allowlist 不接受 1.14。是否升级是独立实验选择，不能仅凭“更新”就替换并保留原阈值。本文未核验 OpenRouter 对 1.14 的账号权限、可用性或效果，也未调用新模型。

## 8. 已有评测的证据与缺口

已读取而未重跑 `data/jev-benchmark-20260929-v1.json`：48 个合成样例，新增 30、旧回归 18，两种模式各重复 2 次，共 192 次。新增标签由编写者审查，未独立双人标注。

新增集：off=52/60，active=54/60；中位延迟 741→826 ms，P95 1205→1401 ms；只有 1 个独立样例稳定改善、0 退步；配对检验 p=1.0；预定义 improvement_gate=false。旧回归两边均 32/36。重复调用不是 60 个独立语义样本。

该文件保存冻结数据与源码哈希，方法比只贴几个成功例子可复核。但不足包括小样本、单作者标签、只比 act+intent、没有当前八类 Choice 独立盲测、没有概率校准结果、没有完整账单、没有家庭行动排序的人类偏好评测，也没有证明最终减碳效果。不能只拿 DeepSeek 调用次数减少就声称总成本更低。

`tests/test_understanding.py`、`test_jev_runtime_skill.py`、`test_jev_energy_ranking.py` 有 mock 契约和回退测试；它们验证代码边界，不证明语义准确性。`data/check_jev_energy_live.py` 存在，但其预期输出 `data/jev-energy-live-20260929.json` 本轮没有查到，**脚本存在不算该实验已成功执行的证据**。本轮没有跑任何这些测试或真实模型请求。

## 9. 待讨论的优化与实验路线

这些都是候选，不是本轮已决定的参数。

### 9.1 先统一需要优化的目标

用户需优先敲定：更关心中文多轮意图正确、节能行动适配，还是降低路由等待。推荐先评价**现有八类路由是否比规则+通用 LLM 值得保留**；行动排序保持 off，避免同时改变多个环节而无法归因。

### 9.2 同版本路由对照

- 冻结当前规则、state/labels/model；比较规则、规则+通用 LLM、规则+Jev+回退，不只比较两个模型。
- 按独立场景拆开发/测试集；建议先准备约 150 个独立中文场景作为可讨论规模，覆盖八类、跨域、多轮指代、否定/假设、取消恢复、缺资料、日常单条建议、注入及陌生主题。数字尚待用户确认；真实原文不得直接入普通研究文档。
- 由用户/另一标注者复核，争议写明裁决。标签至少包含 act/intent/relation、期望资料是否允许更新，而不只一个路由名。
- 报告 macro-F1、各类 precision/recall、混淆、关键错误、接受覆盖率/接受子集错误率、超时/回退率、P50/P95、输入 token 和实际计费。独立样例作配对分析，重复测波动但不扩大独立样本数。
- 开发集比较 confidence 阈值及可选 margin；盲测不再调阈值。可计算 Brier/ECE/可靠性分箱，但小样本应给样本数和不确定性，不粉饰“已校准”。当前日志不留全部分布/usage，需要先设计合成实验的可复核采集格式。

### 9.3 再决定调用及超时设计

可比较“明确规则完全跳过 Jev，仅模糊请求调用”与当前“部分明确规则仍调用”的覆盖/延迟收益；前置命中不是 Jev 提升。讨论绝对总截止、失败后剩余备用 LLM 预算，以及是否需要有限熔断。缓存如拟加入，必须包含当前状态和必要上下文，不能重复过去因缓存指纹不足造成的多轮错答。

### 9.4 行动排序单独做受控实验

先用合成家庭画像或经许可脱敏案例；比较原序、现有 Choice 期望分、候选 Score。由用户/独立评审做成对适配判断，报告 pairwise preference、相关性、硬约束违反数、事实编造率、整批回退比例、延迟与成本。零硬约束违规是必要条件；“排序改变了”不是效果指标。先评估 shadow，再由用户决定是否 active。

### 9.5 回退与后续交付

每一步参数、开关和测试预算须在用户确定后写入决策记录，再改实现。需求路由回退可设 `JEV_ROUTING_MODE=off`；排序回退设 `JEV_ENERGY_RANKING_MODE=off`，需按托管服务发布流程重启使配置生效。今天未改开关、未重启、未训练或部署。

## 10. 本轮完成与未完成

完成：实际 release 哈希对照、生产进程非秘密配置核实、两条调用链只读审计、已有评测 JSON 复核、官方 Choice/Noul/Score/confidence/models/OpenRouter 协议检索、本文归档。

未做：新模型 API 调用、新 benchmark、参数校准、训练、应用变更、修复发布。根任务将把本文链接写入项目总设计及操作记录。下一步由用户确定评测目标/标签与验收预算，再逐步决定 Jev 选型和参数。

一手资料检索日期均为 2026-10-15；官方网页可更新，当前描述不是永久协议承诺。上述字段与示例由核实协议和本项目代码综合说明，未复制供应商完整示例。
