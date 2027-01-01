# 出行表单、流式事件、技能市场与 RSI：实施和受管发布记录

日期：2026-12-06（Asia/Shanghai）。先行设计：`docs/design/travel-stream-skill-market-rsi-2026-12-06.md`。本记录不保存用户原始会话、画像、坐标、密钥或反馈正文。

## 问题、证据与实际改动

只读核查生产最新已完成出行 Run（创建于 2026-12-05 15:50:46 UTC，约 14.38 秒）：状态事件 24 条、正文 delta 1 条、最终 result 1 条。最后一次复查仍是该 Run，故没有上线后真实用户路线流的观测。原因是路线分支确定性生成正文后，外层 `chat_enhanced` 对无 delta 的响应整段回填。页面快捷出行只填草稿；服务端缺项没有表单。市场生产安装记录为零，目录混入开发/研究目录和说明型包。

已实现并上线：

- 点到点路线只在结构化观测通过校验、最终正文确定后，按原文行边界追加多个持久 delta；外层保存失败提示仍按原合同追加。路线工具运行期间保留真实 Trace 状态，不预先展示未核验路线。合成真实 Agent→StreamRunStore→重新打开存储后的断点重放测试，delta 至少 2 条，拼接正文与最终消息逐字相同，review 状态和最终 result 顺序正确。
- 快捷出行打开起终点/方式表单；后端 `missing_fields`、定位或家庭起点缺失时按返回的结构化字段自动打开。多日出行 `travel_intake_queue` 按当前缺项弹单字段表单。取消不提交；提交沿既有单轮聊天通道，不自动索取位置。第二次修订为缺项响应带回已明确的起终点供预填，缺项仍为空。
- 只读筛查 37 个仓库技能目录：`skills/` 七个中 1 个可执行低碳出行包通过、6 个说明/开发型不进产品货架；`.agents/skills/` 29 个研究/开发技能不进产品货架。文件均保留，生产已安装记录未删除。市场本地包需清单、入口、权限静态扫描和已审 SHA；远程包需本地版本+SHA 审核清单；内置运行技能维持原登记。没有执行第三方包作为上架扫描。
- 从 [OpenAI Codex 官方 skill-creator](https://github.com/openai/codex/tree/main/codex-rs/skills/src/assets/samples/skill-creator) 下载 SKILL、许可证、UI 元数据、参考和三个辅助脚本，作为 `skills/.system/skill-creator` 的只读指导型 system skill；`SKILL.md` SHA256 为 `6656e54755638e8efcf275a472b9672eaa8a9a1b9e59dc210e275b03b59e1e66`，完整资源 SHA 清单见 `source.json`，市场校验固定源摘要。官方 `quick_validate.py` 对该包及低碳出行包均返回 `Skill is valid!`。GitHub REST 查询遇公开限流，未取得提交 SHA；因此以逐文件内容摘要固定，不声称锁定上游提交。
- Skill RSI 管理脚本建立发现 ID、独立留出、旧成功、版本/候选 SHA、审查记录与回退。首次候选容许外部 JUnit 直接提升，随即发现报告未绑定候选；第三次发布改为只有脚本在隔离数据目录亲自运行两套各至少三例的测试、前后摘要一致，才可 `promote`，并二次核验报告 SHA 和当前包。现有低碳技能摘要是已审基线，本轮没有提出或激活新修订。
- Agent RSI 复用既有 `ExperienceStore` 的纠正+终态 Run+失败 JUnit、独立 3+3、领域召回和撤回。第四次发布加本轮 Run ID 到新消息反馈；服务端只接受同一登录用户/会话的已终态 Run。点踩后自动将反馈记录 ID、Run ID、最后观察阶段及来源摘要写入私有 `improvement_inbox`，撤回点踩时标记撤回；不复制反馈正文/定位/回答。已有反馈无 Run ID 仍兼容，后续有 Run ID 的证据候选必须与显式 Run 相同。生产 inbox 初始化后为 0 条，未制造测试点踩。

## 测试、偏差与限制

最终相关 Python 集合：158/158 通过，涵盖技能市场、Skill RSI、RouteHandler、路线校验、持久流式 Run、Agent 经验、反馈、安全与新增 inbox。浏览器离线表单合同、既有技能市场 UI、反馈/笔记 UI 均通过；官网无登录无数据提交烟测确认低碳出行表单打开、接受输入、取消。此前单独 113 项、52 项、24 项和新增持久重放 1 项亦通过。官网最终首页、ready、health 均 HTTP 200，静态 `skills.js` 200；未登录技能 API 401 符合鉴权合同。

调查中首次非提升权限执行 pytest 因沙箱临时目录不可写失败，提升后通过；Node 测试先因本地无项目 Playwright 依赖、随后因沙箱拒绝创建浏览器临时目录失败，使用已有全局 Playwright 并提升后通过。官方 `git ls-remote` 连接失败/挂起，改为官方 raw 文件下载成功。反馈安全补测的 52 项中 1 项旧城市解析断言失败；直接以当前线上 release 的同一 `extract_patch` 复现 `city` 字段，属于本轮未改的既有问题；该集合不记为全过，最终 158 项相关集合不含这一旧红项。发布后一次并行受管状态 probe 报 `local_ready=false`，同时间官网 200；随后本机直连 200、受管状态 true、官网 200，归档为瞬时观测不一致。首次反馈表新列仍缺，是反馈管理器懒加载所致；已用上线代码执行幂等 schema 初始化，随后只读确认 `run_id` 列与私有 inbox 表存在、inbox 0 条。

本轮没有实际用户出行新 Run 来测量线上 delta 到达间隔。公网沿用约 900ms seq 轮询，已核验路线正文是按真实段落记录，但多段可能落在同一次轮询并一起绘制；不能宣称逐 token 的视觉打字效果。没有实际自然人反馈证明 Agent 泛化提升。Agent 候选仍需解释/测试阶段与独立任务验证，只有 inbox 自动收集不等于自动改 Prompt、Skill 或模型参数。浏览器 Run ID 由本轮服务响应绑定并由后端核对用户/会话；服务端尚未用消息内容证明任意第三方客户端提交的 message ID 必然来自该 Run，因此 inbox 是待审查证据而非自动通过的真值。

## 四次限定发布与回退

四次均以当时受管 release 全项 SHA 为基线，仅叠加目标，确认无在途 Stream Run、受管三进程身份、本机与公网就绪；各自独立在线备份 17 个生产 SQLite 库且 quick_check，通过后受管 stop/start，失败路径保留目标文件与 manifest 原版恢复和一次旧版受管启动。没有修改其他任务的 dirty 文件；固定 `greenagent.top` 命名隧道。实际回退均 0。

| 批次 | 目标 | 旧→新 manifest | 非目标不变 | 新受管 Run | 回执 |
|---|---|---:|---:|---|---|
| 1 | 出行表单/流式/市场/system skill/Skill RSI，19 文件 | 832→845 | 826 | `0a8b84af54c94be3a3824c879b6940d7` | `.dev-run/travel-skill-market-20261206/publication.json` |
| 2 | 路线缺项预填，1 文件 | 845→845 | 844 | `204200762cf74566b21135bc2c352637` | `.dev-run/travel-form-prefill-20261206/publication.json` |
| 3 | Skill RSI 报告绑定加固，1 文件 | 845→845 | 844 | `58b48afc26d74b59b7033467b68579f5` | `.dev-run/skill-rsi-gate-20261206/publication.json` |
| 4 | 反馈 Run 关联与自动 inbox，5 文件 | 845→846 | 841 | `3e9ca501d95e48faa6ef1c3075e3ce33` | `.dev-run/agent-improvement-inbox-20261206/publication.json` |

最终 Run `3e9ca501d95e48faa6ef1c3075e3ce33` running，应用/隧道重启计数 0/0，846 项 manifest 全量哈希不匹配 0；本机和公网 ready 200、官网 health 200。对应备份在各批次 `.dev-run/.../backup`（旧源码/manifest）与本机私有 `.dev-run/.../backup/databases`；论文普通资料只引用脱敏摘要。回退分别运行对应 `scripts/publish_travel_skill_market.py rollback`、`scripts/publish_travel_form_prefill.py rollback`、`scripts/publish_skill_rsi_gate.py rollback`、`scripts/publish_agent_improvement_inbox.py rollback`，须先核对当前 Run/manifest 和无在途任务；若之后有新发布，旧回退命令会拒绝过期状态，不得覆盖新版本。

下一步：取得实际的新路线 Run 才能量测公网增量到达时序；为新技能修订准备真正未参与优化的留出/旧成功集后运行 Skill RSI；对 Agent inbox 候选补独立失败测试、原因定位和 3+3 验证，在领域开关下逐步启用并观察退化。旧城市解析失败另开单独设计和修复，不混入本轮发布。
