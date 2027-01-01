# 第78轮：监督器应用退出观测上线

日期：2026-11-21（Asia/Shanghai）。状态：**已设计、已实现、已验证、已部署**；对应A11局部诊断能力，完整11项未完成。依据：[设计](../design/agent-supervisor-exit-observation-loop78-2026-11-21.md)、[机器结果](evidence/architecture-loop78/result.json)、[62项证据SHA](evidence/architecture-loop78/sha256-index.json)。

## 实际变更与边界

仅发布 `scripts/public_server.py`，应用退出后保存固定字段 `last_app_exit` 并向监督器日志输出JSON事件。记录包含run、PID、启动序号、UTC、startup/runtime阶段、原始退出码及Windows32位十六进制。已退出与仍活着但启动未就绪分开；后者在受管停止前记录null退出码和停止请求，不能把受管终止误称崩溃。每失败子进程一次，第四次失败先留证再封顶；正常STOP不生成故障事件，stdout的OSError不影响既有恢复。原重启上限、120秒启动等待、隧道退避及所有权检查保持。

旧控制器SHA：`f12a548204fc77def0eaabd6dc01fb1215e62324cee30bba6450418dab5f7cc0`。新SHA：`d7f20877e3986e3a677d3ba33f7b8f0b8a67169d71c57184fe13f7a05c68aa57`。

产品仍为 `20261120-222250-7dff60`；830项全部逐文件核验，manifest SHA `4319a6cbb07674b3f6f3c352645058bbb116685d0a703fe72da96e6be7401d12` 不变。`.env.prod`、release指针、network.json、cloudflared-config.yml四项SHA不变。未将其他dirty源码、CI、画像、路线或LLM工作打包；未执行业务库迁移或数据修补。

## 验收与失败留痕

| 验证 | 结果 | 可支持的结论 |
|---|---|---|
| 新增退出观测25项对旧源 | 23失败、2正常STOP通过 | 旧源缺失观测的真实行为反例 |
| 新25项＋当前已部署行为4组69项 | **94通过，0失败/跳过** | 正常、边界、异常及既有控制行为合同通过 |
| 6旧组与新组完整对照172项 | 旧源90过/82失败；新源113过/59失败 | 修复23项；其余59失败节点完全相同 |
| 单文件维护/回退工具 | **11通过** | 成功、安装失败、启动后/前状态缺失、外来run、停止失败、未知源漂移与身份/预算漂移 |
| 发布前后本机与官网ready/health | **8项HTTP200且语义正常** | 验收时点服务可访问及健康 |

完整对照中59失败属于第52/54轮**尚未上线的隔离候选**（未知状态强守卫/严格预算合同），实际控制器没有对应接口。4组已部署69项与两组未部署78项明确分开；后两组19过/59失败在旧、新源一致。没有改旧断言、跳过失败、补装历史候选或称172项全过。全部6组原测试SHA保持。历史缺口需另行限定评审与发布。

新增测试覆盖0/非0、Windows有符号/无符号码、非Windows表示、启动早退、120秒未就绪、恢复后留证、4次失败无第五次启动、事件字段白名单、正常停止、日志写失败、端口归属冲突、停止失败。全程fake子进程、合成时钟和隔离文件；边界报告数据库、网络和真实子进程尝试均0。启动一直未就绪时，旧控制器尚未写restarts字段；本轮用4次实际spawn及封顶错误验证上限，没有扩展计数持久化行为。

首轮新增夹具漏写合成隧道配置，旧源24失败/1过，候选连同6旧组76失败/96过；修正夹具后才进行上述正式门禁。初版完整节点比较误将JUnit的before/candidate目录前缀当不同测试，prepare在任何受管操作前拒绝；仅规范化这两个已知目录前缀，保留模块/用例身份后复核成功。两次问题和原日志保留。首次证据导出将历史夹具换行转换为CRLF，SHA校验阻止归档；改为原字节编码重建并核对旧SHA后，62项归档全部核验通过。这些是验收工具问题，不当作产品故障或修复收益。

## 可复核命令与发布

本轮工具在 `.dev-run/architecture-loop78/`；证据中保留脚本、旧/新控制器、测试副本、JUnit、边界报告与发布回执。主要命令：

```powershell
& .\.venv\Scripts\python.exe -B -X utf8 .dev-run\architecture-loop78\run.py before2
& .\.venv\Scripts\python.exe -B -X utf8 .dev-run\architecture-loop78\run.py final2
& .\.venv\Scripts\python.exe -B -X utf8 .dev-run\architecture-loop78\run.py before-all
& .\.venv\Scripts\python.exe -B -X utf8 .dev-run\architecture-loop78\run.py final-all
& .\.venv\Scripts\python.exe -B -X utf8 -m pytest .dev-run/architecture-loop78/test_maintenance.py .dev-run/architecture-loop78/test_stop_snapshot.py -q -p no:cacheprovider -c .dev-run/architecture-loop78/pytest.ini --confcutdir=.dev-run/architecture-loop78 --basetemp=.dev-run/architecture-loop78/maintenance2-pytest --junitxml=.dev-run/architecture-loop78/maintenance2.xml
& .\.venv\Scripts\python.exe -B -X utf8 .dev-run\architecture-loop78\seal.py
& .\.venv\Scripts\python.exe -B -X utf8 .dev-run\architecture-loop78\maintain.py prepare
& .\.venv\Scripts\python.exe -B -X utf8 .dev-run\architecture-loop78\probe_curl.py
& .\.venv\Scripts\python.exe -B -X utf8 .dev-run\architecture-loop78\maintain.py apply
& .\.venv\Scripts\python.exe -B -X utf8 .dev-run\architecture-loop78\probe_curl.py
& .\.venv\Scripts\python.exe -B -X utf8 .dev-run\architecture-loop78\finalize.py
```

新心跳到达时继续同一第78轮，没有启动重叠维护。沿用既有修复上线授权，经正常自动审批执行真实健康检查及维护。23:49发布前4项通过；**23:50受管维护一次**，停止原有run `d6bd7f276d5f4d22904289e4a5a169c3`，确认旧三进程退出且端口空闲，17库私有备份quick_check通过，再原子替换控制器并启动。数据库备份位于 `data-prod/.maintenance-backups/architecture-loop78-20261121`，不归档其内容；源码回退备份及SHA留在publication。

新run `9a3e1f62f31f4efc9b8858500b554ef7`，supervisor27268/app23360/tunnel31604，server/tunnel重启计数0/0；新监督器从实际控制器路径启动，因此不是仅修改文件而未加载。候选启动1次、实际回退0次；工具预留失败最多1次备份回退启动，没有改计数绕过门禁。23:51发布后4项通过，23:53归档时身份与状态仍一致。固定greenagent.top、8001、data-prod与同名隧道保持。

## 限制与下一步

没有在生产故意终止应用以制造观测。运行期的非零码也不能单独证明崩溃（受管app重载同样可能使其退出）；新记录可帮助定位后续事件，**不能追溯补造第77轮停服退出码或根因**。监督器与应用同时消失仍可能漏记。新增真实模型/地图请求及预算0，未用自然人材料评估行为收益。

A11本切片完成；历史退出根因、52/54候选与当前控制器的依赖核对/限定上线、完整任务质量与恢复门禁，以及A01–A11其他未达条件继续。automation保持活动，不把94项通过或一次健康检查称完整架构或长期稳定性验收。
