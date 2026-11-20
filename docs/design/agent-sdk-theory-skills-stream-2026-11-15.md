# SDK、行为理论、技能规范和流式执行专项

2026-11-15。用户要求继续修复高德SDK、实际接入TTM/TPB/ELM/贝叶斯（含既有SHIFT）、加深REA审查、规范技能包并核实流式输出。所有操作留痕用于论文。先读项目记忆、11项设计/审计/台账；以actual release 20261115-005155-d2e329为部署基线，其他dirty保持。

## 问题与实施合同

1. SDK：已有道路预览与SDK初始化分开验收。之前web/init无响应，不能仅改超时或以Map.complete作成功。官方安全代理应先于SDK设置，不能把安全码明文发前端。此次用户已明确批准新1SDK/1Map/40资源，仅公共示例坐标、模型/路线0；记录每个请求的host/path/状态/耗时/失败类型，禁止记录含凭据查询串。先检查当前候选与真实SDK；由实际失败决定局部修复，不能重用旧额度或失败后自动第二次初始化。保留道路预览。

2. 流式：检查线上capabilities和实际index调用路径；分别验证provider增量、持久事件、SSE/轮询传输、DOM分批显示。现parseSSE只按LF-LF切分，对标准CRLF及CR缺帧；先正常/边界/异常反例，再实现按完整行识别空行的解析，不把一个网络块当一个事件，不丢中文UTF8拆块，不重复续传，不执行技能/模型。终态不能因传输end捏造成业务成功。实际模型未获新预算，本轮只能以隔离服务和受控增量证明技术合同。

3. 技能：官方Agent Skills要求大写SKILL.md和name/description YAML；scripts/references/assets为可选，不要求空目录。现low-carbon-travel把version/category/when_to_use/allowed_tools等市场自定义字段塞标准frontmatter。标准文件只保规范字段，将市场扩展留skill.json或metadata；补真实references与可运行离线脚本。保留skill.py/register及本地市场兼容；个人画像包保留既有入口并补参考适配说明。校验工具不执行任意第三方内容。

4. 理论：建立按目标行为和时间窗的显式证据接口。TTM自报阶段与旧全局阶段区分；TPB态度/规范/感知控制/意向与客观可行性分离；ELM只用明确解释偏好组织摘要和证据，不推断心理加工路径；SHIFT登记可用支持机制及证据，不制造社会比较。贝叶斯对实际完成/未完成的独立机会更新，意向/点击/缺回复不算失败；更正/重复/撤回可重算。先验须显式配置和版本，未审定时返回未配置，禁止暗设数字/阈值。先实现纯内核及可审阅接口/知识参考，不更改现有排序、Jev/检索模型或以演示数据写生产用户状态。算法比较候选为Beta-Bernoulli、带遗忘Beta与状态空间模型；本轮不无证据替换。

5. REA：固定6.9.0与pi-agent-core0.73.1，扩大静态证据到context/工具/stream/cancel/terminal边界，另核本项目对应边界。AST数量只作覆盖说明，实际缺陷必须给合同和复现。此次SSE缺帧属于本项目对标准的复现，不谎称REA直接发现Python业务缺陷。若发现持久增量/快照原子性缺口，先反例再单独修复，保留正常执行和取消语义。

## 验证与发布

补充流式持久合同（实施前核对）：execute_run当前先append_event提交/推送，再append_partial另事务写快照，崩溃或第二写失败时已推增量与恢复正文不同。新增append_delta专用API，在一个BEGIN IMMEDIATE里分配事件序号、写事件、更新运行快照；仅running运行可写，更新/提交失败全回滚，提交后才推送。普通append_event与append_partial旧接口兼容保留，主delta路径改用专用API。无新schema；真实SQLite触发器注错和推送瞬间第二连接读取验证共同可见性。该原子性不等于整个Run/STM跨库终态已经解决。

补充内置技能包装：内置Python运行对象与可分发指令包是两个层次。为energy_planning、policy_query、profile_update三个已核实名增加规范包文档和实际references，catalog只增加这三个精确别名，沿用旧运行对象且文档包不冒充可安装插件；不模糊合并第三方名称。低碳出行已有真实skill.py/skill.json入口继续保留。类型安全第三方包已有标准头部，不为凑目录改其内容。

标准metadata兼容：市场读取SKILL.md时须从metadata回读version/category，读取allowed-tools字符串作为依赖描述，不能移动字段后把当前版本误显示为1.0.0。skill.json及旧顶层字段优先，既有市场运行合同不变；冻结增加manifest.py这一依赖并专项测试。

隔离数据、无生产账号/对话/精确定位。新测试包括标准技能frontmatter/路径/执行脚本，SSE LF/CRLF/CR/拆块/多事件/心跳/错误/去重，行为目标隔离/重复/更正/撤回/缺失/未配先验/非法输入。有限发布只取已验证目标与依赖，SHA/备份/受管余量/回退核对；不用完整工作区替换release。写独立operations和长期记忆/台账，区分已实现/已验证/已上线；完整11项不自动完成。

## 调研来源

SDK性能试验细化：当前前端底图门禁10秒即dispose实例；本轮最小SDK验收脚本也因Map.complete过早结束，不能排除初始化需要更长时间。隔离35秒底图等待候选只延迟失败判定，同时保持已加载原生道路可交互；20秒层完成/35秒真失败的两个虚拟时钟合同通过。该候选尚未上线，35秒不是已校准最佳阈值。下一真实验收须新的1SDK/1Map/40资源批准，保持单实例至约35秒、记录协议/耗时/失败码和查询参数名，不记录凭据值或私密位置。旧额度不能复用；只有真实道路、拖缩、路线叠加与超时保图通过才考虑上线。

- https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode ：服务端安全代理和加载顺序。
- https://agentskills.io/specification ：目录、frontmatter及渐进披露。
- https://html.spec.whatwg.org/multipage/server-sent-events.html#parsing-an-event-stream ：SSE行及事件边界。
- 原始理论文献与既有详细方案：green-behavior-theory-research-plan-2026-11-14.md；本轮复核ProChange、Ajzen和Petty原作者资料及SHIFT原文，后续记录确切链接和适用边界。

三个并行代理尝试均因平台usage limit中止、没有实现产物；主代理接续，不将派发算完成。
