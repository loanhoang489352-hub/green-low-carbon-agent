# Loop第二轮：实际初始化、schema与HTTP能力观测

日期：2026-10-31，Asia/Shanghai。按架构loop继续A11的独立可验收工作单元。先读PROJECT_MEMORY、loop合同、架构审查和台账，再写[本单元设计](../design/agent-capability-observation-2026-10-31.md)后实施。**本地接线与独立release候选验证完成，未上线，A11整体仍未完成。** 无需当前用户操作，心跳继续推进其余架构合同。

## 实际改动

- 新`server/startup_observations.py`记录unknown/starting/ready/failed与初始化generation；snapshot使用独立短锁，不等待main构建锁，不导入main或调用get_agent。失败/迟到结果只记固定状态，不能覆盖新版尝试。
- main真实初始化开始/成功/失败接入观测；保留原初始化锁、构造失败可重试和成功后发布实例。rag_enabled仅作为构建时本地加载观测，不是外部provider健康证明。
- 新`server/capability_probe.py`只读查询固定schema元数据；SQLite URI mode=ro及query_only，缺库不创建，缺列不迁移，不SELECT用户行、不返回路径或异常。家庭库失败独立于基础chat。energy规则只观察已加载模块，不主动导入构造；旅行没有真实工具观测时保持unknown，绝不以配置key推ready。
- `build_capability_report`新增energy_storage状态支持，旧调用省略仍保持首轮合同；真实probe显式传家庭schema结果。
- 新公开`GET /api/agent/capabilities`返回能力及有限观测scope、external_provider_checks=not_performed，不访问handler.agent。原`/api/ready`语义/状态码保持，只增加accounts_database_reachable和新能力地址说明，不让监督器因冷初始化误触发重启。

源核查发现Registry尚有legacy accounts.id/sessions、profiles表，实际运行AccountManager用accounts.account_id/user_sessions/account_profiles，UserProfileManager用user_profiles.profile_data。首版候选按Registry可能误判；发布前已改为实际运行必要列，正常fixture从实际运行模块的字面CREATE DDL创建，增加Registry-only旧库不能就绪反例。未据此迁移Registry/生产库，schema归属统一留入A01/A03后续合同。旧37项通过不能代替最终39项的更正后结果。

## 验证及真实边界

相关组合**39通过、0失败/跳过**：首轮15项 + 本轮15项新测例 + 9项现有并发/容量/取消回归。不是39项全部新增，也不与工作区和候选重跑相加。

- 冷初始化期间数据库可达但chat能力未ready；实际main函数并发构造仍一次，snapshot在构造未完成时可立即读取；失败可观察且重试成功。
- 正常运行schema、旧Registry-only、家庭缺variant_id、损坏/缺库只读检查；不读业务行、不创建缺失目录/文件、不泄漏路径/异常文本，主库字节保持。
- 本地规则/检索退化、旅行未知和家庭schema失败按领域独立报告；没有外部请求，无法据此宣称提供商已可用。
- 真实system路由使用agent属性访问即失败的handler验证；实际localhost HTTP验证初始化starting时新能力端点报告未ready，旧ready仍200/true且scope正确。
- 全9项已有并发队列/停止后容量/账号与inline互斥/受管HTTP饱和/健康可响应/一次构建回归通过。

命令：

```powershell
.venv/Scripts/python.exe -m pytest tests/test_capability_readiness_20261031.py tests/test_capability_observation_20261031.py tests/test_chat_concurrency.py -q --junitxml=.dev-run/architecture-loop-20261031/cycle2-tests.xml
python .dev-run/architecture-loop-20261031/build_capability_candidate.py
# 在capability-candidate目录，使用项目同一venv执行相同3模块
D:/green-agent/.venv/Scripts/python.exe -m pytest tests/test_capability_readiness_20261031.py tests/test_capability_observation_20261031.py tests/test_chat_concurrency.py -q --junitxml=../cycle2-candidate-tests.xml
```

普通sandbox首次真实HTTP连接报WinError10013，28通过/1权限失败已保留；没有改断言跳过，获准仅localhost测试权限后执行。最终工作区39通过（2.86秒）、独立release候选39通过（2.67秒）。测试使用隔离合成库；DDL只提取实际模块的字面SQL，不执行可能读取env/创建根目录的main/账号构造器。没有生产账号、原始聊天或画像查询，没有模型/高德/公网请求。

## 候选、发布与下一步

实际release为20261013-002655-93aa2b，修改前main/system与工作区字节一致。独立候选仅overlay5应用文件（3新增）：main、system路由、capabilities、startup_observations、capability_probe；src/web/config/plugins/knowledge_base从实际release复制，不带生产data或其他dirty工作。清单与差异见[候选SHA](evidence/architecture-loop-20261031/capability-candidate-sources.json)、[diff](evidence/architecture-loop-20261031/capability-candidate.diff)。

受管线上目标SHA仍等于改前值；**未发布、未重启、未改配置/隧道/生产schema**。当前应用重启计数2/3，先与A01–A03形成可验收阶段再做限定发布，避免辅助模块每轮单独重启。下一轮优先共享RunContext/领域生命周期与版本幂等执行，让后续工具观测接入；A11任务级质量门禁、完整能力及上线仍待完成。

回退可撤销本轮main/system增量调用与3新模块，保持原初始化锁/ready及其他任务文件。因尚未发布，无需线上回退。真实外部模型4次旧额度已耗尽、20题先审及实测依赖继续保留。

结果入口：[cycle2-result.json](evidence/architecture-loop-20261031/cycle2-result.json)、[独立候选XML](evidence/architecture-loop-20261031/cycle2-candidate-tests.xml)、[权限失败XML](evidence/architecture-loop-20261031/cycle2-sandbox-failure.xml)、[证据SHA](evidence/architecture-loop-20261031/evidence-sha256.json)。
