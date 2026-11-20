# REA实际分析与工具执行修复记录

日期：2026-11-14。设计见[REA对照与修复](../design/rea-tool-execution-review-2026-11-14.md)。接续主会话完成，三子任务usage limit失败仍保留在前序记录，不冒称子任务执行成功。

## 工具与样本

工具来源：https://github.com/morluto/rea ，固定官方npm `rea-agents@6.9.0`。隔离Node24.22.1，官方zip SHA256 d2046d28c2c3dcd211ac5145c0bf30e2047ef9dfb306693c8c6e2eccd8b95fa5。REA tgz按registry SHA512 integrity核验。首次两个单连接下载超时，续传后分段补齐并整包校验；重复长连接由本会话终止。没有更换系统Node或全局MCP配置，npm install禁用生命周期脚本及可选依赖。

参考公开包 `@mariozechner/pi-agent-core@0.73.1`，repository为 https://github.com/badlogic/pi-mono/tree/781152fc24841dc54b22284514604048ebe5e2c9/packages/agent ，gitHead取npm元数据，license字段MIT。npm发布包不含单独LICENSE文件，本轮没有把不存在的许可文件称作已读；包SHA512已按registry校验。没有执行参考agent，没有其LLM调用；分析对象是发布JS/声明/映射文件，不等于整个pi-mono仓库已审查。

实际命令（均使用隔离node.exe与REA脚本绝对路径）：`rea.mjs analyze-javascript-application <reference/package> --json`；同命令分析实际release index.html与travel-map.js隔离副本。首沙盒返回capability_unavailable，Windows原生自检拒绝访问C盘用户路径；保留partial_observation，不将其当成功。正常提权审批后同一命令退出0，未关闭原生自检。

| 对象 | 结果 | 边界 |
|---|---|---|
| pi-agent-core包 | 21 relevant files、10 parsed JS/声明文件、6537 AST节点、115 findings、0 parse failures；evidence_id ev_e11a88d9bcd8d9308415d6b5e089a9f8b6db2415c17a42812dde989ab3023822 | findings是静态观测，不是115个漏洞；application coverage partial，semantic coverage unknown。 |
| 实际发布前端副本 | 3 relevant files（含审查package元数据）、1 parsed JS、6674 AST节点、10 findings、0 parse failures；evidence_id ev_e9ab60231ba683d7f7f167b69649fd9f1bb67912dad78fb5c0f7180162176ea7 | index.html作为metadata未解析内联脚本；不是整站JS全覆盖，也没有Python语义图。 |

原始完整JSON `.dev-run/rea-reference-analysis.json`（失败）、`rea-reference-analysis-final.json`（成功）、`rea-our-web-analysis.json`；公开元数据/完整工具/样本及npm锁文件在同目录隔离子目录。脱敏研究摘要与原始文件SHA归档，原始工具输出不是自然人数据。

## 架构对照及实际修复

源码阅读补充REA静态图：参考agent-loop在单一LLM边界应用transformContext/convertToLlm，传递signal，区分steering与follow-up，显式输出错误/aborted终态。借鉴应是边界和事件合同，不应复制第二套执行器。参考包本身未证明长期持久记忆或百轮事实召回。

本项目已经有ContextPack和共同Run/预算，工作区历史归档/Run修复与实际release仍有差异，完整部署闭包继续待验。旧agent/tools/executor.py的异常语义则可独立修复：显式ToolResult失败却标SUCCESS；等待超时不停止线程，自动重试会重叠执行。该Python缺陷由人工代码检查及真实线程测试确认，不是REA自动检出的漏洞。

新修复尊重异步等待与同步调用的success状态；超时停止自动重试、尝试取消队列Future、记录真实attempts及outcome_unknown。已运行线程无法强行终止，outcome_unknown=true不能被上游当成确认取消/失败副作用；不改普通异常重试规则，不宣称完成全项目统一取消。

修前4项3失败1通过：实际观察超时工具执行3次；修后4项及旧相关55项共59通过；补同步失败用例后最终60通过、4个既有utcnow警告。XML保留red、final、final2。测试仅隔离工具与规则，无生产账号/对话/定位或外部模型/SDK。

限定发布前逐行diff仅三个方法，实际旧SHA 3600939e0e1359c0c30af62886625dd666e4bf11743efec7bf1a677b724ead5a，新SHA 2b8b9709c8172c44b93ebff0dc9bcd2fe8374af72f86eb3a22335f26e9fc2d5f。仅该文件+manifest，672其他文件/配置冻结通过；备份、候选、manifest及受管脚本在 `.dev-run/executor-release-20261114`、`.dev-run/deploy-executor-20261114.py`。应用38024→33344，原run/监督器37336/隧道21136保持。应用重载计数由1到2，保留第三次回退余量，不重置计数。未部署其他dirty架构。

北京时间20:10:21最终复核：本机ready/health/map-config全200；官网ready200/true约2.87秒、health200/ok约1.25秒、map-config200/interactive=true约2.69秒；672非目标SHA保持。此前19:53单次公网ready超时与后续恢复保留，不据最后成功断言网络间歇问题根治。当前动态SDK已开启，未新增第三次地图初始化或模型请求。

## 后续与论文边界

已完成：REA工具实际分析、有限静态对照、独立执行器缺陷复现/修复/验证/限定部署。仍待：内联前端完整图、Python执行链及所有入口一致性、完整11项依赖发布、百轮语义行为效果、网络间歇故障原因。不能把静态图、60项测试或真实合成地图验收换算成自然人减排效果。理论方案当前为详细设计，先验/阈值/排序及自然人试验继续遵守先审与研究流程。
