# 当前架构与主流Agent对照：审查记录

日期：2026-10-22。用户要求当前架构图、主流Agent架构比较及纰漏检查。先保存[核查计划](../design/architecture-audit-plan-2026-10-22.md)，完成后形成[总报告](../design/architecture-review-2026-10-22.md)。本轮**未改业务代码、参数、生产用户数据或部署**，后续修复需按用户选择另立方案。

## 实际工作和证据

- 核对AGENTS、项目工作记忆、既有设计与本机受管release；使用allowlist读取生产开关，未输出密钥。运行时8文件、数据15文件分别与release SHA256对账，清单有重叠，不相加为独立文件总数。开关与启动记录仅证明配置和构造状态，实际路径还按调用顺序分析。
- 对生产公共知识、独立知识图谱和政策同步表做SQLite mode=ro聚合，只保存数量、时间、状态和错误分类；未读取真实对话、画像正文或坐标。采集时公共collection835块，家庭解释图实体/边/来源0；10月22日02:00政策4源尝试/4项错误，其中3项TLS类；最近items_count>0为10月18日3项。
- 运行无副作用合成探针：工具参数的可信ctx覆盖、权限服务异常、定位校验、ContextBuilder约数元数据投影、真实chat_react方法的模型payload装配、任务updates的字符增长。没有实际模型推理、工具外部副作用、生产故障注入或压力测试。
- 读取LangGraph、OpenAI Agents SDK、Google ADK、Microsoft Agent Framework、Dify的官方资料及Anthropic架构原则，来源和检索日期保存在专项文档。框架能力没有当成本项目已接入能力，没有推测闭源客户端内部结构或给出市场/性能排名。

专项：[运行时](../design/architecture-runtime-audit-2026-10-22.md)、[数据层](../design/architecture-data-audit-2026-10-22.md)、[官方对照](../design/architecture-framework-sources-2026-10-22.md)。证据在[architecture-20261022](evidence/architecture-20261022/)，包括运行时/数据只读脚本及JSON、源码指纹、上下文装配和预算探针。

## 主要结论及验证界限

当前是带领域守卫的混合式单体Agent，确定性能源/出行/行动分流后再有ReAct和可选LangGraph。已有64请求线程上限、默认8 worker/16 pending、账号互斥、取消槽位、路由鉴权、可信代理规则和三层记忆。不能写成“没有异步”“没有画像”或“所有请求均由LangGraph编排”。

确认的优先边界是分支上下文不等价、工具信任/权限异常及超时预算、任务重启恢复与幂等、会话保存回执、知识更新成功游标与补跑、检索证据完整性和语义评测。还有独立家庭解释图为空、计算参数审核联动及本机部署/分享策略等后续项；各自触发条件与已有保护必须连同结论引用。

根任务消息装配探针观察：近期历史true，已存任务约束标记false，工作/长期召回调用均0；这证明ReAct入口未使用这些资料，不能推导真实用户总体遗忘率。合成任务200次补充的序列化prompt为65348字符；中文补充夹具为42522字符。字符不是token，没有实际溢出/费用/时延测量。工具探针的true有些意味着缺口成功复现，不是安全验收通过。

10月22日此前525项工程回归/9组UI验收仍作为前次发布证据；本次没有重跑它们，也未将其转换为真实问答准确率。20题先导仍待用户审标注，本轮未扩大、跑分或改RAG/Jev参数。

## 图形与资料交付

- [总架构Mermaid源](../architecture/current-agent-20261022.mmd)及[数据流Mermaid源](../architecture/current-data-20261022.mmd)。
- [SVG架构结构图](../architecture/current-agent-20261022.svg)与[PNG预览](../architecture/current-agent-20261022.png)。这张简图展示模块依赖，不表示每轮消费全部记忆，完整调用/状态边界以总报告为准。
- 交互审查源：`C:/Users/25034/.cursor/projects/d/canvases/green-agent-architecture-20261022.canvas.tsx`，只使用已读取的cursor/canvas SDK声明和内联数据，三个视图为当前结构/官方对照/缺口。本宿主没有提供Canvas TypeScript check结果，也未找到独立TS/React编译运行时，因此**未声称Canvas运行已通过自动验收**；主交付的SVG/PNG与Mermaid不依赖该运行时。
- 图形QA：首次原生SVG页截图超时，改为同一SVG置于本地HTML容器，隔离无头Edge渲染成功，36个文字标签，无pageerror、无文字超出外框；PNG已目视检查。无网络/生产页面访问。脚本副本及`diagram-render.json`已归档。

## 操作边界和后续

仅写设计/审查/证据/图形和长期工作记忆；没有重启应用或隧道、修改DNS、电源/网络、安装/切换模型或框架。无需运行时回退；资料修订可通过新增版本留痕，不能删除既有真实证据来掩盖结论变化。建议先统一ContextPack与ToolRuntime，再补任务可靠性/真实回执与知识同步，检索评测继续遵循用户分步审阅约定。
