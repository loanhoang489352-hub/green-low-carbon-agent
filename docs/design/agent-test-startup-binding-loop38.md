# 基础任务门禁绑定pytest启动配置（loop38）

2026-11-04，Asia/Shanghai。已读PROJECT_MEMORY、持续推进合同、架构审查及逐项台账，承接loop37的66源候选。本轮选择A11的独立可验收缺口：source_binding虽已包含src/web/config/KB及三份具体harness文件，却未绑定实际pytest.ini和tests/conftest.py。共享fixture、导入路径/环境或测试启动配置改变后，旧基础任务观测仍能被原门禁接受，不能完整追溯执行设置。

## 范围与合同

仅修改src/evaluation/agent_stage.py的source_binding：将pytest.ini和tests/conftest.py纳入既有harness摘要且视为必需输入。保持报告结构schema_version=1及已有字段，以不同harness摘要拒绝旧观测；不自动升级/重写历史证据，也不根据旧通过数推定新配置已验证。specification/8类39检查/EXECUTION、模型、Jev、检索、阈值和排序均不改，release_eligible继续false。

两个新增输入仅按明确路径读取源字节并哈希，不导入/执行conftest或解析pytest配置以启动插件；现有CLI仍不初始化agent、RAG或模型。明确prompt/harness输入须存在且解析后仍为其原始规范路径，先校验再扫描/哈希；源组目录及符合扫描后缀的路径同样拒绝解析别名，不能把指向.env/data/logs的别名当公共源或启动配置读取。被拒绝的输入只返原invalid_stage_evidence，不回显路径、内容或异常。解析别名用受控Path解析反例验证，不冒称Windows真实symlink权限/重解析点实测；可信源并发替换/所有硬链接来源识别不在本轮保证内。

## 验证

先冻结单产品/原gate测试、66源和当前release指纹。先复现两条反例：只改pytest.ini或conftest，原binding未变且旧观测仍被接受。然后修产品与旧测试的最小合成目录（补齐新必需配置，原断言不放宽），验证改动/新增/缺失启动输入、同字节不失效、其他非执行资料不影响、非法别名/缺文件固定失败、配置未执行/未初始化模型，以及实际CLI对陈旧观测返回2。

使用隔离合成文件/数据库/账号及受控transport，不读生产用户资料，不复用旧4次请求。最新实际release重建66源候选，其他65源SHA保持，source_binding之外AST相同；加本轮模块并运行相关原门禁和基础任务合同，重算binding而非改标签/观测来适配通过。root检查不称独立质量；无浏览器重试/绕过或新真实模型、地图请求。

## 依赖、发布与回退

当前生产JEV_ROUTING_MODE=active、UNDERSTANDING_MODE=hybrid仅以既有两项开关只读确认；loop37完整路线Jev兼容补丁仍仅本地。现有受管程序和运行中监督器均有3次应用加载硬上限，单纯再调用restart-app无法加载第四次；不能改计数或stop/start绕过。该发布依赖单独保留，后续须准备具体受管维护/限定补丁及新的明确批准，本轮不更改生产控制器、配置或进程。

本轮只本地实现/验证，不生产迁移/发布/加载；保greenagent.top、data-prod、8001及命名隧道/网络。回退单产品与本轮最小测试目录补充，旧门禁随旧规则恢复；已有新/旧观测文件不删、不混用，需相应版本工具和明确指纹。检索/Jev20题先审、真实服务新载荷/预算、独立质量/实测与安全地图控制台依赖不变。结束写operations、记忆和台账，区分实现/验证/部署，11项与automation保持ACTIVE。
