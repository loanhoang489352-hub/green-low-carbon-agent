# 异步画像同步与出行、节能交互报告
2026-12-20。见[设计](../design/expert-1220.md)、[架构核查、论文来源及替代技术](../research/expert-1220/architecture.md)。已受管发布 20261220-032619-c9a198。基线 20261220-025156-269d90，备份 .dev-run/expert-1220/before。发布增量 13 个文件，652 个未变，见[候选清单、测试分组及哈希](../research/expert-1220/checks.json)。

## 实施和实际边界

1. 原生浏览器异步保存，滑块和问卷按登录会话排队。新普通消息发送前等待已提交的写入，保存失败保留输入，版本冲突返回 409 并要求用户主动重试。旧版无版本调用仍可兼容写入。后端权威画像和本地图仍在短事务内提交。即时采用指提交成功后的新规划，原有本轮明确要求及安全限制优先。没有替换进行中的任务、历史报告或未经确认的推测。
2. 已启用个人 Wiki 时，同事务按用户合并待投影项，后台单消费者只写当前授权资料，不发送模型请求。失败退避，重启续作，旧任务完成不会删除较新任务。更新中聊天仍可用最新结构化画像，可能暂缺 Wiki 补充资料。队列指向画像管理器的创建、变更路径。Wiki 提案直接确认等原有独立路径保留既有同步方式。没有向公共向量索引或政策图广播私人信息。
3. 新增受保护 GET /api/live-state，只按令牌返回本人版本、两域权重、后台投影状态。同浏览器用 BroadcastChannel 广播失效信号。资料页或有调节器的前台窗口每 6 秒检查并在重新聚焦时刷新。隐藏、离线、限流和未提交的手动编辑可延迟刷新。未做跨设备推送或端到端时延保证。应用重启前已完成的旧页面刷新后载入新版。
4. 新生成的独立出行 HTML 突出已选路线、分段和比较，核验和口径不完整时限制操作。节能报告先展示一项行动、时机和备选，支持按重点比较、模拟与日历。TTM 按阶段选提示，TPB 用障碍与可控条件调整建议，ELM 分层展开证据，SHIFT 与执行意图落实为具体触发和自选提醒。机制设计不代表因果收益或用户已经完成。保留原有同城核验即内嵌预览、匿名/定位隐私与独立文件生成条件。旧报告和离线副本不回写账号。示例使用合成输入、演示核验及估算，[出行](../research/expert-1220/travel-demo.html)、[节能](../research/expert-1220/energy-demo.html)。

## 验证、失败及回退

- 使用 python scripts/publish_expert_20261220.py build，复制冻结候选到隔离镜像。环境为按组隔离 DATA_DIR、空 ENV_FILE、LLM_MOCK=true、Jev off、模型离线。python -m pytest 加收据中各组参数与 -q --tb=short。sync 164、flow 61、reports 32 用项目解释器，travel 12 用已装 Playwright 的系统 Python，合计 269 全通过。既有 tracker.py utcnow 弃用警告 20 条，编译有 llm/tracker.py finally return 警告。初跑旧测试要求伪用户画像消息及 Alpine 标记，修正为验证结构化画像且无原文、原生操作与离线 CSP。首候选虚拟环境缺浏览器库跳过 4 项，系统解释器补跑暴露同文档多次加载脚本变量冲突，隔离脚本作用域并重测四宽。新增正式规划权重优先和结构化步骤回归。
- node tests/ 下收据中 6 个 .cjs，Edge 无头环境，均退出 0。覆盖两标签保存成功与冲突、未发送草稿、首页、两域和日历。出行和节能分别在 360、390、1280、1440 测试。另查两份合成演示 390px 首屏无横向溢出，见[出行](../research/expert-1220/travel-demo.png)与[节能](../research/expert-1220/energy-demo.png)。未测试真实手机日历导入。
- python scripts/publish_expert_20261220.py apply，经身份、空闲和 SHA 核验，24 库备份 quick_check 通过。复核指针及 665 文件，受管服务 running，local_ready=True，server/tunnel 重启 0。仅只读检查生产新增队列表存在且积压 0，未用生产账号改资料。工作目录 .dev-run/expert-1220 中 node load-three.cjs live.json、node check-live.cjs，[三端首页](../research/expert-1220/live.json)哈希一致、可输入，公网桌面 2682 ms、移动模拟 3327 ms，单次数据。[本机和公网共 32 检查](../research/expert-1220/edge-checks.json)全部通过。
- 若需回退，在确认空闲及版本匹配后执行 python scripts/publish_expert_20261220.py rollback。旧版不消费新增队列表，保留权威事实，勿用旧备份覆盖新资料。后续优先验证 SQLite 包含 WAL 修复的独立运行时与恢复流程，观测投影失败、跨设备延迟和不同自然用户的实际完成情况。
