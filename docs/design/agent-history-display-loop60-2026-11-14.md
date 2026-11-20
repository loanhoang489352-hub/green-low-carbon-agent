# 第60轮：完整历史的账号只读展示

2026-11-14，承接第59轮已上线归档。实际release的HTTP历史接口仍依赖agent/热窗口；GET入口在context不存在或查错时放行，不能作为持久owner检查。修复限定三处嵌套路由函数：GET列表、POST历史、GET单会话；改为已实现的server.conversation_archive只读SQLite owner联合查询。新增该纯读模块及严格public_plan_reference DTO依赖（仅验证引用形状，不加载Run或声称快照存在），其余路由/鉴权/领域计算不改。

以当前release重建候选，新增模块来自既有逐项验证实现；三路由用AST移植，不复制root含Run的整份chat.py。独立冷进程禁止导入agent/LLM/RAG；同一missing/foreign结果、异常固定503、16MiB读取前门禁、readonly事务/WAL、DTO只保正文/时间/白名单presentation、列表及首句预览均复测。HTTP输出不带command_result、claim token、context_pack、私有报告路径或任意元数据。前端现有history遍历不截断，不新增地图SDK/模型请求。

回归含第59轮完整归档和TTL，两个root-only命令回执仍取消选择，但本轮原完整显示用例应通过。保持数据只读，无生产合成账号/数据库写入。本地回退为恢复旧三函数/去新增读取模块；数据仍由第59轮新writer保留，不能回退成截断writer。若旧GET owner逻辑存在越权风险，不将其作为常规安全回退入口：回退时应仅关闭历史GET/POST展示（固定503），保留聊天/存储和受管健康，不退回已知fail-open读取。

发布前准备限定候选、四源SHA及manifest（两路由+两纯模块）、私有备份、671等实际非目标清单；当前第59轮新run重载0，可在现有预算内发布一次并预留一次回退加载。走既有restart_app，不需监督器维护，不重置计数。当前归属及原域名/data-prod/8001/隧道/网络配置保持。首发后核验本机/官网健康、map-config和未登录history鉴权拒绝；不发送生产用户材料或真实模型/SDK。完整Run协议和其他11项仍待。

依赖闭包修订：首次116通过/1真实冷进程失败，定位实际release agent/__init__.py导入agent.trace时会立即加载core和LangGraph。新增第五目标为既有惰性公共导出实现，保留GreenAgent/LangGraphAgent公共名称及按需导入/缓存，普通领域模块导入不加载模型；未知名字抛AttributeError。先新增独立冷进程兼容验证再重跑原断言，不取消冷加载用例。其余文件不增加，首失败记录保留。
