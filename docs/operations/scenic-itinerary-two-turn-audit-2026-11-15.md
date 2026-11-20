# 最近两轮景区一日游回复不达预期：实际诊断

2026-11-15。用户要求拉取最近两轮解释原因。[先行诊断与修复合同](../design/scenic-itinerary-two-turn-audit-2026-11-15.md)。本轮已完成只读调查和离线反例确认，未修改产品、生产数据、配置或部署。新模型、地图SDK、地点/路线HTTP请求均0。

## 两轮执行事实

同一本人会话，第一轮新建一日游，第二轮补充景区目的地。按北京时间记录分别为2026-11-15 23:35与23:36。仅通过此前已确认本人账号映射读取两条stream和当前任务，不查看其他用户。研究档案仅保留聚合字段，没有原始对话、私人地点、坐标、IP、账号/会话/任务标识或模型原始内容。

- 第一轮history_count=0，与start_new=true一致，不是丢失当前会话；第二轮history_count=2，已取回上一问一答。
- 第二轮Jev outcome=accepted、choice=travel_plan、applied=true；第一轮itinerary_request确定性分支跳过Jev。识别正确没有修复后续数据字段。
- task_version由1到2，duration_days=1保留，但目的地、城市、base_city仍空；明确补充没有进入执行槽位。
- 两轮proposal_format=invalid_structured、候选校验error、generation=rule；places_requested/verified、legs_requested/verified、http_calls全部0，非高德本次查询失败或额度耗尽。
- 两轮正文完全相同。第二轮reused_days=1，复用了空地点、空道路日记录。不能把复用计数当有效行程收益。
- 两轮均携带browser/approximate/gcj02定位元数据。当前入口仅把位置传给RouteOptions，景点行程分支提前进入ItineraryHandler，未接入起点至景区交通。不能归因于用户没有给定位，也不能把粗略定位冒充准确起点。

## 代码复现与范围

实际release导入的离线合成检查5项全部符合观察：景区型一日游destination丢失、显式景区补充为空patch、存量景区destination被缺失city覆盖、城市目的地正对照保留、任务city缺失时非空city候选被拒。前四个缺陷/边界检查与正对照用于确认现状，**不是修复后验收**。命令：`.venv/Scripts/python.exe .dev-run/scenic-two-turn-audit-20261115/audit.py`。首次只读调查stdout受Windows GBK字符编码失败，改PYTHONIOENCODING=utf-8后读取成功；无生产写入或新服务调用。

六个相关产品文件root和当前release SHA相同：request.py、state.py、handler.py、proposal.py、core.py、routing/router.py。因此不是“这些改动留在本地未发布”，而是当前已部署逻辑仍有缺口；上一专项报告v2/点到点组合通过不能推导景区多轮链路通过。

实际候选只记录统一invalid_model_output，未保留被拒内容/字段；本轮不能证明此次具体哪个字段被拒、是否实际发生过模型调用或provider错误。离线候选城市不匹配反例只证明可导致拒绝的路径，不冒认真实模型输出。现有trace“规则骨架、未由真实模型生成”不足以统计实际模型请求数。

## 需要修复的优先顺序

1. 目标地点与行政城市分开持久化，非城市景区目标及第二轮补充不得丢失。
2. 对当前目标做有来源的解析/消歧，目标改变使日程/地图/报告失效；阻止空失败记录当成功证据复用。
3. 将“目的地内游玩一天”和“从当前起点含往返一天”分开；依据定位质量先确认必要条件，不一律追问酒店。
4. 补模型校验固定字段级错误、澄清与降级策略；无地点查询时不得声称已查地图。
5. 景区新规划补齐已批准目的地Jev先审衔接，保留控制规则/模型阈值/排序；补城市与景区、两轮/多轮、定位/缓存、正常/边界/异常全链路回归。

这些修复当前状态为**已设计，未实现、未验证、未部署**。真实服务验收需新公共载荷与明确预算；不复用M1余量，不为重放问题外发本人数据。本轮未重启服务，未改上一批上线结果，完整11项不关闭。

证据：[脱敏诊断JSON](evidence/scenic-two-turn-audit-20261115/audit.json)。实现源码定位：request.py:208；state.py:32/127/179；handler.py:192/207；journey.py:457；core.py:2703；state_machine.py:99。
