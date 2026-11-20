# 第44轮：能力就绪报告最小发布闭包

2026-11-05，Asia/Shanghai。承接[第43轮](../operations/agent-itinerary-time-bound-loop43.md)的下一步，属于A11的可独立发布切片，不发布累计71源或其数据库迁移。开始已读四份指定记录，第43轮最终验收已结束。

## 依据、目标与范围

实际release仍为20261013-002655-93aa2b，data-prod/8001及greenagent.top命名隧道保持。只读状态文件记录run d61d1ded6c164f6b99a74222da7cb4be、server/tunnel重启0/0；这是状态文件观察，发布前仍须由现有受管机制重新核对身份和预算，不把历史0/0当未来授权。

候选精确5源：src/main.py、src/server/routers/system.py，以及新增server/capabilities.py、startup_observations.py、capability_probe.py。main只加初始化开始/成功/失败观察，保原锁与原异常；system只加ready范围说明、capabilities_url和GET /api/agent/capabilities。**不复制root system里尚未发布的chat-commands.js资源接线**。其余release源码/资源按指纹保持，工作区其他dirty不动。

报告只观察现有初始化、固定SQLite schema和已加载家庭规则；mode=ro+query_only，只PRAGMA结构元数据，不读用户行，不建库/迁移/初始化agent或调用付费模型/地图。未知/starting/失败不当ready；travel_tools没有外部观测仍unknown。process/数据库可达、agent初始化、领域能力及真实服务验收区分。原/api/ready的判定与HTTP状态不变，原连接HTML/地图/Wiki/硬守卫/候选确认/历史均不改变。继承原send_json的no-store响应头。

## 准备、验证和研究留痕

先从实际release构建隔离候选，仅加5源及必要测试/脚本；所有data/reports/logs子目录、数据库、.env和用户产物均不进入候选或研究证据。实际release中的历史src/data产物不复制；保护指纹需要时只保存路径散列/内容散列，不保存其原文或用户路径。生产.env只在本地散列核对，不解析、展示正文或归档文件。

复用已有能力合同与实际get_agent函数体测试，新增真实localhost HTTP缓存/状态变化/未初始化/隐私测试；所有数据库/账号合成，阻断非localhost网络，构造器/模型/provider受控。带原健康、受管app重启和此前定向旅行/上下文回归，按该限定候选验收；不把未发布功能的累计pytest当本批结果，不改旧断言。保留失败、精确命令/XML、目标SHA、受控runtime/测试源、限定AST差异及非目标SHA。

不发任何新的真实模型/地图请求，旧4次额度不复用；检索/Jev模型/阈值/排序和20题先审不变。新接口只返回预定状态、固定原因和schema检查，不保存私密异常/用户名/原始对话/定位，不以metadata报告声称真实provider或任务质量已验收。

## 受管发布与回退合同

用户已有本会话修复/限定发布授权；具体结果先准备可复核，按正常自动审批执行。只用scripts/public_server.py既有restart_app，保持同一supervisor/tunnel/run/URL及其原安全检查，不改控制器、不调用prepare/start/stop整包或清零计数，不执行旧D1额外监听进程族检查脚本。现有restart_app内部必需身份/监听归属检查继续生效。发布前必须剩余至少两次app加载额度，预算最多一次发布加载+一次必要回退加载；身份、计数、基线或审批改变则停止依赖步骤，明确记录原因，不绕过。

准备5目标的精确旧SHA/不存在状态、manifest备份与新manifest；同目录临时文件替换源/manifest。发布前再核对全部非目标/受保护配置及唯一实际release指向。只重载应用，进行中请求可能需重试；监督器/命名隧道不重启。发布后核对新的app身份、原supervisor/tunnel/run和计数、本机/公网ready/health/能力报告/首页公开字节（沿用严格既有CF标签归一）及非目标/目标SHA。

能力报告预期可能agent unknown、travel_tools unknown，不强制通过聊天或知识请求来预热。HTTP200仅表示报告可读，内含false必须保留；不把自然发生的首次agent初始化冒成主动实测。验证失败时最多一次回退：只恢复两旧源/旧manifest，三个新文件在本次SHA完全匹配且路径确在指定release内时可精确移除，再由同一restart_app加载；不删数据。第三方改动或身份不明时不盲覆盖/杀进程，停止并记录。

最终operations、PROJECT_MEMORY与A11台账分别记录已设计/已实现/已验证/已部署及实际次数。无论此切片是否发布，独立任务质量、真实provider新预算、完整环境/恢复/取消回退、A01–A10和A11剩余验收继续，11项与automation保持ACTIVE。

## 首次扩大回归后的验证修订

27模块554项首轮548过、2失败、4旧跳过。两处为旧测试仍假设默认缺消息报错英文、prepare后的data-prod必须完全空；当前实际release活动入口固定中文，既有控制器已经将只读种子知识复制到data-prod/knowledge_base。无本次5源改动的隔离release基线已重现两项。进一步读活动入口确认中文为固定字符串，显式en也不会改变该路径，因此只将测试收紧为精确中文消息，并精确检查唯一种子知识路径/内容、无账号DB/私密资产，不引入locale行为改变、不改控制器、不接受任意返回值。原日志/XML、旧测试SHA与基线结果保留，再跑完整同一集合。

首轮审计阻断8次非本机socket尝试，未放行任何外部连接；当时30秒栈位于RAG导入，但不能据此归因。补逐节点审计后，最终8次均来自旧test_real_amap_transit_route的getaddrinfo，均在DNS实际执行前拒绝，该用例是4项旧跳过之一；不当真实地图验收。测试环境增加HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE，只阻止测试第三方库联网，不改生产配置/模型。发布门禁核对8次恰为这个明确跳过节点/事件及零其他阻断，不接受任意外网尝试、不把阻断写成真实服务调用。原始记录保留；固定DTO验证不因未知状态更改产品报告。

## 本次发布失败后的边界与补救

实际publish和预定rollback各一次受管app加载已执行；两次restart_app返回后，紧随的status复核均触发就绪断言。原工具未保存每次失败快照，不能还原具体HTTP错误，也不能断言产品初始化失败。已恢复两旧源/旧manifest并移除三个本次新文件，后续只读检查确认旧版本机/公网首页、health、ready正常，新接口404、非目标/配置保持。run/监督器/命名隧道身份保持，app累计2、tunnel累计2。本轮停止所有进一步重启。

先保存实际执行脚本/原演练/失败记录，再修发布校验器：对所有身份、run、模式、端口和计数先严格检查且不重试身份变化；仅身份都符合而local_ready为false时允许最多3次原status只读复核、间隔0.3秒，每次保存固定状态/耗时，不改原控制器2秒超时或生产网络配置。仍需最终真实ready=true；持续失败或身份变化立即终止，不延长app加载次数。增加瞬态两次false→true及复核期间身份变化、持续false三项合成演练，验证不多启动/不放宽身份。

这只是下一次操作的本地准备，不能重试本次publish或借此重置软件计数。新维护D2仍待用户具体批准：最多一次由现有受管机制停启监督器并重连同一命名隧道，让同一5源候选在新维护周期加载；保留data-prod/域名/8001/所有网络配置，失败最多一次按原SHA回退加载，不新增真实模型/地图载荷或预算。执行前重新核对候选、备份、全部SHA、身份及正常审批；不把此前D1的一次具体同意扩成新维护许可。11项与automation继续ACTIVE。

续接：用户已于2026-11-05明确回复“同意现在执行 D2”。此前待答为历史；执行以[D2具体维护设计](agent-capability-d2-maintenance-2026-11-05.md)为准，仅五源，不重试本轮旧publish入口、不覆盖失败证据。
