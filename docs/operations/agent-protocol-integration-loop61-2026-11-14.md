# 第61轮当前release协议候选集成（持续推进）

## 2026-11-15接续：限定修订集成完成本地验收

62/64/65/66六源限定移植后候选72目标、628非目标保持。merged7在978通过后旧17 legacy流测试仍期待执行而停于65已设计的503；按65记录仅修相应legacy入口的旧期望，增强JSON/trace/jobs等待/取消/版本冲突原断言保持。remainder8从17模块续跑1839通过/4原跳过；JUnit去重合并共**2789通过、4跳过、0最终失败/错误，2793项**。新加入46两模块也纳入，不能将两批通过数直接相加。72目标SHA运行前后保持；[合并结果](evidence/architecture-loop61/merged-result.json)。

当前真实release已被既有其他发布更换为20261115-005155-d2e329，core/commands/run_context/run_journal/langgraph_agent字节观察与上述新修相同；不从文件存在补造另一发布全部批准、测试或迁移证据。本轮没有把旧61包覆盖到新release。独立质量、graph完整生成/带检索正常启动、真实provider新预算、20题先审与完整11项继续，release_eligible=false保持。64仅同库终态原子，STM另库恢复仍不能从保存正文自动补成功。

日期：2026-11-14，Asia/Shanghai。依据[设计](../design/agent-protocol-integration-loop61-2026-11-14.md)，71个已审目标从当前root取指定实现，其余文件以实际release为基线；没有整包复制dirty产品或生产数据库。候选仍未部署。

## 冻结基线的实际结果

71个目标SHA全部匹配，629个非目标公开源/资源与实际release字节一致。267个Python文件AST解析成功；另一个既有pet/numeric_rules_v1_legacy.py为误用.py后缀的Markdown设计，发布基线同SHA、无已见代码引用，保留并明确报告，不改无关工作。

使用生产.venv解释器在隔离候选运行。第5批2392通过、4原跳过后，新增48模块因缺LOOP48_EXPECTED_ROOT在setup失败；补48/49/50/51候选绑定环境后，仅续跑余下模块321项全过。按JUnit节点身份合并去重，**2713通过、4跳过、0最终失败/错误，共2717项**。原setup错误及更早失败日志/XML全部保留，不将单批失败伪称首次全绿，也不将重复运行次数累加。

八类受控任务实际通过：换城、幂等重放、家庭舒适限制、取消迟到结果、冷历史恢复、未知路线覆盖、JSON/SSE/jobs一致性、旧版选择拒绝。版本绑定报告contract_passed=true、release_eligible=false；65次provider_requests为本地合成传输请求，真实模型/地图请求均0。它们不能当真实服务成功率、独立质量或自然人收益。

## 失败与运行器修正

1. 系统TEMP中的owner租约访问失败，改为本轮隔离TEMP/TMP，同源单模块36项通过。
2. 系统Python存在5个重复规范分发名，保留runtime_binding拒绝，改用没有重复分发的生产.venv。缺少pytest_timeout只复制纯测试插件到本轮目录，不安装生产依赖。
3. 两次Node子进程门禁误拒与Windows JS引号解析错误保留，白名单仅解析解释器/测试脚本参数，Node继承禁网络/子进程preload。
4. 全局LLM_MOCK绕过既有受控SDK测试，1107过后的超时断言失败保留。仅该测试模块关闭外层mock，SDK仍为原受控替身，不改断言/产品。
5. 48–51原测试要求显式候选源码绑定，setup失败修运行器配置，没有取消测试。

SQLite与网络审计覆盖父进程，若干冷进程有各自明确守卫，Node继承preload；此证据不声称是OS级隔离或为所有子进程提供了完整系统调用审计。生产DB未被复制或作为验收夹具。日志为合成测试，不归档原始用户材料。

## 发现及后续

[独立发布审查](agent-protocol-release-review-loop61-2026-11-14.md)识别三个旧HTTP执行入口绕过共同Run，以及graph异常结果适配的失败语义疑点。第62轮公开载荷冻结、第64轮Run/command同库终态已独立验证；第65/66轮正在修入口与graph失败。这些后续源未在上述冻结测试期间替换；合入后须更新SHA和必要联合验收。

未启停、重载、迁移或部署。只读本机ready=true，所读state显示原run218fd481e52245fc8f64731e8569bc20/监督器27872/应用21792/隧道33244、server1/tunnel0；这不是新公网SDK或模型验收。初次按错误顶层字段投影出null后已按嵌套字段纠正，不以null推定进程不存在或额度未知。

完整71目标仍不具备发布资格，stage六项pending及具体入口问题均保留，不改false门禁冒充已达标。A01–A11未全部完成；20题先审、真实服务新载荷/预算及真实住户测量继续。证据在[evidence/architecture-loop61](evidence/architecture-loop61/baseline-result.json)，原始合成工作目录为.dev-run/architecture-loop61。
