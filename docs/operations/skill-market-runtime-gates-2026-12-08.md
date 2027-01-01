# 技能市场运行时门禁实施与发布

日期：2026-12-08。依据：[设计](../design/skill-market-runtime-gates-2026-12-08.md)。本次处理的风险是 `force` 绕过安装安全检查、更新默认强制安装，以及已安装包被磁盘替换后仍能导入。检查采用合成技能，不使用真实用户数据。

## 实施与验证

- `src/skill_market/installer.py`：安装和更新均不得因 `force` 跳过未声明能力与整包摘要检查。
- `src/skill_market/loader.py`：导入入口之前复核名称、manifest、记录的摘要及未声明能力；异常返回 `admission_rejected`，拒绝执行。
- `tests/test_skill_market.py` 增加合成未声明命令调用与安装后篡改两项回归；后者验证恶意入口没有执行。
- `.venv\Scripts\python.exe -m pytest tests/test_skill_market.py -q`：20/20 通过。`scripts/audit_skill_market.py` 复审：产品技能 7 个，仅 `low-carbon-travel` 放行，6 个因未策展且缺运行入口拒绝；系统 `skill-creator` 放行且只读；研究技能不进入产品市场。

## 受管发布与线上核验

- `scripts/publish_skill_runtime_gates_20261208.py build` 构建 851 文件候选。真实进程视图的 `preflight` 通过，旧 Run `3b2b1d0838f440ccaf4f6f8d15c299ba`、文件数 851。
- `apply` 成功，新 Run `cdb6889608db4015af4b2e817a9a6719`；只替换 installer、loader 两个文件，其余 849 个 SHA 不变；19 份私有数据库备份，回退启动 0。回执：`.dev-run/skill-runtime-gates-20261208/publication.json`。
- 线上两目标实际 SHA 与 manifest、冻结回执均一致。`https://greenagent.top/api/ready` 返回 200。此前出行评论与局部 Harness 的 11 目标发布已完成，见[记录](travel-comment-harness-market-progress-2026-12-08.md)。

## 边界与下一步

这是安装、加载门禁，并非 Python 进程沙箱，也不是代码签名。已安装技能入口仍在主服务进程运行；核心工具的能力边界、插件隔离、跨任务留出评测和灰度回滚尚需独立设计及实施。当前只核验合成恶意包与既有成功包，未证明对所有恶意代码有效。若本次发布出现回归，在本 Run 仍为当前且无在途任务时运行 `scripts/publish_skill_runtime_gates_20261208.py rollback`；备份私库不自动倒回业务记录。
