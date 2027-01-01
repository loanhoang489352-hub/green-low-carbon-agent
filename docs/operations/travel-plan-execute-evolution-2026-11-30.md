# 点到点出行计划执行与经验门禁：实施和发布记录

日期：2026-11-30（Asia/Shanghai）。设计先行：[方案](../design/travel-plan-execute-evolution-2026-11-30.md)。本轮目标来自用户明确要求；所有示例为合成数据，不保存原始私密对话、定位或密钥。

## 实际实现

- `src/agent/travel/route_handler.py` 在现有 prepare/propose/execute/validate/finalize 同 Run、单工具预算内增加五步结构化计划。每步记录依赖、状态、可公开的证据计数/条件及问题码；缺起终点为 waiting_user，工具或观测失败为 partial，阻断后续步骤。候选路线通过数值/方式/归属结构校验后，再由 `travel/plan_check.py` 校验推荐资格、组合预览排除、天气禁忌和最高得分。错误推荐仅从本次已核候选确定性重选一次，不额外调用地图；不能确定则不展示路线或具体数值。
- `src/agent/core.py` 的 ReAct 工具回填分支也对路线结果执行结构和语义校验，并从核验结果生成路线正文；阻止模型自由文本引用工具结果不存在的数字。`context_pack.py` 增加有来源和字符上限的经验节；当前没有已激活真实经验。
- `src/agent/experience.py` 与 `scripts/experience_review.py` 提供主任务之外的人工审阅闭环：固定适用域/步骤的规则码、负面反馈和同会话终态 Run 与失败 JUnit 案例关联、来源 ID 哈希、版本和规则摘要、候选/验证/激活/撤回状态；至少 3 个未参与发现的留出案例和 3 个旧成功案例全过才可激活。跨域拒绝、重复案例拒绝、规则文本变化拒绝、关闭开关立即不召回。3 个不同发现案例只达到 Prompt/Skill 人工审查资格，不自动改全局提示或模型参数。生产 `AGENT_EXPERIENCE_ENABLED` 未设置，召回默认关闭。该流程依赖审阅者绑定问题码/案例，不宣称自动归因或真实任务泛化已证明。
- `scripts/build_travel_candidate.py` 从受管旧 release 生成隔离候选；`scripts/publish_travel_candidate.py` 只替换五源码及 manifest，保留独立失败回执、私有在线备份和受管回退路径。工作区其它未发布改动未进入候选。

## 验证和失败留痕

| 验证 | 结果 | 解释 |
|---|---:|---|
| 工作区相关项分批回归 | 85 过、后续新增门禁的 54 项另轮全过 | 重复项不累加；网络/模型/真实地图调用 0 |
| release 派生候选 `candidate-v2` 根目录 86 项 | 86 过 | `tests/conftest.py` 固定插入本仓库 `src`；把测试复制到候选根后才确认实际导入候选源码。此前在工作区运行并设置 `PYTHONPATH` 的“候选 85 过”只算工作区结果，不作为候选证据 |
| 候选广义出行/行程/上下文 656 项 | 653 过、3 失败、9 warning | 3 失败全在工作区尚未发布的 `test_travel_intake.py` 新断言；候选遵守旧 release 的 intake/slots 实现，未将其它 dirty 源混入本次五目标。该三项仍未验收，不计入通过 |
| 旧 `test_logic_integration_20261023.py` 18 项 | 13 过、5 失败 | `state_store.path` 夹具缺失；在未修改旧 release 上同样 5 失败，非本轮引入；保留待单独修复 |
| 线上发布前旧 manifest | 830 项哈希全匹配 | 候选 832 项、827 个非目标保持旧 SHA |

复核命令包括：

```powershell
.venv\Scripts\python.exe -B -X utf8 scripts\build_travel_candidate.py --revision 2
# 在 .dev-run/travel-plan-evolution-20261130/candidate-v2 根目录运行，设 PYTHONPATH 为该候选 src、LOOP51_EXPECTED_ROOT 为该候选根：
D:\green-agent\.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider tests/test_agent_experience_20261130.py tests/test_travel_plan_check_20261130.py tests/test_route_handler_loop13.py tests/test_context_pack_logic_20261023.py tests/test_travel_truthfulness.py -q
# 广义候选组合：在同一根目录以 rg --files tests 选取 test_(travel|itinerary|route|context|experience_core).*\.py，再附加 test_agent_experience_20261130.py；共 656 项。
.venv\Scripts\python.exe -B -X utf8 scripts\publish_travel_candidate.py --attempt 2 --preflight
.venv\Scripts\python.exe -B -X utf8 scripts\publish_travel_candidate.py --attempt 2
```

第一轮工作区测试启动时，沙箱没有可写临时目录，pytest 未运行；经受控权限执行。经验测试首版误断言案例 ID 不可出现，修为只检查私密纠正文和绝对路径不落库。广义候选首轮漏设 Loop51 专用环境变量，20 项收集前报错；设置后 656 项完成。两次原始失败均保留，不把采集错误算作产品故障。

## 实际发布和回退

初次尝试前，受管旧实例已经停止。限定预检通过并完成 17 个私有 SQLite 在线备份/quick_check；新应用本机就绪，但 Cloudflare 隧道 QUIC/HTTP2 连接超时，公网就绪门禁未通过。发布脚本恢复旧 830 文件 manifest 和五个目标（新增两个模块撤除），全 830 SHA 匹配；旧应用随后本机就绪。首次回执保留 `status=failed` 与 `rollback_error`，因为回退启动期间公网仍不通；这不是源码恢复失败。日志还记录 DNS 刷新超时。没有改隧道/DNS/端口配置或扩大发布目标。

公网随后间歇恢复：端口检查 7844/443 连通，官网 `/api/ready` 曾超时，之后连续三次 curl 返回 200。第二次独立预检确认受管旧实例、活动 stream 0、原 830 SHA 和候选 832 SHA；以新的私有备份目录再备份 17 库并通过 quick_check。受管停止旧实例后仅安装五源与 manifest，受管启动成功。回执位于 `.dev-run/travel-plan-evolution-20261130/publication-attempt2/receipt.json`，新 run `994bfb7e1342493693f4cfd3c616eb4c`，应用 PID 31196、监督器 25864、隧道 27016；启动重试 0、回退 0。实际 release 832 文件全 SHA 匹配，827 非目标文件不变；本机和官网 `/api/ready`、`/api/health` 发布后各返回 HTTP 200。固定公网地址、8001、生产数据目录、现有网络配置保持。生产经验开关未设置，未经真实留出集验证的经验未激活。

两次备份均只在 `data-prod/.maintenance-backups/` 私有目录，不进入研究资料；逐库备份不构成跨库原子快照。真实模型/地图调用 0，线上健康检查不证明真实路线质量或自然人行为效果。首次网络故障说明公网可用性仍可能波动；受管状态与四探针是发布时点证据，不代表长期稳定性。

第二次发布五个目标 SHA256（实际 release 的 832 文件 manifest 同值）：`core.py` `a4fdc82ba5f8e62bc3b67d074c0294a24cb28c4b20f92576efa2258c35a4b0d9`；`context_pack.py` `283fbd4d782718df42c4bcbe72a2329ebcfaf20c8921b1c1f0864dde875e10ab`；`travel/route_handler.py` `8cb8de10a48e10a7e6d60eb4df7a3313c1cd1c8b1694f7faff275402e8de218e`；`travel/plan_check.py` `aa066061c7a29037a1f68c89db3767ae964b152b369da28a2e47a75ab4e87580`；`experience.py` `96de0ac7e8b383233edee896d4112a6ec91b6da082f203ce5879f2b68079f05e`。首次失败回执和旧源备份位于 `.dev-run/travel-plan-evolution-20261130/publication/`；第二次回执位于同目录 `publication-attempt2/`。生产库备份仅在私有目录。

## 状态、局限、下一步

本轮**已设计、已实现、候选专项验证、已部署并在发布时点完成公网核验**。Plan-and-Execute 实际覆盖点到点路线及 ReAct 路线工具交付边界，不冒称全域通用规划或多日行程已完成。经验闭环的登记、留出/回归门禁、版本和撤回已实现；真实用户纠正的归因、更多领域案例、Prompt/Skill 晋升与模型训练尚未验证或启用。后续需整理匿名真实失败案例与独立任务集，经人工审查和不少于 3+3 门禁再逐步启用一条经验；继续单独修复旧 intake/slots 与 `state_store.path` 测试差异，并监测隧道不稳定。若本轮源码引起回归，以首次发布保存的五目标原文件和 manifest 受管回退，经验可即刻关闭或撤回，不覆盖其它工作区改动。
