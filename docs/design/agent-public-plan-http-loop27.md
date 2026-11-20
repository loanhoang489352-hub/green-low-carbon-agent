# final公共行程快照与版本比较的鉴权只读接口

日期：2026-11-02，Asia/Shanghai。依据[loop25](agent-public-plan-snapshot-loop25.md)、[loop26](agent-public-plan-comparison-loop26.md)、[11项台账](../operations/agent-architecture-loop-progress-2026-10-31.md)。设计先于操作，推进A03/A09显式历史版本审阅入口；不自动恢复，不将状态提交当回复交付。

## 当前缺口与范围

已有owned Run final快照及同一只读事务比较，但仅Python调用，没有登录用户可用HTTP端口。复用既有chat路由注册，不另造执行器或存储。新增server只读适配器，使用paths.DATA_DIR/dialogue_state.db，与现有DialogueStateStore默认路径一致。禁止访问handler.agent/main/get_agent/STM writer、外部服务、生产资料或模型/Jev/检索/预算修改，其他dirty保持。

## 接口及错误合同

- GET `/api/travel/public-plan?conversation_id=...&run_id=...`：成功200直接返回loop25规范快照；无快照/旧schema/未知/foreign统一固定404，不指出存在的侧。
- GET `/api/travel/public-plan-comparison?conversation_id=...&left_run_id=...&right_run_id=...`：成功200直接返回loop26比较。已owned但无final仍是200/missing_final_snapshot（不是state无提交），异task保持different_tasks不排列内容。任一未知/foreign统一固定404。
- 两条精确路径、仅GET，注册auth_required=True；函数自身也要求current_user有效字符串user_id，未登录401，先于参数/路径/数据库读取。身份只取会话token，不允许query user_id替代，也不允许DB路径/limit/自动续跑等附加键。保留既有鉴权开关与公共gateway机制，不为新GET调用LLM key门禁。
- query严格只含接口定义的键且各出现一次、非空；原query≤1024字符、parse_qs严格UTF-8/字段数/等号解析，重复/空/未知/坏编码/多余项固定400。cid沿用历史格式[A-Za-z0-9_.:-]{1,128}，run沿用既有[A-Za-z0-9_-]{1,80}。全部验证在打开DB之前；不截断输入猜身份。
- 无数据库不创建目录/文件；冷读取RunJournal仅需path轻对象，不构造DialogueStateStore，不调用schema/owner归档。复用底层mode=ro/query_only、原完整性/字节限制和同事务所有权。损坏/不可读/超载荷固定503，不泄路径/SQL/异常原文；不把错误变空计划。
- 返回scope/来源时间/几何/coverage/引用与state_committed/response_delivery=unknown原样，不附原state、私密输入、画像/Wiki、owner_epoch/claim_token或新鲜性/质量结论；不把GET当恢复或写回。既有全局限流、no-store及错误响应机制保持。没有新增用户UI/自动轮询或未批准排序。

只读范围指任务/Run/快照及观测库。原_dispatch真实鉴权仍可更新独立accounts库的session last_active，并保留未授权请求审计；不声称整个HTTP请求全库零写、不关闭安全审计或会话维护。读取错误使用固定“无法读取”文案，不透传RunJournalUnavailable原来的保存/发布文案。

## 验证、发布及回退

冻结chat.py及SHA，修前两条真实registered route缺失失败保留。验证正常生成/日改后读取与直接Python结果相同、foreign/unknown/legacy/缺final、严参数及登录优先、坏hash/SQL超载荷/固定错误、只读无DDL/no-agent/cold subprocess，以及真实隔离HTTP经原_dispatch鉴权/GET/POST/404/503/no-store流程。合成账户/DB/temp，正常批准本地HTTP与子进程；0新增真实模型/地图服务请求，不复用旧4次额度。相关和actual-release限定候选/foundation/独立窄审/SHA/diff/真实失败归档，pytest不是用户收益。

本轮不部署/迁移生产/重启，不修改greenagent.top/data-prod/8001/命名隧道/网络及受管限制。回退仅撤新适配器及chat新增路由接线，保留Run/快照/用户数据，不整包覆盖其他dirty。结束前operations、PROJECT_MEMORY及逐项台账区分实现/验证/部署。完整产物/统一各视图、交付/有界继续/有效期/保留/跨库与其他领域/门禁/限定发布、先审/实测仍待，11项未完成、心跳ACTIVE。
