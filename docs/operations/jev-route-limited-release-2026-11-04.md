# 单源路线兼容补丁：已批准并受管上线

2026-11-04，Asia/Shanghai。用户问“部署是什么意思，为什么不部署”。[先行设计与具体维护范围](../design/jev-route-limited-release-2026-11-04.md)。

**最终状态：用户已明确批准D1，补丁于北京时间2026-11-04 21:16完成受管上线和核心核验；一次发布、回退0。额外监听进程族复核因审批用量限制未执行，详见末节。**

部署指把限定改动应用到正在服务greenagent.top的release并加载。已有七源出行定位/上下文修复及单HTML连接提示已上线；loop37/38累计66源架构候选未上线。当前程序的3次子进程故障保护不是用户只有三次部署授权，不能把软件限制或整批基础门禁未满足作为一直不拆包发布的笼统理由。下列候选准备/待批状态为历史；用户随后明确批准D1，最终发布结果见末节。

## 可发布范围与验收

唯一目标src/agent/routing/router.py：完整明确起终点、无注入分类器时恢复已有Jev expected端口与真实诊断；目的地单独给出仍确定性零Jev。生产已有active/hybrid开关不变，不切模型/参数/阈值/排序，不新增真实验收请求。

以实际release字节替换唯一直接路线代码块，保其他字节，反向替换完整等于原文件；Router.understand之外AST相同。候选所有其他公开源码/配置/KB字节与release一致，core保持生产原内联版本；没有RunContext/evaluation等未发布架构进入候选，没有生产数据库/schema迁移。

- 目标SHA：09c2d65ac5de78a18a6404e9201233aaa28f6fab84a73cb6dfa85c0c9e09e571。
- 原16模块390合同、既有Jev10合同与新8合同，共408项：**404通过4旧跳过，10次既有utcnow警告，25.76秒**。
- 初408项403过/1失败/4跳过，源于新断言遗漏既有latency_ms=0；保XML/测试源码，只补明确字段，产品SHA及旧断言保持。最终完整重验通过，未掩盖失败。
- 全部模型/Jev/地图是合成受控transport，测试账号/数据库隔离，真实模型/地图新请求0，旧4次额度未复用。没有生产合成聊天。

## 备份与准备阶段状态（历史）

`.dev-run/jev-route-release-20261104/release-backup`已备份唯一目标及manifest，`release-review.json`冻结663非目标与.env.prod/release/network/命名配置/受管脚本SHA。没有拷贝.env或生产用户资料到证据。测试源、XML、候选、原源及受保护SHA均核对。

只读预检：app28480、监督器13132、隧道37180归属/存活均匹配，当前running，本机ready=true，公网ready首次HTTP200/true；server计数3、tunnel25。当前网站行为未改。不是已部署或已批准维护。

## 待用户决定D1（准备阶段历史，随后已获批）

一个有记录的受管维护窗口，仅发布上述单源。使用现有stop/start明确开启新监督周期，保留旧run/身份/计数3和25审计，不手改计数、不调用prepare整包发布、不改网络或密钥。监督进程及原命名隧道连接会重建，站点可能短暂中断，内存中的进行中请求可能需重试；已保存数据保留。域名greenagent.top、data-prod、8001、隧道名称/配置、DNS/网络及.env不变。

窗口上限为一次发布周期；若就绪/目标与非目标SHA核验失败，允许最多一次恢复本次单源/manifest备份的受管回退周期，不无限重试。操作前重新核对源、配置、实际归属与prepared release；停止未完成不启动重叠实例，不杀未归属进程。获明确同意后按正常工具审查执行并复核本机/公网，不新增付费模型验收。

之所以需要这次具体确认：当前restart-app及运行中的监督器均有3次硬上限；已有发布设计第6条的stop/start恢复路径只适用于监督器不存活，当前监督器健康。D1会有计划维护及隧道重连影响，超出此前“仅应用重载保原隧道进程”的执行路径。没有自动审批拒绝，不能把它表述为系统自动审核禁止部署，也不是AGENTS.md要求每次发布都问一次。

准备阶段的提问当时只触发解释与准备，**当时D1尚未批准/未执行**。该待答状态随后由用户明确同意及末节发布记录取代；11项不因此完成，automation保持ACTIVE。

候选与验收材料：[源SHA](evidence/jev-route-release-20261104/candidate-sources.json)、[限定diff](evidence/jev-route-release-20261104/candidate.diff)、[408项](evidence/jev-route-release-20261104/candidate-tests.xml)、[备份与待批范围](evidence/jev-route-release-20261104/release-review.json)、[只读预检](evidence/jev-route-release-20261104/pre-maintenance-readonly.json)。

## D1明确获批，执行中（2026-11-04 13:05 UTC）

用户已对原D1问题明确回复“同意现在执行 D1”。此前待批记录保留为历史；现在按同一单源候选、一次发布/最多一次必要回退的受管窗口执行，不追加真实模型/地图预算、不整包发布。

重新读取状态发现命名隧道已由既有watchdog自然恢复至PID29972/计数26；原监督run及app28480记录保持。不是本次已执行重启，也不沿用陈旧隧道身份。先重新校验候选/备份/663非目标及配置SHA、当前真实进程归属及就绪，再决定是否开始停止。最终发布结果待操作完成后追加，不提前宣称上线。

## D1最终结果：已上线（北京时间2026-11-04 21:16）

用户明确批准后，重新验证候选、408项XML与18份测试源码SHA、唯一目标/备份/manifest、663非目标及5项受保护配置。维护前本机/公网ready均200/true，实际归属匹配；旧隧道26次是既有watchdog此前自然恢复，不是本次维护动作。

按原受管stop确认旧监督器/应用/隧道退出、8001空闲，原子替换唯一router.py及manifest，禁止prepare回退路径后用原prepared release start。一次发布周期，回退0次；旧run `2220e2d1532046dd9b6374bb3c641ec6` 的3/26完整保留，新run `d61d1ded6c164f6b99a74222da7cb4be` 有自己的0/0故障保护记录，**没有手改旧计数**。新监督器/应用/隧道PID分别为24464/36612/42160，既有控制器身份核验通过。

13:16 UTC/北京时间21:16核验：本机与固定公网 `/api/ready`、`/api/health` 四项均首个请求200，ready=true/ok=true。目标SHA仍09c2d65ac5de78a18a6404e9201233aaa28f6fab84a73cb6dfa85c0c9e09e571；manifest SHA为94e2e945390b8c34991f0481d0d4a22dcb7110da962c827361627a2f69af1ebf。663非目标与.env.prod/release/network/命名配置/控制脚本SHA保持，域名greenagent.top、data-prod、8001、隧道名称/网络与持久数据保持。操作开始至最终指纹/健康核验54.8秒；这不是连续断网时长实测。

仅发布该兼容补丁，未发布loop40的68源架构、41轮设计或新schema。沿用已验证404通过4旧跳过的同一候选，无额外真实模型/地图测试请求、生产合成账号/聊天、生产资料外发或数据迁移。没有声称真实模型质量、最新政策事实或动态地图SDK已完成验收。

发布核心核验完成后，额外计划的“8001监听进程族”只读复核未执行：自动审批审查因用量限制无法完成，未判定操作不安全。该动作没有执行，也未改用普通权限绕过；不影响此前已完成的受管身份、四项HTTP与目标/非目标指纹核验。该额外项如有需要待审批服务恢复后按正常流程补做，不将它写成通过。

[维护审计](evidence/jev-route-maintenance-20261104/maintenance-record.json)、[审批限制](evidence/jev-route-maintenance-20261104/maintenance-review-limit.json)、[完整SHA清单](evidence/jev-route-maintenance-20261104/evidence-sha256.json)。原待批材料保持历史不回写；维护脚本、三阶段日志、实际发布源/manifest及备份将按清单归档。11项未全部完成，automation ACTIVE。下一轮以本次实际release与新run为基线继续；第41轮仍仅设计和两个真实修前失败，源码暂存待实现。
