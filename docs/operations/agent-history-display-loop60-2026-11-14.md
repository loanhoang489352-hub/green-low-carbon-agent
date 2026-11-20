# 第60轮：完整历史只读展示已上线

2026-11-14。设计见[完整历史展示](../design/agent-history-display-loop60-2026-11-14.md)。承接59轮保留原文后，完成三个HTTP历史入口从热缓存/agent切到owner限定的持久只读查询。

## 实际范围与问题

实际release为新run218fd481e52245fc8f64731e8569bc20。只移植chat.py的conversations_list/conversation_history、profile.py的conversation_get三个嵌套函数；新增server/conversation_archive.py及严格public_plan_reference DTO，并加入惰性agent公共导出，共五源+manifest。没有复制root含完整Run的chat/profile整文件。其余229Python源及670发布/配置非目标保持当前实际字节，59轮存储/地图/健康/executor全部保留。

旧GET在内存context缺失/异常时不能作为持久owner检查；新查询在SQL中同时约束conversation_id和user_id，missing/foreign一致404，缺身份401、坏路径400、不可用库固定503。只读URI/query_only/事务，不初始化agent/模型/写者，不刷新历史时间。16MiB字节门禁在SQL取正文前检查；仅输出正文/时间和允许的intent/presentation/严格引用DTO，过滤command_result、claim token、context_pack、私有路径与任意元数据。列表首句预览与原文归档一致，前端原遍历无需改动。

首候选116通过/1失败/2取消选择，独立冷进程精确发现agent/__init__.py会因导入agent.trace加载core/LangGraph。先补设计再移植既有惰性导出，另加冷进程公共名称/缓存/dir/未知属性兼容测试，不取消失败用例。最终118通过/2明确root-only命令回执取消选择，0失败/错误；376次合成SQLite连接、3冷进程、外网0/生产库越界0。第59轮原显示用例本轮通过。Python3.14相关导入告警如实保留。

## 发布与回退

安全降级包保持归档writer和新惰性导出，将三个历史入口固定503，避免回退旧fail-open读取；三接口及公共导出共4项隔离验证通过。已创建五源候选/回退SHA、manifest、原文件备份和670非目标保护，执行前核118/4 XML、原run/三身份/计数0与本机就绪。

正常自动审批通过后，仅一次受管restart_app，应用33028→21792，监督器27872/隧道33244/原run/域名/8001/data-prod及网络保持；应用自动重载计数1、回退0。没有生产账号/合成对话写入、schema迁移、真实模型或SDK验收请求。私有资料未写研究文件。

北京时间20:37本机和官网ready/health/map-config六项全200，ready=true/health ok/interactive=true；官网约2.05/1.29/3.40秒。额外无登录历史GET列表/GET单会话/POST历史均401，不创建测试账号或发送真实用户材料。670非目标SHA保持。授权本人长历史、冷进程/跨账号/坏库等在候选隔离数据库验证，未冒称线上真实账号行为实测。

## 证据与后续

源绑定、首失败/最终XML与日志、审计、五源差异、降级包和发布/鉴权探测在 `.dev-run/architecture-loop60`；普通脱敏证据索引见同名evidence目录。新根目录测试仅test_agent_lazy_exports_loop60.py和test_history_failclosed_fallback_loop60.py，未覆盖其他dirty实现。

本轮完成历史完整读取/owner隔离/公开DTO及冷读切片，不代表任意事实语义召回或最终模型采用率，也不代表完整Run恢复上线。下一项为六个Run/command协议模块及其限定依赖候选，跨库完成协调、统一预算/取消及A01–A11其他验收继续，未关闭自动心跳。
