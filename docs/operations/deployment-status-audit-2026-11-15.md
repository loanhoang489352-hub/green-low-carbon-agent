# 修复上线状态核对

2026-11-15，按用户“检查哪些修复没有上线”的请求，只读核验产品和官网，不执行发布、重启、索引重建或外部模型/地图测试。

## 当前事实

实际release为 `20261115-005155-d2e329`；run `9454885bb34146fab20c4219e644b372`，应用22092，running/local_ready=true，server2/tunnel0，域名/data-prod/8001/命名隧道保持。

发布manifest **798份文件全部SHA一致**。按当前root的src/web/skills/config/plugins下产品文本类型（py/js/cjs/css/html/json/yaml/yml/md/txt/toml）比较，389文件中 **388同SHA，1不同，0新增缺失**；排除缓存/字节码/依赖目录，不把测试、设计、产物和知识库草稿统计为生产代码。此比较证明文件存在及版本，不把它升级为全部入口/运行模块/服务效果验收。

## 已上线，不能继续写成漏发

- 出行HTML计划：九个本专项目标与当前发布SHA一致，官网首页含 `/travel-report.js?v=20261115.1`，新脚本200且SHA一致；上轮实际官网页面合成预览/展开/关闭证据保留。本轮不重复provider测试。
- 动态地图SDK初始化中转：travel-map.js 20261115.6官网200且SHA一致；既有1SDK/1Map真实道路/拖缩/叠加成功证据独立保留，不新增SDK调用。
- 流式修复：stream-client.js 20261115.2官网200且SHA一致，事件/partial原子提交源与release一致；当前传输仍增量polling，不声称本次真实模型流验收。
- 技能市场文件浏览/去重和标准技能包、B1旁路反馈、HTTP先监听再预热：对应产品文件当前release均有；skills.js/behavior.js官网200且SHA一致。B1仍为明确批准的Beta(1,1)自报旁路，不改变排名。
- core/commands/run_context/run_journal/graph及家庭联合用水模块、网页已存在实际release，与root相同。旧operations“未部署”文字是历史时点或完整验收未完成，不能照抄成这些文件如今不存在；也不能由文件存在补造缺失的全链路发布/质量证据。

## 确认仍未上线的实现/材料

1. **工具工作线程启动前停止守卫，第71候选**：`src/agent/tool_runtime.py`是本轮唯一产品源差异。线上SHA `ab5c9455d7c382aca275065f797b803deb108ea7c186f17148c28f904eaae244`，本地候选 `adc0e02d56395fb24e4f4237d339f68b2c80e35902a893c71d08594be1193103`。候选在真正进入业务函数前重新检查Run取消/期限和单次工具等待期限，避免调用方已停止后延迟线程才启动业务。现有17项专项的旧源13失败/4通过，候选相关252过、1精确旧Jev预期排除的脱敏证据存在。publication仅有准备清单和健康探针，没有apply/result发布回执，实际源仍旧，因此明确“已实现、已有本地验证、未上线”。其准备记录绑定旧应用19860/server1和795文件manifest，已经被后续报告发布更换；不能直接重放旧发布包，须以当前基线重新冻结/核验回退余量和受管机制。此次检查没有擅自发布或消费最后一次加载。
2. **理论知识方法材料**：`knowledge_base/methods/behavior_support_v1.md`在root，当前release没有，且原实现明确未重建生产向量索引。TTM/TPB/ELM/SHIFT/B1的程序与提示词约束已上线，但不能把这份文档称为已进入生产RAG。检索更新继续遵守既定先审约定。

## 属于尚未实现/验收，而不是一份已测补丁漏发

- 任意模型输出HTML代码围栏的自动预览当前没有实现。已上线的是**结构化出行tool_result的确定性报告预览**；没有结构化结果、只有HTML代码或旧历史快照缺失时，不会自动把任意代码执行成报告。用户遇到“不显示报告”应先区分这条触发条件，不能直接归因为没部署。
- 贝叶斯自动排序/未经校准阶段阈值没有开启，符合B1“旁路状态更新、不改排序”的批准范围，不是发布缺陷。
- Jev/检索20题审阅、完整检索质量调参/发布、全天门到门可行性、家庭完整端用途及所有版本产物消费者、跨库完成/独立质量、真实服务新预算及自然人测量仍有未完成项。整体A01–A11不能标全部完成；不要将旧条目整项未完成误写为其中所有代码未部署。

## 本轮官网差异与证据

隔离匿名Edge只读health/ready/首页/六静态资源，阻断其他API及外域；真实SDK/模型/路线0，不读账号或私密对话。health/ready/首页和五JS均200，ready=true、首页新报告引用、五JS SHA同。behavior.html同为200但公网原始SHA不同；本机HTTP字节与磁盘原样一致。单独定位差异发现只在结尾插入一段固定来源 `static.cloudflareinsights.com/beacon.min.js` 的统计脚本以及一个换行；去该脚本后的共同前缀和完整尾串证明剩余仅该换行差异。严格原始SHA检查仍记false，不将它伪造成原字节一致，也没有加载统计脚本或修改Cloudflare设置。

证据：[源比较](evidence/deployment-audit-20261115/source-comparison.json)、[公开端点原始结果](evidence/deployment-audit-20261115/public-result.json)、[HTML差异](evidence/deployment-audit-20261115/behavior-html-inspection.json)、[汇总](evidence/deployment-audit-20261115/summary.json)。第71离线结果另见已有[evidence/architecture-loop71/offline/README.md](evidence/architecture-loop71/offline/README.md)。本轮只更新文档事实和证据，不覆盖其他dirty产品。
