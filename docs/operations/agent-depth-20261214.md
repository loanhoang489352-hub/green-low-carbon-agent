# 2026-12-14　Agent 决策离线练习

按[设计](../design/agent-depth-20261214.md)新增[讲义](../learning/agent-depth.md)和[练习](../learning/agent_decision_lab.py)。第一课已验证，另五课是学习计划。没有改动产品、配置、用户数据或部署。

根目录运行以下命令，Python 使用本地虚拟环境。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 docs/learning/agent_decision_lab.py --check
'1 0 AB' | .\.venv\Scripts\python.exe -B -X utf8 docs/learning/agent_decision_lab.py 4 --quiz
.\.venv\Scripts\python.exe -B -X utf8 -m pytest -q -p no:cacheprovider tests/test_semantic_trip_20261213.py::test_comparison_after_merge_sends_only_summary_and_never_admits_other_tools tests/test_domain_actions_20261213.py::test_observed_duplicate_triggers_different_fare_and_respects_mode
.\.venv\Scripts\python.exe -B -X utf8 -m pdb docs/learning/agent_decision_lab.py 4
.\.venv\Scripts\python.exe -B -X utf8 -m pdb docs/learning/agent_decision_lab.py 2
```

8 组回放断言通过，单题交互命中 1/1，既有测试 2 passed。pdb 相对路径未解析，第 60 行 owner 尚未赋值，讲义已改用绝对路径第 61 行。按讲义复测第 4 题预算参数为 (0,2,1)，重规划动作 1 次、模拟请求 0 次、结果 AB。第 2 题临时改为 140、150 分钟，备选时差超限但票价比较仍选 B。讲义本地链接目标均存在。

证据只覆盖合成候选和模拟回复下的控制流。未测试模型实际选择质量、网络消耗、完整线上行为或学习者水平。下一课可追踪正常请求与取消路径。
