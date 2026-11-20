# 第43轮公共日程时间下界：本地实施与验证

2026-11-05，Asia/Shanghai。[先行设计](../design/agent-itinerary-time-bound-loop43.md)、[结果](evidence/architecture-loop43/cycle43-result.json)。已设计、已实现、已本地验证；**未部署**。

## 实际改动和判断范围

新增time_bound确定性校验，handler在每次validate（含修订后）从结构化建议停留和当前方式内公共相邻路段最短时长算下界。复用原public_point/public_leg/day_signature，拒跨任务/version、坏schema/位置/城市/模式、缺点桥接、坏数值/几何/来源和重复道路；有限候选不改排名或调用次数。分数精确比较原十进制输入与一天1440分钟。超过则追加public_day_time_exceeded、Run/command为partial，提示减少停留/拆分；有缺失明确unknown。未超过只是not_excluded，full_trip_feasible始终null；零值和缺失分开。公开行政区字典沿原codec冷读，不新读库/网络/用户资料。

time_execution给task/version/规范输入hash及日序/计数/时长，不含地点/坐标/原始payload/私密诊断；正文共源。JSON/SSE/jobs和命令保存/冷查询/幂等重放沿原链保持partial；新用例通过原路由函数与适配器，非新真实HTTP/浏览器布局验收。原公共地图codec/hash、几何、候选和历史卡不扩，旧Markdown/mixed不回填；时间记录不是完整不可变PlanArtifact或实时班次/全天可行性。原公共覆盖complete在时长unknown时仍只代表该有限范围，无整趟完成主张。

## 测试命令、失败与结果

均使用仓库`.venv/Scripts/python.exe -X utf8`。最初 `-m pytest tests/test_itinerary_time_bound_loop43.py -q --junitxml=.dev-run/architecture-loop43/baseline-tests.xml`：当时2例均真实失败（超24h仍complete、无缺失时间说明）。产品接入后加 `tests/test_itinerary_mode_guard_loop31.py -q`，initial-tests 28通过；扩大focused-tests 59项55通过4失败/1合成worker警告。4失败为新夹具少传request及三个新任务误用继续补路定位禁止器，原XML/log保留，只修新夹具、未改原定位守卫或允许网络。

静态复查后 `-m pytest tests/test_itinerary_time_bound_loop43.py -q -k 'bad_journey_schema or malformed_task_dictionary' --junitxml=.dev-run/architecture-loop43/hardening-baseline-tests.xml`：2失败33未选，分别为坏schema仍可计算和畸形字典AttributeError。pre-hardening保存当时两产品及测试SHA；补严格schema和固定unknown，首focused-final-tests 61通过（35新+26原方式守卫）后，输入身份复查发现总天数未纳入摘要。identity-baseline-tests 中1个真实反例失败（总天数变化而hash未变），首完整候选2342通过1失败4旧跳过及冻结源已封存；原结构化展示断言发现未知脚注误写“建议停留”，保留原断言改为“停留时长未知”；加入days_expected和duration_days摘要后，最终focused-final-tests **123通过**（36新+26原方式守卫+61原结构化用例）。多候选最短、1440精确边界/浮点舍入、缺值/0/中间点缺口、坏模式/来源/几何/位置、同路改停留、修订重算及移除过期时间警告、保存/重放和三个传输入口均覆盖。

最终 `python -X utf8 .dev-run/architecture-loop43/build_and_verify.py` 后 `python -X utf8 .dev-run/architecture-loop43/run_candidate.py`：以最新实际release为底的累计候选 **71源（41新增）/84模块2348项=2344通过、4既有跳过、99既有警告**，控制台1202.95秒/XML 1189.400秒；36新/390相关由最终XML提取，不把重复运行相加；loop新增累计1483。8类39基础合同过，11模型/10工具/65受控transport，release_eligible=false。执行/spec/runtime协议与上轮保持，公开运行版本快照前后相同，非完整环境锁或质量/真实服务验收。

## 兼容、回退、发布和剩余工作

仅两产品（handler旧源、新helper），其他69产品/83旧测试模块保持SHA。移除新work字段、validate时长分支及finalize说明/metadata后完整AST与冻结旧源一致；原地图/观测codec保持。生产源/manifest/5受保护SHA与固定greenagent.top/data-prod/8001/命名隧道/网络保持，D1及连接启动修复不回退。没有生产迁移/部署/重启/新活性或监听族复查、外部真实模型地图、旧额度复用或生产资料外发。

回退只恢复本轮handler并停用helper，不删任务/证据或回填历史。[证据清单](evidence/architecture-loop43/evidence-sha256.json)包含原失败、夹具错误、加固前源与反例、最终源/测试/规格/harness/runtime及脚本。PROJECT_MEMORY只归档SHA及当前摘录，无.env/生产数据库/原始私密对话定位。

缺失用户日期/可用时段、酒店/接驳/休息排队、全天步行、开放预约天气、实际班次、合法替代修订、完整时长来源/产物和其他A01–A11仍待。独立质量、取消aware回退/限定发布闭包、检索Jev先审、新载荷预算、安全地图上下文和真实测量依赖保留。11项未完成，automation ACTIVE。

首完整候选CLI因pytest失败未执行，不把它写成门禁已过；最终候选重新生成观测并核验门禁。总天数反例命令为 `python -X utf8 -m pytest tests/test_itinerary_time_bound_loop43.py -q -k expected_day_count --junitxml=.dev-run/architecture-loop43/identity-baseline-tests.xml`，1失败35未选。原结构化回归的断言及其余83旧模块不改。首候选一次30秒等待栈在source_binding本地Path.read_bytes，随后继续，不推断服务首因。

下一独立工作优先收敛已实现能力就绪报告的最小发布闭包：先核对实际release接口/依赖及当前受管边界，准备限定候选、SHA、测试、备份和兼容回退，再按既有授权推进可独立发布部分。本轮时间校验依赖尚未发布的结构化领域链，不能裸发两文件或整包71源；不重复询问已执行D1，新增维护影响另按具体范围处理。
