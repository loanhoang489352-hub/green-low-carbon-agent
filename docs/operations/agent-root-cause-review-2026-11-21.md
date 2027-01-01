# 十角度审查与防复发实施记录

2026-11-20启动，2026-11-21接续。先行[设计](../design/agent-root-cause-review-2026-11-20.md)，最终[报告](../design/agent-root-cause-findings-2026-11-21.md)。

## 实际改动与归属

- `.github/workflows/ci.yml`、`test.yml`显式bash，保证GitHub启用-e/-o pipefail；移除live测试管道尾部吞失败的echo。未修改测试范围/依赖/Python版本。
- 新增6项工作流行为检查：解析真实YAML步骤，在真实Git Bash中以成功/失败的测试命令替身执行，验证退出码传播。
- 新增13项独立transport慢取消检查实验；先观察并行候选13过，再通过HEAD四源的独立模块覆盖快照验证9真失败。首个名为transport-before.xml的文件实际测试的是已变化的并行候选，**不是修前证据**；真正基线为transport-head-before.xml。
- 新增只读CLI `scripts/audit_agent_change_risk.py`、十角度报告和工程规则，更新PROJECT_MEMORY索引。
- provider_runtime、llm_wait、llm_async、llm_stream四源由并行loop77修改；之后还观察到槽位/出行相关并行修改。本轮没有修改、回退或发布这些源，独立候选通过不能代替其完整发布验收。

## 命令与实际结果

环境：Windows，系统Python3.14.3、pytest8.4.2，Git Bash。没有模型/地图调用或生产数据库读写。

|命令|结果|
|---|---|
|`python scripts/audit_agent_change_risk.py --end 2026-11-20 --output docs/operations/evidence/agent-review-20261120/inventory.json`|枚举5提交、350文档、295可解析Python源；1个legacy.py实际为Markdown|
|`python -m pytest tests/test_ci_failure_propagation_20261120.py ... --basetemp=.dev-run/agent-review-20261120/ci-before-tmp2 --junitxml=docs/operations/evidence/agent-review-20261120/ci-before-red.xml`|4过2失败，真正复现吞测试失败|
|HEAD四模块覆盖，`PYTHONPATH`先baseline/src后项目src，`python -m pytest .dev-run/agent-review-20261120/baseline/test_checkpoint.py --confcutdir=.dev-run/agent-review-20261120/baseline -c .dev-run/agent-review-20261120/baseline/pytest.ini -p no:cacheprovider --tb=short --junitxml=docs/operations/evidence/agent-review-20261120/transport-head-before.xml`|4过9失败；旧SDK迟到启动与未扣检查耗时|
|`python -m pytest tests/test_ci_failure_propagation_20261120.py tests/test_transport_checkpoint_deadline_20261120.py -q --tb=short -p no:cacheprovider --basetemp=.dev-run/agent-review-20261120/after-tmp --junitxml=docs/operations/evidence/agent-review-20261120/targeted-after.xml`|19过，0失败，1.48秒；是测试耗时，不是产品延迟|
|`git diff --check -- .github/workflows/ci.yml .github/workflows/test.yml docs/PROJECT_MEMORY.md`|通过|
|`python scripts/audit_agent_change_risk.py --help`|通过|

初次CI测试6个setup错误：系统pytest临时目录权限；第二次指定workspace basetemp但父目录缺失，仍6个setup错误。创建本轮专用父目录后才得到4过2个行为失败；前两次不算缺陷证据。所有XML保留，未隐藏或放宽断言。

GitHub API第一次sandbox网络受限；经正常审批只读请求成功返回`[]`，工具输出chunk72b86b。之后尝试归档HTTP状态/响应的追加请求被自动审批额度限制阻止，未执行；summary.json明确是成功工具输出的重建说明，不伪造原始HTTP档案。

## 状态、回退与未完成

已完成本轮调查、CI本地修复、独立验证、审查CLI、报告及规则归档。证据在[evidence目录](evidence/agent-review-20261120/summary.json)，包含来源SHA与XML哈希。

**没有推送、远端GitHub Actions运行或本轮产品部署。**当前本地领先远端的8提交含大批累计工作，不能为激活两个工作流把它们一并推送；应以独立小提交/分支发布CI改动并观察真实Actions结果。本轮未新建分支或改.git。并行loop77产品发布由其原任务负责，不用这里19过替代其受管发布。

回退仅还原本轮两工作流差异、移除本轮新增CLI/测试/文档及记忆索引，不还原并行源。远端CI未运行，故不存在本轮远端回滚；生产维护/重启0。

性能当前只有历史线索、源码边界和合成反例，没有同环境变更前后线上样本，不能给真实最慢PR或P95排名。全量文档做了扫描索引，人工深查是报告中的重点事件簇，未记录/不可追溯事故不编造。下一步为阶段延迟采样、细粒度提交/CI发布和逐任务简化；参数调整继续遵循既有先审约定。
