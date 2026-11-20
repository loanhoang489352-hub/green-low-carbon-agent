# pytest启动配置指纹：loop38实现与验证

2026-11-04，Asia/Shanghai。A11局部已设计、已实现、隔离候选验证完成；未部署、未独立质量审阅。11项与automation保持ACTIVE。[设计](../design/agent-test-startup-binding-loop38.md)、[结果](evidence/architecture-loop38/cycle38-result.json)。

## 行为与边界

source_binding在原三份harness材料之外，明确加入pytest.ini和tests/conftest.py。先核对全部明确prompt/harness文件存在且解析后仍为原规范路径，再扫描/哈希公共源；四个源组目录及符合扫描后缀的路径同样拒绝解析别名。配置只读字节，不解释、导入或执行，固定invalid_stage_evidence不回显路径/内容。

报告schema_version=1、原字段、specification及EXECUTION保持；不同启动材料产生不同harness摘要，旧观测被拒绝，不重写/删除或自动升级旧证据。模型、Jev、检索、阈值、排序和8类39检查不变，release_eligible仍false。仅绑定这些仓库内启动材料；CLI覆盖参数、环境、已安装插件/依赖和所有transitive fixture的完整封存仍待，不将本轮称为全部运行条件锁定。

## 实际验证

- 修前2反例均真失败：仅改pytest.ini或conftest.py，旧门禁没有拒绝原观测。冻结单产品与原29项门禁测试，保修前XML和源码。
- 单产品修正后2新+29旧共31通过；原最小合成目录只补齐两个新必需文件，原29项断言和其他测试逻辑未改。扩展后19新+29旧共**48通过**，6.42秒。
- 新19项覆盖两种启动改动/缺失、只变harness不变其余数据或执行协议、同字节重写、conftest中的raise不执行、私密/无关/隐藏资料不读取、六种受控解析别名与两种解析异常固定失败、真实CLI由通过0转陈旧2且不初始化agent/LLM/RAG或使用数据库/网络。解析别名通过Path受控替身验证，不冒称Windows真实symlink/重解析点实测或所有硬链接/并发替换防护。
- 命令：`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop38/run_candidate.py`。最新实际release基线**66源（36新增含2evaluation）/79模块2194项=2190通过4旧可选跳过，99次既有utcnow警告，控制台391.67秒/XML391.637秒**。从最终XML提取**78项相关**，不另跑或重复相加；loop新累计1329。
- 8类39基础合同通过，11模型/10工具admission、65受控transport保持，**release_eligible=false**。实际五份harness输入SHA独立重算与报告摘要相同，和loop37不同；执行描述及specification摘要与loop37相同。配置/fixture变更后必须实际重跑基础任务，不修改标签或结果来适配通过。

最后累计触发一次30秒faulthandler，主线程在source_binding/read_bytes，后续继续通过；保完整日志，不把诊断阈值当失败或生产磁盘根因。没有新增失败夹具/隐藏失败/删断言或新跳过；旧鉴权、async首次挂起及公网间歇故障未借本轮宣称已解。

证据：[修前2失败](evidence/architecture-loop38/baseline-tests.xml)、[48专项/原门禁](evidence/architecture-loop38/focused-tests.xml)、[最终累计](evidence/architecture-loop38/candidate-tests.xml)、[相关78](evidence/architecture-loop38/related-from-candidate.xml)、[限定diff与SHA/AST](evidence/architecture-loop38/compatibility-check.json)、[实际任务门禁](evidence/architecture-loop38/task-gate-report.json)。root自检不是独立质量、真实服务或自然人收益验收，未重复浏览器布局/地图SDK测试。

## 基线、发布和下一步

冻结当前66源，单产品输入对上loop37，其余65源SHA保持；source_binding之外AST相同。原门禁测试仅fixture文件名清单增两项，其他AST/断言不变。候选仍从最新实际release重建，root其他dirty政策/因子/KB未混入；本轮没有修改任务执行、预算/取消、默认定位、已有卡片或地图。

**无生产迁移/发布/重启、生产账号/资料外发或真实模型/地图请求**。生产manifest/源、受保护配置SHA与原受管进程身份/计数保持；greenagent.top、data-prod、8001、命名隧道/网络不变。回退单产品至冻结loop37并恢复本轮最小fixture补充，保留全部新旧观测，须按对应版本工具/指纹使用，不能混用。

本轮只读确认生产Jev既有active/hybrid两项开关，未读出或归档凭据，未改参数；loop37完整路线Jev兼容补丁仍仅本地。当前控制器与运行监督器均有3次应用重启硬上限，不能简单再调用restart-app、改计数或stop/start绕过。后续须准备具体受管维护/限定补丁后取得新的明确批准，本轮没有半成品发布或笼统请求批准。

独立任务质量、新真实服务的具体载荷/预算、检索/Jev20题先审、完整恢复/保留/跨库交付、其他领域建模与自然人测量仍待。动态SDK继续等待安全控制台上下文，未重试被URL安全校验阻断的浏览器或换通道。旧4次模型额度没有复用；11项不标完成、不关闭心跳。
