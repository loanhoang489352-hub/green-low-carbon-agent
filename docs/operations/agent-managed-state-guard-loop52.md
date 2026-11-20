# 第52轮：损坏受管状态的未知语义和控制拒绝

2026-11-07，Asia/Shanghai。按[设计](../design/agent-managed-state-guard-loop52.md)续接第51轮。**独立控制器候选已实现，36专项及相关116项全部通过；实际控制器未安装/加载，生产STATE未恢复，未部署。11项与automation仍ACTIVE。**

## 真实诊断

生产state.json的1336字节全部为NUL，SHA为e6c5b2ff5b38460f60b8a4a405dfe736eaf4a028d468623ce4e9ca004a5c5f11。无UTF BOM，三种解码都不能得到JSON；更换编码不能还原运行身份或计数。没有保存raw state到普通证据，没有查询用户数据或网络。

在身份/端口/健康探测均设拒绝哨兵的只读调用中，实际控制器返回not_prepared，文件字节未变。源码依据是read_json把解析失败变成{}，status随后按缺文件处理。这是错误状态语义，不是服务已停止或未准备的证据。本轮没有把第50轮PID/2与5计数当当前状态，没有重建、覆盖、删NUL或填0。

原write_json已经有UUID临时文件、原子replace和12次共享锁重试，不能归因为不存在的直接截断写。NUL生成原因、磁盘/断电/卷与硬件耐久均未证实；没有把新fsync当已修复此次内容丢失。

## 候选实际改动

只改.dev-run/architecture-loop52/candidate/scripts/public_server.py，实际scripts/public_server.py和5保护文件保持原SHA。

- STATE已存在但读取/解析失败、非对象或空对象时抛固定PUBLIC_STATE_UNAVAILABLE，不泄露原内容/路径/底层错误。缺文件保留初次not_prepared语义，其他JSON配置的原回退保持。
- status返回state_unavailable，supervisor_alive/local_ready为null、public_url=null，零活性探测；CLI输出结构化JSON、退出1。损坏输入不再冒充未准备。
- prepare、start、stop、restart-app、deploy、直接run、tunnel-setup在该未知输入下拒绝业务副作用，不建release/配置/stop意图，不探测或启停进程。三个原本不读取STATE的入口补首检查；其他身份/端口/预算/watchdog/命名网络逻辑保持。
- 写入先完成allow_nan=False序列化，再写临时文件、flush/fsync并关闭，之后仍原replace重试/清理。序列化、flush或fsync失败保留旧目标；原UUID并发和共享锁合同通过。

范围证明确认：只改变七个函数并新增固定异常，其余控制器AST保持；prepare/setup/run仅加首检查，原有效对象的status探测分支、CLI派发、12次replace重试/清理和身份/重载预算/网络/进程函数保持。这里不是完整状态schema/来源证明；可解析非空对象仍由旧判断消费，缺文件也不单独授权替代实例。低层write_json不是运行归属授权，未在生产STATE调用它。

## 失败、测试与边界

命令：`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop52/run_tests.py <模式>`。测试使用独立候选、合成临时运行目录、假句柄/假进程/假网络；没有复制生产数据库、账号或.env。

| 阶段 | 实际结果 |
|---|---|
| 初次运行器 | 业务子进程审计误拦JUnit的stdlib Windows版本查询，XML仅38字节且不完整；log/XML/运行器保留，不把FF输出当正式结果 |
| before-baseline | 修正报告元数据收集后，同一before两真实修前失败，0.40秒：坏状态误报not_prepared、替换前没有fsync |
| candidate-new | 36通过、无失败/跳过，0.79秒 |
| candidate-focused | 116通过、无失败/跳过，14.05秒；36新+80旧，不重复相加当样本 |

新合同覆盖NUL/空/截断/非对象/空对象/坏字节/权限错误，缺文件及其他配置语义，六个直接变更函数和七种CLI变更动作在未知输入下零副作用，状态CLI失败码与null未知语义，错误不泄露私有载荷，fsync/flush/序列化失败保旧、临时文件关闭后再原子替换。旧5模块原字节与断言保持：state_write、server_control、app_restart、tunnel_watchdog、named_tunnel_command；含原并发/共享锁、归属与重载预算、命名网络和假子进程退出。

网络审计始终拒绝，测试阶段真实子进程创建全部拒绝；before与两个候选阶段各有2次单独统计的stdlib Windows报告元数据查询，最多3次边界内，不是监督器/应用/隧道控制。Python测试解释器本身与报告查询不充当运行活性/归属证明。三阶段业务进程/网络尝试均0。初次报告错误通过限定harness阶段修正，未放开控制器业务审计，也不是系统自动审批拒绝。

## 真实输入复核、源码及部署

候选status对当前生产损坏文件只读复核，所有探测/控制/写函数均为拒绝哨兵：返回固定state_unavailable/null值，零探测/变更尝试；文件仍为原1336个NUL，前后SHA不变。该复核验证新诊断能识别真实输入，不声称生产控制器已更新或服务活性已恢复。

最终核对实际73个产品源/5保护文件（含实际控制器）原SHA保持，5旧模块原字节、候选与新测试源绑定一致；第47轮666个非目标opaque指纹、两目标与manifest、第46轮取消两源保持。26份白名单证据逐项SHA核验，见[清单](evidence/architecture-loop52/evidence-manifest.json)、[结果](evidence/architecture-loop52/cycle52-result.json)、[候选差异](evidence/architecture-loop52/candidate-changes.diff)、[范围证明](evidence/architecture-loop52/change-scope-proof.json)及[真实只读输入](evidence/architecture-loop52/readonly-real-input.json)。包含红/最终XML与log、首报告失败及不完整XML、边界、候选/前源、测试和核验脚本；无DB、.env、raw生产state/manifest、生产日志、原始对话/定位或私有产物。实际控制器未安装，运行中监督器未加载候选；实际旧控制器这一坏输入路径仍会显示not_prepared。当前身份/计数仍未知，生产恢复和整体发布继续有明确依赖，未停止/重启/换隧道/改DNS/TLS/网络、迁移数据或请求真实模型/地图。

## 回退及下一步

本地回退是放弃独立候选，实际文件保持；不删除用户目录或恢复其他dirty。后续先确定可核验的当前运行归属、可信元数据来源和具体受管恢复方案，不用历史值造状态、不扩D2同意或改加载计数。完整元数据schema/来源证明、受管停写、目标协议依赖/独立质量、其他等待/解决关联/队列恢复保留跨库、检索/Jev先审、新真实载荷预算、安全地图与自然人实测仍待。11项未全部完成，automation ACTIVE。
