# HTTP先监听、模型后台预热修复

2026-11-15，[先行设计](../design/agent-http-before-warmup-2026-11-15.md)。实际main.py同步get_agent预热位于HTTPServer构造前，和监督器120秒就绪上限产生冷启动反复。提取日志只保留阶段标签和行号：路由注册→预热→创建实例→新process_start，另次加载完成后才bind，不复制原生产日志到研究证据。

已将get_agent预热移到HTTP绑定及退出处理注册后的daemon线程；旧AGENT_WARMUP禁用语义、get_agent锁/完整实例发布和就绪状态保留。失败仅记录异常类型、不泄漏异常私密文本，不自动重试或改变模型/网络/请求预算。慢模型不再阻止基础HTTP监听，不能据此宣称模型已ready。

9项新增（真实阻塞Event/关闭/异常/AST顺序/真实loopback HTTP与阻塞预热并行），连同现有启动元数据和B1实际静态路由共30项实际release候选通过。初次调错legacy专用夹具缺变量，51setup错误及50未配目标/SQL夹具错误留档；未将其当兼容通过。候选首缺eval_agent_stage.py导致2失败，补纯测试资源后30全过。1既有asyncio配置警告。

三目标main.py、server/agent_warmup.py、system.py限定发布；791非目标和5项配置保护SHA保持，17个生产DB仅私有备份quick_check通过，不迁移。正常审批下受管维护一次，新run9454885bb34146fab20c4219e644b372/app23580/server0/tunnel0，固定域名/data-prod/8001/命名隧道及网络保持。最终本机/官网18项符合预期，B1静态资源真实200且SHA匹配，匿名状态401。随后固定SDK中转后端三源受管reload约6秒成功，server1/tunnel0，提供了新启动路径的实际发布验证，但不将一次成功外推为长期可用性提升的统计结论。

阶段已设计/实现/验证/部署。完整11项、模型首次就绪等待/取消边界、领域质量和SDK真正道路恢复仍需各自验收，不关闭总循环。
