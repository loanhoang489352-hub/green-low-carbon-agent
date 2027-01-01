# 显式模型传输预算发布记录

- 基线：20261230-063224-6c608b；限定变更 src/agent/tool_runtime.py 与 src/agent/run_journal.py。
- 已实现：RunBudget 可显式指定 max_llm_transport_attempts，默认 None 保留现有重试；已接线传输达到上限时停止，拒绝不计数，摘要和 RunJournal 保存上限及停止码。逻辑调用额度独立。未接线请求不受此限制。
- 已验证：与候选清单全部文件 SHA 一致的隔离副本中，204 项合成回归通过，覆盖并发、零额度、取消、期限、日志过滤和原有 SDK 重试。未发送真实模型或地图请求。
- 已部署：20261230-211618-b98cb4，清单 SHA256 74a6f354e9f93b3b3b38d5f09f21240af657a79bd6729fda5c21755c753b1663。受管切换前 26 库备份并通过 quick_check；切换后清单、监督器、服务、同名隧道及本地和公网就绪核验通过。端口与数据目录保持不变。回退使用候选目录 previous.json 与受管 switch。
- 证据：.dev-run/transport-cap-1231 下的 candidate.json、checks.json、previous.json、published.json、verification.json。新合成测试保存在 tests/test_transport_cap_loop84.py。
- 边界：本次仅提供显式预算能力，未为现有调用启用传输上限，未改变模型与重试配置；完整 11 项仍未完成，不能据此声称全局外部请求均受限。
