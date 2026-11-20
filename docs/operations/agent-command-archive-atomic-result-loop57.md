# Loop 57 实施与验证：消息归档与幂等回执同事务

日期：2026-11-10。状态：已设计、已实现、已本地验证；未部署。

## 实际改动

依据[设计](../design/agent-command-archive-atomic-result-loop57.md)，只处理 A03 同一 STM 数据库的提交窗口：

- `src/agent/commands.py` 增加稳定回执投影与预备函数。命令 metadata 仍绑定原 command id / claim token / Run id；payload 保留首答 trace，去掉只在外层补充的 run/command 字段，固定保存成功投影。2 MiB/hash/owner/journal 守卫保持。
- `src/agent/core.py` 在 `_save_conversation` 前把 marker 与预备回执放入 assistant metadata，因此 user/assistant 消息及回执由已有 `add_messages` 同一 STM 事务提交。事务提交成功后才发布预备的保存成功/终态 trace；提交失败发布保存失败，未提交对象对只读回执查询不可见。原历史格式无内嵌回执时仍可由后置兼容路径补齐。
- `src/agent/trace.py` 给 `add`/`finish` 增加默认开启的 `emit` 参数，并增加发布已准备步骤的方法。既有调用缺省语义不变；此处只用于将持久化成功事件延迟到STM commit后。
- `tests/test_command_archive_atomic_loop57.py` 新增3项；`tests/test_command_receipts_loop8.py` 更新旧故障注入，使其明确模拟兼容期旧writer（移除内嵌回执）后再注入补齐失败。

## 验收

修前：原实现两个独立 STM 写事务之间若退出，assistant 消息存在、command_result 缺失。本轮以同事务故障和跳过后置hook分别覆盖该边界。

最终命令：

```text
python -m pytest tests/test_command_archive_atomic_loop57.py tests/test_live_command_archive_read_loop56.py tests/test_live_command_archive_faults_loop56.py tests/test_command_receipts_loop8.py tests/test_command_recovery_loop9.py -q --disable-warnings --maxfail=1
```

结果：**109 passed, 0 failed, 0 skipped, 1 warning，106.22秒**。覆盖同事务崩溃窗口、同事务回滚、冷只读恢复、同marker幂等、不覆盖冲突对象、首答/重放结果与trace兼容、旧格式回执补齐失败关闭，以及loop8/9命令claim、状态与恢复合同。初次44项聚焦运行触发旧测试仍要求无trace；保留trace后继续。首个109项回归又发现旧 `artifact_attach` 注入未再命中主路径；按设计改成模拟legacy writer后让兼容补齐失败，最终109项通过。早期失败作为测试演进记录，不计入最终通过数。

`python -m py_compile src/agent/commands.py src/agent/core.py src/agent/trace.py tests/test_command_archive_atomic_loop57.py tests/test_command_receipts_loop8.py` 通过。

范围指纹以loop56冻结快照为基准：571个源/测试文件里仅`src/agent/commands.py`、`src/agent/core.py`、`src/agent/trace.py`、`tests/test_command_receipts_loop8.py`四项改变；674个受保护实际release/配置文件SHA全部不变。新建测试一项。最终源指纹、测试和本记录见[evidence](evidence/architecture-loop57/cycle57-result.json)，证据目录SHA清单为`sha256.json`。

## 限制与未完成项

这只是 STM 内消息与回执同事务；Run journal 在另一个 SQLite 库，Run终态完成仍有跨库窗口，本轮没有实现跨库原子提交或恢复协议。尚未形成完整 actual-release 候选，也未对新路径作线上模型质量/用户价值验收；单元通过不等于11项架构验收。

未读写生产数据库/真实用户资料/STATE，未发模型或地图请求，未迁移、发布、重启、改网络/DNS/端口或控制服务。此前 D1/D2 一次性维护批准不复用；既有20题先审、新真实服务载荷与预算要求不变。下一步可继续独立处理 Run/STM 跨库提交后可恢复闭包或相关任务级门禁，先设计、保留失败证据，不以空状态补造运行归属。
