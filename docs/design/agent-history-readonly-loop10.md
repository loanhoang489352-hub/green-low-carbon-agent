# A11/A03第十单元：历史归档只读恢复

2026-11-01。承接loop9已归档的两项真实缺口：命令GET无需agent，但显式历史仍读取handler.agent；历史接口直接返回STM metadata，新命令内部marker/result亦可能随之返回。调查仅读代码，未读取生产消息。先补此恢复链路，再任务门禁/剩余领域，不启用Jev或检索新策略，不使用真实provider额度。

## 范围与接口

新增server.conversation_archive只读适配器，供本人GET `/api/conversation/{id}`、POST `/api/conversation/history`和GET `/api/conversations`共用。只依登录身份，用SQLite URI mode=ro/query_only、短读事务和同一SELECT JOIN的user_id谓词读取STM归档；不创建DB/表、不构建STM单例/ConversationStore、不导入main/core/LLM、无需个人key。保留其他聊天/重置/画像接口行为，不利用本单元扩大权限或读管理员接口。

无登录401，非法非字符串/超长/控制符/路径分隔符ID400；未知、缺owner及他人会话统一404，原失败开放路径取消。不再依内存store缺失时放行。缺DB列表为空/单会话404；存在而损坏/缺必要schema、JSON坏或读取失败固定503，不用空列表掩盖存储故障，不返回路径/异常。查询参数user_id无效，limit沿用30、1至100边界。

返回仍为history列表，只公开user/assistant正文和时间，不公开system/tool内部消息；metadata只白名单intent和已存v1 presentation，不传command_marker/result、token/epoch、原画像/定位/上下文/任意工具诊断。presentation经已有纯函数白名单投影再检查，保留旅行分段几何/家庭卡、未知字段/凭据URL清理和明确省略标记；旧纯文字消息仍读，不回填卡片或生成新解释。不重算碳、不访问因子/模型服务，不更新会话活跃时间或绑定归属。

资源边界：单归档payload按UTF-8存储bytes检查16MiB；超限单会话固定503、保留原数据，不默默截短路线。列表只取本人最多100条元数据，preview仅对未超限合法payload提取首条用户正文40字，坏/超限preview为空，非本人payload不参与读取。读期间删除/替换由SQLite快照一致性保证，不从内存兜底复活已删除消息。缺失owner的旧消息不猜测归属，继续等待明确迁移方案。

## 验收与候选

使用隔离正常STM schema与合成消息验证：重开/独立进程、writer提交后直接可见、删后不复活、外账号/owner缺失拒绝；两种history与列表真实路由、鉴权、非法ID及query处理；SQLite authorizer拒绝DDL/DML，缺文件不创建，损坏/坏JSON固定503。确认路由handler.agent属性若访问即失败，独立进程阻止main/core/LLM/嵌入导入仍能读取。旧文字、旅行/家庭v1卡、凭据URL/命令元数据/未知schema过滤和省略标记覆盖。

actual-release独立候选沿用loop9 26项，仅新增本模块和profile.py历史路由；profile.py对release的差异限定history方法，其他dirty画像工作不混入。跑新专项、既有列表/auth/history、相关累计回归与原Edge历史/恢复用例。首次失败/跳过保留，不按用例数量宣称任务推荐效果。loop9旧auth偶发超时仍无根因，不因本单元改后端就宣称修复。

本单元未授权外发生产资料，测试全部隔离；没有生产DB迁移/发布/重启。本地验收完成后归档SHA/命令/实际限制并更新memory/台账，再按阶段发布合同准备备份/回退。回退只读适配器及三处路由接线，无数据变更需逆迁移；不删除既有命令/Run/STM产物。A11任务质量门禁、其他领域以及生产发布仍待推进，loop保持ACTIVE。
