# 第42轮基础任务环境绑定：本地实施与验证

2026-11-05，Asia/Shanghai。[先行设计](../design/agent-stage-runtime-binding-loop42.md)、[结果](evidence/architecture-loop42/cycle42-result.json)。已设计、已实现、已本地验证；**未部署**。本轮没有生产数据迁移、真实provider、新预算消费、服务控制或旧受阻监听进程族检查。

## 改动和可复核依据

source_binding 原来只看公开应用/提示/KB/config/factors/spec/harness，相同源码而依赖版本或SQLite运行库变化仍接受旧观测；两个真实修前失败保留。新增 evaluation.runtime_binding，读取固定公开 Python 实现/cache_tag/五段版本/platform/指针位数/SQLite版本及分发名与版本，规范排序、唯一名称、有界枚举和固定失败；不读安装路径/direct_url/环境/生产资料或导入分发包。旧应用源之外仅两份明确 evaluation 产品改动，一旧一新；68个其他产品、82个旧测试模块保持。

binding schema v2 加 runtime SHA；严格相等后才接受，v1不能自动升级。末尾核对覆盖所有提示/harness重复读取。规格、标签、原执行协议和评分/完成计算不改。原8类39基础合同通过，但 release_eligible=false；仍非独立任务质量、真实服务成功率或用户收益。

## 实际验证

修前两个版本变化反例均失败；初50通过，扩大75通过（27新+48旧）。首完整候选2311项2307过4旧跳过已封存，其成绩只对应冻结源。随后末尾重复提示读取的时点反例真实失败，保留原XML/源码，调整为先完整物化binding再复核环境。新增反例使最终新用例为28。

最终命令：`python -X utf8 .dev-run/architecture-loop42/run_candidate.py`。从最新实际release构建70源（40新增）/83测试模块，**2312项=2308通过、4既有跳过、99既有警告**，控制台419.84秒/XML 416.260秒；最终相关106项从最终XML提取，不把初测/内嵌检查重复相加；loop新增累计1447。依赖漂移/解释器身份/SQLite、顺序与名称规范、重复/坏字段/过量/异常、私密字段拒读、生成时前后变化、v1拒收、CLI固定2码及无agent导入均覆盖。

各命令均使用仓库`.venv/Scripts/python.exe -X utf8`。最初 `-m pytest tests/test_stage_runtime_binding_loop42.py -q --junitxml=.dev-run/architecture-loop42/baseline-tests.xml` 在该文件当时仅2例时两项失败。加入产品后，同一文件加 `tests/test_stage_startup_binding_loop38.py tests/test_agent_stage_gate_loop11.py -q`，依次输出initial-tests（50通过）、focused-tests（75通过）及focused-final-tests（76通过）XML/log。末尾反例使用 `-m pytest tests/test_stage_runtime_binding_loop42.py -q -k final_prompt_read --junitxml=.dev-run/architecture-loop42/boundary-baseline-tests.xml`，1失败27未选。两次完整候选由build_and_verify.py→run_candidate.py顺序执行，前次原始目录保存在first-candidate；不是并发或重复计数。

记录本轮解释器与160个已安装分发的公开版本快照；候选前后相同、与观测/CLI摘要一致。仅前后观察，不证明期间绝无瞬变，也不是依赖字节完整性或完整环境锁。8类39基础合同过，11模型/10工具/65受控transport，未新增外部模型/地图请求。旧观测未回写。

## 兼容、发布状态及剩余工作

源/脚本/测试/规格/harness/runtime及release manifest与5受保护文件SHA核对。evaluate只改binding谓词，评分计算外AST保持；source_binding之外原常量/规格/协议保持。原源与两个失败、首候选、时点失败、最终候选均留档，[证据清单](evidence/architecture-loop42/evidence-sha256.json)可复核。

首候选出现一次30秒faulthandler栈，位置为source_binding本地Path.read_bytes；后续完成2307通过4跳过。不据一次栈确定根因，也不据此改变生产或外部服务判断。CIM只读清单受限未取得，没有改权限重试或代替旧受阻监听检查。

没有生产部署/迁移/重启/新的活性探针或监听族重试；greenagent.top/data-prod/8001/命名隧道/网络保留，D1和连接启动修复保持。依赖版本绑定是本地评测协议，不意味着已封存插件、环境开关、模型权重、OS/CUDA库或依赖字节；完整环境/独立质量/真实服务/有无画像WikiJev对照仍待。取消aware回退/发布依赖闭包、完整可执行队列/保留/跨库及其他A01–A11验收未完成；检索/Jev先审、地图安全上下文、新载荷预算/真实测量限制保持。

回退只还原本轮 evaluation 两源，不删除旧新证据或改数据库；v2观测不能当v1成绩。PROJECT_MEMORY仅归档SHA和当前索引摘录，不复制历史私密材料。11项未完成，automation ACTIVE。
