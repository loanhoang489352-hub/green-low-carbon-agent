# 第82轮发布与回退记录（2026-12-15）

状态：设计、实现、隔离验证完成；限定发布尝试失败，已恢复旧源并受管回退。第82轮未部署。完整11项未完成。

## 验证

以 release 20261213-104055-8aed00 的904项清单为基线，候选仅 commands.py 与 short_term.py。首次403项中398通过、5失败；旧版同样5失败，原因是旧测试把候选待确认终态固定为 done。按设计修订两个测试模块的五处终态断言，保留待确认语义；其中一处命令回执也须与Run一致。复测402通过、1失败后修正该处，最终403通过、2个已有警告；隔离审计未发现外部数据库或网络访问。发布工具首次6失败，修正模拟状态/库存后21项通过。测试文件未进入线上源清单。

## 发布失败与回退

首次尝试发现数据库库存19而非预设17，在备份、源码替换及加载前停止。与第80轮备份比对，新增 agent_caretaker.db、agent_experience.db；冻结19库精确名单，重新演练21项通过。第二次完成19库私有备份及各库 quick_check，复制两源和清单。受管 restart-app 在停止后读取状态时遇 PUBLIC_STATE_UNAVAILABLE，监督器自行拉起应用；工具恢复原源与清单。为确定运行进程加载旧源，使用预留一次受管应用加载完成回退。回退后原源与清单 SHA 核对通过，应用计数由0到2/3；监督器、同名隧道及隧道计数保持，网络配置、域名、端口与 data-prod 未改。

本机 health/ready 均200。公开域名首页、health、ready 的 Python HTTP 探针均403，health 响应含 Cloudflare 1010；未证明浏览器访问状态，也未确定状态读取异常的根因。不得将官网探针记为200。当前只余一次应用加载，无法同时预留发布和回退，本轮不再发布。下一轮先独立完善状态读取瞬时异常的受管处理和故障演练；如需重置监督器预算，须准备具体维护方案并取得正常授权。没有新增模型或地图请求。

## 证据

候选、原始失败、最终报告、发布尝试及回退收据保存在 .dev-run/architecture-loop82-release-1215/。私有库备份位于 data-prod/.maintenance-backups，未外发。关键报告：candidate-verified.xml、candidate-verified-boundary.json、publisher-retry.xml、publication-retry/result.json、publication-retry/rollback-result.json。源候选SHA见设计及隔离报告。此前的失败记录保留。
