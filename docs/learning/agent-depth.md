# 用 Green Agent 练习技术面试

每次只追一个技术问题。先写预测，运行后指出让预测成立或失效的那一行代码，最后用一个反例说明结论适用到哪里。能在不看笔记时解释新例子，才算掌握这一课。

## 第一课　为什么两次都推荐 A、B，只有一次需要模型？

**先做题，再看解析。** 下面有三条合成跨城路线。没有足够数据比较碳排或步行距离。需求没有指定比较顺序，也没有预选备用目标。

| 线路 | 分钟 | 票价（元） | 换乘次数 |
|---|---:|---:|---:|
| A | 100 | 150 | 1 |
| B | 130 | 70 | 2 |
| C | 110 | 120 | 2 |

用这几条规则推演。程序先按碳排、时间、换乘分别比较，合并重复组合。如果只得到一组，默认按票价、步行、备选走法依次追加比较，得到第二组就停。这个例子中，备选走法会选与基准线路不同、额外用时最短且没有超出允许时差的线路。模型可以提出让某个可用目标先执行。

1. 只有规则时，第二条路线是哪一条？如果模型建议先看备选走法，哪一条会入选？
2. 假如 B 改为直达，是否还需要问模型？在哪一步已经能确定？
3. 如果模型只回了一个不在允许列表中的词，程序会把它当作函数名执行吗？已经消耗的调用预算会退回吗？

在仓库根目录用 PowerShell 运行。每题输入三个值，例如 `0 0 AB` 表示没有重规划动作、没有模拟请求、入选 A 和 B。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 docs/learning/agent_decision_lab.py --quiz
```

将 `--quiz` 换成题号（例如 `4`）可单独观察执行过程，换成 `--check` 可跑全部断言。只使用本地合成候选与模拟模型，保留项目原有的运行上下文、动作检查、预算、比较和去重逻辑。它从领域执行阶段进入，跳过登录、对话、地图服务和完整行程核验。

## 带着问题读源码

| 次序 | 断点与可观察变量 | 到这里应能回答 |
|---|---|---|
| 1 | [handler.py](../../src/agent/travel/handler.py#L989) 的 travel.compare | 正常产品流程在什么条件下才开始比较？这一步只读，练习绕过了这个入口。 |
| 2 | [objectives.py](../../src/agent/travel/objectives.py#L41) 的 policy 和 [strategies.py](../../src/agent/travel/strategies.py#L167) 的 evaluate | checked 保存试过的目标，result 保存不同组合。为什么它们的长度不同？ |
| 3 | [strategies.py](../../src/agent/travel/strategies.py#L123) 的 _reorder_after_observation | options 是候选顺序，useful 是有依据交给模型选择的目标。第 5 题为什么仍执行了票价比较？ |
| 4 | [deciders.py](../../src/agent/loop/deciders.py#L54) 的 replan_comparison | 比较第 4、8 题的 model_calls、model_reserve、max_model_calls。什么情况下连 chat 都到不了？ |
| 5 | [turn_runtime.py](../../src/agent/turn_runtime.py#L92) 的 invoke 和 [model_admission.py](../../src/agent/model_admission.py) 的 reserve_model_call | 动作记录、预算计数、模拟客户端请求、有效决策分别发生在哪一步？ |
| 6 | [strategies.py](../../src/agent/travel/strategies.py#L191) 的追加循环 | 把第二组即停止改为评估所有目标会影响哪些输出和成本？ |

用 Python 自带调试器观察第 4 题。进入后先执行以下断点和继续命令。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m pdb docs/learning/agent_decision_lab.py 4
```

```text
b D:/green-agent/src/agent/loop/deciders.py:61
c
p options, observation
p owner.budget.model_calls, self.model_reserve, owner.budget.max_model_calls
r
c
q
```

## 做完再看

| 题 | 重规划动作 | 模拟请求 | 入选 | 关键证据 |
|---|---:|---:|---|---|
| 1 | 0 | 0 | AB | A 同时最快、换乘最少，规则先比较票价，B 最便宜 |
| 2 | 1 | 1 | AC | alternative 前移，C 比 A 多 10 分钟，B 多 30 分钟 |
| 3 | 1 | 1 | AB | write 被拒绝，预算已扣，按原顺序先查票价 |
| 4 | 1 | 0 | AB | 动作已登记，0 + 2 > 1，决策器在发请求前返回 |
| 5 | 0 | 0 | AC | 只有备选走法有改进空间，原顺序仍保留。票价重复、步行缺数据，最终选 C |
| 6 | 0 | 0 | AB | A 最快，B 换乘最少，初查已有两组 |
| 7 | 1 | 1 | AB | fare 有效，但恰好与规则首选一致 |
| 8 | 1 | 1 | AC | 0 + 2 等于 2，通过检查，逻辑调用计数变为 1 |

**为什么重排能改变最终结果？** 因为第二组出现时循环停止。固定输入下，先比票价选 B，先找时间损失小的备选选 C。模型只返回目标名。程序过滤候选、比较数值并构造路线。模型没有收到三条路线各自的票价与时间，只看到了允许目标、组合数、段数、备选计数和预选倾向。本例的预选倾向为空，因此不能据此说模型知道用户愿意为节省 20 分钟多付 50 元。

**约束如何落地？** 运行时检查动作名和调用层级，比较器只向决策器提供有依据的目标，决策器再校验响应。普通请求异常可回退，运行停止类异常会继续抛出。第 3 题被拒的是模型输出，第 4 题被拒的是发起请求。前者消耗一次逻辑预算。真实系统还要区分逻辑额度和底层网络尝试。

**如何判断模型值不值得调用？** 第 1、7 题输出相同，单看结果无法确认模型是否参与。第 2 题输出改变，也不能自动判为更优。可以预先定义两个独立需求，分别要求第二方案票价不超过 80 元，或比 A 多花不超过 15 分钟且更便宜。前者 B 满足，后者 C 满足。观察决策器的输入能否区分这两种需求，追查上游有没有传入偏好。再冻结候选、统一预算，在独立用例上对照固定顺序、偏好规则与模型重选，报告约束满足率、额外延迟和单次成本。此处没有测真实模型。

### 迁移练习

把 A 的时间保持在 100 分钟，将 B、C 分别改成 140 和 150 分钟，票价、换乘不变。先读 [_alternative](../../src/agent/travel/strategies.py#L82) 的时差上限，再判断模型是否会收到请求、B 能否通过票价目标入选。可在第 2 题的调试器里执行以下命令。用 r 观察返回值，q 退出，避免继续执行原题的固定答案断言。解释时区分某一比较目标的局部限制和全局硬约束。

```text
b 30
c
!routes[1]["duration_min"] = 140
!routes[2]["duration_min"] = 150
r
p actions, requests, lines
q
```

## 后续五课

下面是练习计划，入口文件仅作定位，实际是否接入要用调用记录确认。

| 课次 | 入口与任务 | 验收方式 |
|---|---|---|
| 2 请求生命周期 | 从 [chat_enhanced](../../src/agent/core.py#L660) 追到 [RunContext](../../src/agent/run_context.py)，对照中途取消和正常完成 | 画时序图，标出状态归属、停止点、何时写入，以及不会再执行的动作 |
| 3 多轮记忆 | 对读 [上下文组装](../../src/agent/context_builder.py) 与 [合成更正记录](../operations/thesis-dynamic-20261213.md)，追踪“暂时不方便”和“以后都不考虑” | 给出跨轮、跨会话、跨用户三个反例，分开检查存储、检索、提示和答复 |
| 4 检索 | 在 [HybridRetriever](../../src/rag/retriever.py#L270) 找融合公式，手算三篇文档，再核对 [评测入口](../../scripts/eval_retrieval.py) | 固定文档和问题，找出一个召回失败和一个排序失败，解释各自该改哪里 |
| 5 幂等与并发 | 从 [StreamRunStore](../../src/server/stream_runs.py#L126) 追同一提交重试，对照[隔离压测](../operations/admission-performance-20261213.md) | 画出两个请求同时到达的时序，说明唯一约束、事务、202 受理和完成时间的区别 |
| 6 评估与取舍 | 复用第一课的合成输入，固定对照方案，事先定义偏好和成功标准 | 写一页实验报告，说明何时规则足够、何时有理由请求模型、哪些结论还缺证据 |
