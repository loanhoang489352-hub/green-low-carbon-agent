# agent-autoloop 记忆机制调研记录

日期：2026-11-07。对应[设计](../design/agent-autoloop-memory-review-2026-11-07.md)。状态：公开仓库静态核对完成；续问增加本项目选定方法的隔离合成复现；建议待审，没有产品修复或部署。未运行第三方程序或真实模型实验。

## 可复核结论

1. **持久化的是编排事实。** host/runtime.ts 打开 hub.db，配置 SQLite WAL/FULL；kernel/store.ts 在同一事务中追加 facts 并更新投影，投影可从事实日志重建。这支持追踪任务、卡片和决定，不等于每条用户陈述已成为语义记忆。
2. **连续性依赖会话编号。** kernel/decide.ts 的 settleSession 按事项选择上次会话，受 resume、执行者和占用状态限制；Claude/Codex 插件把编号交给各自 CLI 的恢复入口。worker/worker.ts 在未开始本轮且续接失败时允许一次新会话回退；不恢复任意历史用户事实。
3. **每轮有明确资料包。** kernel/query.ts 的 jobOf 组装 events/answers/timers/waiting/open/decided；worker 把它写入 context.json，contract 提示模型读取。decided 按 rule/lane 查近期已决定/已执行卡片，排序后最多 20 条，再排除本轮 answers；它既不是全历史，也不是按问题相关性检索。
4. **长期文件是操作约定。** 工作手册建议维护 docs/decisions.md 与 docs/declined.md 并先读。这值得借鉴，但本轮没有发现该约定对应一个自动用户事实抽取、版本冲突处理和召回保障模块。协议本身明确列出不内置 Agent 记忆。
5. **存储/进程测试和召回测试分开。** 已读 worker.test.ts 使用脚本模拟适配器，覆盖恢复、失败与回执等。协议描述的历史量/模拟/强杀实验针对状态可靠性。本轮未取得百轮用户事实语义召回的实测证据，未运行其测试，不能以模拟步数或日志条数推断答案记忆准确率。

## 一手来源与代码位置

均为查阅时 main 分支，位置用于定位附近实现，链接可随后变化。本轮未能取得完整提交 SHA，因此不是锁定提交的全仓审计。

| 来源 | 核对位置与用途 |
| --- | --- |
| [协议](https://github.com/KKKKhazix/agent-autoloop/blob/main/docs/protocol.md) | 会话续接、Job 格式、日志事务、实验边界、“结构与实测”末尾非目标能力 |
| [SQLite 运行外壳](https://github.com/KKKKhazix/agent-autoloop/blob/main/host/runtime.ts#L35) | hub.db/WAL/FULL；execute 提交入口 |
| [事务日志](https://github.com/KKKKhazix/agent-autoloop/blob/main/kernel/store.ts#L9) | transaction、rebuild、commit、commitLatest |
| [上下文查询](https://github.com/KKKKhazix/agent-autoloop/blob/main/kernel/query.ts#L72) | jobOf、作用域、最近 20 条 decided |
| [会话选择](https://github.com/KKKKhazix/agent-autoloop/blob/main/kernel/decide.ts#L110) | settleSession |
| [worker](https://github.com/KKKKhazix/agent-autoloop/blob/main/worker/worker.ts#L298) | start 落盘资料；conclude 新会话回退；KEEP_DAYS 输出保留，不误作事实日志保留期限 |
| [提示词契约](https://github.com/KKKKhazix/agent-autoloop/blob/main/worker/contract.ts#L18) | promptFor 的资料路径、字段解释、上下文作用域 |
| [Codex 插件](https://github.com/KKKKhazix/agent-autoloop/blob/main/plugins/codex/agent.ts#L25) | exec/resume；thread.started 读 thread_id |
| [Claude 插件](https://github.com/KKKKhazix/agent-autoloop/blob/main/plugins/claude/agent.ts#L26) | --resume/--session-id |
| [操作手册](https://github.com/KKKKhazix/agent-autoloop/blob/main/skills/agent-autoloop/SKILL.md) | “写处理手册”一节建议记录已决定和已拒绝事项；只是被审阅资料，不在本项目执行该技能 |
| [worker 测试](https://github.com/KKKKhazix/agent-autoloop/blob/main/tests/worker.test.ts#L31) | 31–48 行脚本适配器；496–535 行续接失败/中途断开用例 |

## 对本项目的候选启发（未启用）

用户第一轮确认的长期限制，应保存为按用户隔离、带原始消息引用、作用域、有效时间和替代关系的事实。后续出行规划要直接读取适用硬约束，检索补充经历/解释，最近对话与摘要负责近期上下文；相关约束还需进入路线过滤/验收，不能仅出现在自然语言提示里。临时条件不自动变永久偏好；实时定位与长期住址分开，不凭旧位置推断当前起点。

示例只用合成内容：第一轮“我不会骑车，步行最多十分钟”；百轮后“明天去甲地怎么走”，不要求用户先说“你还记得”。应能追溯保存、读取、注入和方案约束四处证据。更正、撤销、临时失效、重启、新会话、否定表述和跨用户隔离需单独验收。模型/阈值/排序/合格线留给用户先审，不承诺开放式对话绝对不遗忘。

对现有本地源仅做小范围参照：core.py 的 _recent_conversation_history 读取有界历史再压缩，_get_recent_memories 取近期少量记忆；memory_agent.py 的长期检索受 should_recall/force_long 控制。不能由这些函数的存在推断所有实际入口已用同一路径，也不能把本地源读到的行为当当前 production release 现状。本轮未做全链路记忆审计。

## 实际操作、验证与限制

- 已读 PROJECT_MEMORY、根 AGENTS 与检索/评测分步学习设计；浏览维护方公开原文、源码和测试，交叉核对上述事实。
- PowerShell 公开 GitHub API 请求受本机套接字权限限制；web 的 API/目录/提交入口也未成功。使用可读取的官方 raw 文件继续调查，未提权或改变网络。无法锁定提交、无法全仓搜索，已保留结论范围。
- 本地只读命令：rg 检索 memory/core；初始 src/agent/memory 路径不存在，确认实际 src/memory 后按实际文件读取。未运行第三方程序、单元测试、真实模型或地图请求。
- 新增本设计/实施两文档，在 PROJECT_MEMORY 添加调研索引。未改产品文件/生产状态/配置/数据库，无部署与回退执行，架构 loop52 和 automation ACTIVE 状态不变。
- 文档检查命令为 `python -`（pathlib 读取两文档，核对 UTF-8 无替换字符/NUL、相对链接存在、记忆索引唯一且保留 loop52）；结果为 OK。此检查不覆盖远端链接可达性或运行时行为。
- 下一步若用户要求应用本设计，先核对实际 release 各入口的事实保存/召回/约束执行，再提交具体候选与合成长对话验收集供审阅；本次查阅不自动授权模型或参数调整。

## 续问复核：找到历史归档自身的截断（同日）

用户继续问是否学到能改善本项目对话历史丢失的新思路。已补设计后，对实际 release 与 root 的 ShortTermMemory 选定原始方法做隔离复现，明确区分原文保存和模型上下文。

### 新确认的实际代码事实

- 实际 release 的 src/memory/short_term.py:42 设置 MAX_CONVERSATION_LENGTH=50；245–246 行先截取 pending，随后 _persist_both 把这个截断列表 INSERT OR REPLACE 到 conversations.payload。root 对应逻辑一致。这是归档载荷截断，不能仅解释为最近提示词预算。
- release core.py:3776–3788 仍读取有界历史，再以默认最近三轮及旧摘录准备模型输入；context_compactor.py:251–310 的旧摘录只能从传入内容提取，无法从已缺失的原文重新获取事实。core 的通用 _extract_key_info 仅覆盖若干意图并截取片段；不等于其他画像/任务路径完全没有事实保存。本轮没有全面审计这些路径。
- 只读核对生产 release 源文件，没有读取生产对话数据库，也未判断任何真实用户早期原文是否在备份/其他库仍可恢复。

### 合成复现与实际结果

命令：`python -X utf8 .dev-run/dialogue-memory-review-2026-11-07/reproduce_history_window.py`，exit 0。

脚本以 AST 原样选取类常量和五个方法，在各自隔离 SQLite 文件模拟 100 轮、每轮 user/assistant 各一条，不导入产品应用。两份源的结果一致：

| 写入后 | 落盘条数 | metadata累计消息数 | 最早保留轮次 | 第一轮原文 |
| --- | --- | --- | --- | --- |
| 第25轮 | 50 | 50 | 1 | 存在 |
| 第26轮 | 50 | 52 | 2 | 不在该payload |
| 第100轮 | 50 | 200 | 76 | 不在该payload |

另建实例执行原 _load_from_db 后仍只读回第76–100轮的50条。metadata累计200不能证明存有200条原文。测试源 SHA 前后保持；root 为 3ff715c8dc194f044956b3c62719140f54cea4c2eab4245ac6877a7d5ce1fa04，release 为 cf9e24494c5472ff34bdd1cfc0d17103dacef73f2e6984836b6c0f4f6fb4cbc6。

结果：[history-window-result.json](evidence/dialogue-memory-review-2026-11-07/history-window-result.json)，SHA256 为 164f55cad6b481fda3a9eae6e749bbd18b7fd581840af4bb977c911b9877e2fb。这是选定方法的 SQLite 合成复现，不是完整应用重启/真实用户/模型记忆实验。无真实模型、网络请求、生产库访问、产品写入或部署。首个只读打印脚本因终端GBK不能输出代码字符中断；改用 python -X utf8 读取后完成，未修改源文件。

### 有依赖依据的改善顺序（待审，未实施）

1. 先把原文归档与热上下文分离：原文按已有授权保留策略独立分页读取；热窗口继续有界，摘要不得替代唯一原文。避免先提高模型输入长度却仍丢归档。已丢原文只核对可用备份，不编造恢复。
2. 在既有画像、task_envelopes、Wiki 和 context_pack 上补齐关键事实的来源/作用域/时效/更正关系，使相关任务确定性加载有效约束；经历性资料再按需检索。现有确认及历史兼容守卫继续保留，不把召回文本升级为已确认事实。
3. 分别验收原文保存、相关事实读取、模型输入和最终约束执行，补百轮/无回忆提示/更正/重启/新会话/多用户合成场景。新会话保留长期画像、不自动接管旧任务。

本轮只定位和复现；未扩保留条数、未新增生产DDL、未修改检索模型/参数/排序、未发布，不借本次结果推断其他loop已完成。具体数据保留/抽取/检索方案按现有先审要求继续细化。
