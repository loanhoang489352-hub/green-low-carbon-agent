# 独立入口传输预算接线

- 已设计、实现并受管部署：20261231-022242-79ce66。仅变更 model_admission.py、provider_runtime.py；独立 ReAct 调用复用模型预约预算，执行显式传输上限和取消、期限检查。已有 RunContext 保持原预算与过期预约语义。无预约的旧调用保持原行为。
- 验证：候选 690 文件与隔离副本 SHA 一致；211 项合成测试通过。扩大回归 293 项通过、5 项排除；原基线同环境复现其中 3 项 30ms 时序失败，另 2 项流式用例已单独通过。没有将这些排除项算作通过。使用模拟 SDK，真实模型及地图请求 0。
- 发布：基线 20261230-211618-b98cb4；候选清单 SHA256 5d3ab620e398712ed7f8c1c446b9c0a1a00f3bbdbb8f09852fd27334cb246a95。受管切换前 26 库备份和 quick_check 通过；切换后清单、监督器、服务、同名隧道身份及本地公网就绪核验通过。回退依据 previous.json，保留数据目录和 8001 配置。
- 证据：.dev-run/transport-scope-1231 的 candidate.json、checks.json、previous.json、published.json、verification.json；专项测试 tests/test_transport_scope_loop85.py。
- 限制：仅显式配置上限的已接线传输受限制；不改变默认模型、重试或排序。完整 11 项尚未完成。
