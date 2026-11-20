# D2：五源能力报告已部署并核验

用户于2026-11-05（Asia/Shanghai）明确回复“同意现在执行 D2”；实际核验完成时间为 **2026-11-06 00:06:35 +08:00**。依据[具体设计](../design/agent-capability-d2-maintenance-2026-11-05.md)，操作区`.dev-run/capability-d2-20261105`，研究证据`evidence/capability-d2-20261105/`。

## 已发布行为与范围

仅5源：main初始化开始/成功/失败观察，限定system.py的ready范围/capabilities_url与GET `/api/agent/capabilities`，以及capabilities/startup_observations/capability_probe三个helper。system未带root的commands资源接线；第45轮两源预检工具和累计架构执行器未随发。原task_envelopes/Wiki/硬守卫/候选/分段地图/历史及HTML保持。

报告只观察现有初始化、固定四库schema和已加载规则，不经handler.agent/get_agent初始化模型、不读用户行或调用provider。`/api/ready`原ready真假/HTTP语义保持，并注明accounts_database_reachable；新端点继承no-store缓存头。能力未观察到就绪时仍false/unknown，不以HTTP200当聊天/出行已验收。

## 授权、候选与测试

原第44轮限定候选550通过、4旧跳过的XML/27模块源/五源SHA/公开Python与SQLite版本重新匹配；没有无变化重跑同554项，也不拿累计架构测试替代本批。D2用户批准文本及原范围已保存；最多一次受管监督器/同名隧道维护、必要时一次app回退加载，新增真实模型地图请求预算0，正常审批执行。

新增操作路径最初90项为89过1失败：新non-target漂移用例的package替身未带保护，暴露publish过于依赖隐式package保护。补显式停前/停后核对，原测试不放宽；90项通过。将测试/操作源SHA及XML加入发布前核对后再次90通过。增加系统TLS参数/证书失败拒绝两项后92通过；顺序批次/中途失败拒绝两项后最终 **94通过、0失败/跳过，5.64秒**。包括原受管控制器80项和14项新操作/传输合同；完整保留首次失败及各运输版本，不以演练代替实际运行证据。

## 公网预检失败与处理

首Python预检本机4项及公网首页/health通过，ready两次TLS EOF；一次同配置完整重试仍在公网health出现EOF。当时尚未停服或改文件。Windows系统curl一次诊断读ready为200，随后使用强制--disable禁用个人配置、默认Schannel证书验证、固定二进制SHA、同域名直连、仅https的受控验证；逐个独立进程的前三公网项通过，最后旧能力端点两次curl35。原失败日志/状态保留，不写成服务器HTTP失败，也不能据此确诊TLS根因。

最终将四公网GET置于同一系统客户端进程顺序--next，允许原生连接/TLS会话复用；未测量实际复用次数，不冒称已经定位原因。--fail-early与逐项状态/字节/JSON保持严格拒绝；中途失败的已完成状态保留。无insecure/no-revoke/自定义证书/解析/代理/重定向或全局网络改动。响应体/头在操作区随机临时文件处理后逐个清理，原始health/头不归档。此模式完整预检8项通过，之后才开始维护；不是先停服再猜网络。

## 受管维护与实际结果

维护前run `d61d1ded6c164f6b99a74222da7cb4be`，监督器/应用/隧道 24464/30368/19096，计数server/tunnel 2/3；保留旧运行记录。先核两个旧源、三个不存在状态、旧manifest、662非目标（路径散列/内容SHA）及5受保护配置，独立备份和staged均核SHA。原始manifest仅本机操作区，未复制生产.env或用户产物。

正常审批后原control.stop **1次**，确认stopped、无cleanup_errors、三旧身份退出及8001空闲，再原子替换5源/manifest。原control.start **1次**创建新维护周期，未调用prepare、未手改state/计数，原控制器内部身份/监听归属保护保持，旧额外监听族审查没有重试。新周期有界就绪与全量状态留痕通过。

新run `1ddea3b8913b4cad836b9a9df82df398`，监督器/应用/隧道 **14656/46604/38780**，自然初始计数 **server0/tunnel0**。固定greenagent.top、release 20261013-002655-93aa2b、data-prod、8001、命名隧道及全部网络配置保持。

维护后本机/公网首页、health、ready、能力报告 **8项全200**，首页严格全文匹配（仍只允许已知单CF标签归一，本次公网无额外标签也匹配）；health ok、ready true且范围/URL正确，新报告字段/缓存头合法。观察到generation0、agent/retrieval/travel_tools unknown，四库schema ready，已加载energy_rules ready；三个领域ready=false/reason=agent_unknown，如实保留。没有发chat/KB请求预热或新真实模型地图测试，不能把unknown说成产品故障或已经通过真实服务验收。

目标5源/manifest及全部662非目标、5保护配置均通过最终SHA核对。D1 router09c2d65a…和连接HTML0fc82ca5…保持，root71已有产品源及第45轮两新源保持原SHA。**本次已部署并核验；回退加载0次**。备份仍可按本次精确范围恢复，旧3个不存在状态清楚；不删除数据、不将后续未知漂移盲覆盖。

## 状态与未完成

D2已批准且已执行成功，不再当待答或因旧run额度重复询问。第44轮失败/恢复证据完整保留，不重写成成功；本次属于新的已授权维护。当前观察不等于未来可用性承诺，公网握手问题根因未确诊。

A11能力观察切片有实现、验证和部署证据；完整任务级质量、真实provider新预算、环境/恢复/取消aware回退、独立标注/检索Jev先审、自然人实测与其余11项仍待。第45轮只读回退预检尚未接受管流程/未发布。automation继续ACTIVE，不关闭心跳或将11项标完成。

成功预检基线保存在maintenance-record.baseline；http-attempts记录最后发布后核验，早期失败原始记录另存，未伪造丢失的独立成功预检请求时间。各版本操作源/测试XML、公开DTO/状态、备份SHA与逐文件证据SHA归档，不含原始生产manifest、DB、.env、日志正文或用户路径。

|目标|部署SHA256|
|---|---|
|src/main.py|1b8e04be80b7b1393635e9865512aaf345934b5e382a40fb67c15a8a88c6acc1|
|src/server/routers/system.py|4400cdf4b67caaf62e7d733156e46aea44ea14b48807353358ac5c96e4cc1399|
|src/server/capabilities.py|d621c6668dadbf365f9600fa477cbc8916702edacf4c12e0129846fc1ecfe0d3|
|src/server/startup_observations.py|973cc7a75b418b385be38e291e7f72a5e1ea4598efe7116ae2ba530217451c70|
|src/server/capability_probe.py|88ab2b65ed35adf20da7ebbb568977b54f1da7922202141b4e8cb75ab8367bcd|

部署manifest SHA256：ea0df1743788ca5ea36117eb1e6d734a348f2c98569b22fb5e60ec15a28e415d。
