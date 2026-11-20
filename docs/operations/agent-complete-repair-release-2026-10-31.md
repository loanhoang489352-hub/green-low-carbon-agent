# 出行与家庭节能完整修复及发布记录

状态复核补录：2026-10-31 21:12:43（北京时间），按用户“是否全部上线、架构是否优化”问题进行只读核对。19个本批文件及manifest仍全部匹配，本地和固定公网ready均200/true；645个非目标文件与受保护配置SHA仍匹配。没有重新部署、调用模型或写生产账号/聊天。证据见[current-status-check.json](evidence/agent-complete-20261031/current-status-check.json)。架构结论：已上线领域状态/候选确认与依赖重查、家庭守卫候选内模型优先选择、统一展示快照及真实执行记录的增量优化；完整专家路线中的通用动态规划循环、新Jev Noul/Score评测上线与长期行动实测尚未完成，不能将完整设计等同已实现。

日期：2026-10-31（北京时间）。用户在前次真实覆盖失败后明确要求“进行完整修复并上线”，并单独允许最多4次合成DeepSeek请求与公共高德路线查询。**本批修复已实现、隔离验收通过、19文件已发布；17:37:42本地/固定公网核验通过，随后实际Edge公网视觉/交互核验通过。** 当前入口：https://greenagent.top/?v=20261031.2 。

完整专家开发方案、现状对照与Jev官方研究见[首轮方案](../design/agent-experience-rebuild-2026-10-31.md)，本批实施及回退合同见[完整修复发布方案](../design/agent-complete-repair-release-2026-10-31.md)。首轮7文件候选和两次真实覆盖失败仍为历史证据，以本记录的最终19文件状态为准。

## 问题、修复与实际边界

1. 整城更正原先只改变正文，旧城市仍留在任务/日程/地图。现在统一状态合并并使旧点、路线与确认版本失效；真实杭州→苏州保持同task，最后各有2核验点、1真实相邻交通段。定位/居住城市不覆盖旅行目的地。
2. 原线路把公交段内步行与候选公交混接，静态图仅展示多条路线，形成跨空缺连线。现在保存提供商geometry_segments并逐段画线，只显示当前选中方式，缺段保留断口；逐段选择在切日/切段后保留。方式按钮前置、只展示一个详情、长走法折叠。
3. 地点失败不是简单网络问题：真实公共响应含断桥残雪、杭州西湖博物馆总馆及苏州博物馆本馆/西馆。补已证实别名/标准前缀，仍严格核对城市/行政区/地点身份、排除入口停车等附属设施；歧义展示真实候选供确认。新selection合同校验owner/cid/task/version/地点序号/POI白名单/时效，不接收前端坐标，不让旧卡覆盖新任务；确认后复用原计划并重查依赖路线，不额外调用生成模型。
4. 地图原JS开关实际关闭；修代理出口后真实SDK仍返回10006（域名授权）。本轮保持SDK关闭，采用已工作的真实高德底图API：放大/缩小和拖动后重新请求相应中心/级别底图，路线/标点使用同一Mercator视口重投影，支持复位。真实公网Edge确认道路/建筑可见、4次图片均200、缩放/拖动/切换通过；没有把SDK complete事件或像素放大当作底图恢复。
5. 家庭原本只有解释段，画像作用难以核验。现在前置受控交互卡，含本次推荐/少折腾/省钱/减碳切换与折叠来源/适用依据，保留调整入口和历史展示快照。模型在现有单次预算内选择已过硬守卫候选的1–3项优先行动，校验白名单/数量/去重后才调整排序；非法结果回退，模型不能修改计算量。最终计划、今日卡、聊天、本次推荐与报告使用同一顺序。舒适优先会实际过滤影响舒适的措施；“给我家庭节能方案”、短句“保持舒适优先”、“我家3人住北京”解析遗漏已补。
6. 执行展示记录真实领域计划、模型候选/取舍、工具观测、候选确认和校验结果，隐藏毫秒碎片/无意义事件，不伪造内部思维文本。画像确认事实与领域Wiki上下文继续进入适配；Wiki不是独立事实数据库，也不能代替用户确认数值。模型正文中的保留地图页脚被剥离，避免历史内容带回重复组件说明。

本批实现有界的领域闭环和可核验交互。完整路线图中的开放状态/天气证据扩展、长期行动复测、全通用动态规划器和Jev Noul/Score对照实验仍不能称为本批已完成。保留现有Choice路由及20题先审偏好，没有更换Jev型号、启用排序或改阈值。

## 验证结果及失败留痕

[统一验收摘要](evidence/agent-complete-20261031/acceptance.json)、[最终XML](evidence/agent-complete-20261031/acceptance-tests.xml)：**631项=627通过/4跳过，0失败，42.82秒**。这是相关合同组合，不是整个仓库全量测试。4跳过为1高德真实接口可选测试、3个Jev真实接口可选测试，不能算通过。21项新增专项包括候选版本与身份保护、字段拒绝、守卫后模型选择、正常启动schema下最终计划持久化/卡/报告顺序一致。

复现从 `.dev-run/agent-complete-20261031/candidate` 运行现有venv的pytest，XML输出到上一层，测试模块如下（测试源码和候选SHA另存证据）：

```text
test_complete_repair_20261031 test_agent_experience_20261031 test_context_state_entry_20261031
test_itinerary_followup_20261029 test_itinerary_map_entry_20261029 test_itinerary_journey_20261029
test_itinerary_review_regressions_20261029 test_bug1_amap_data_contract test_trace_profile_jev
test_chat_context_trace test_energy_fast_response test_travel_truthfulness test_jev_energy_ranking
test_profile_energy_experience_20261028 test_energy_personalization test_energy_no_hallucination
test_wiki_retrieval_store_integration test_wiki_retrieval test_llm_reasoner test_energy_llm_budget
test_chat_concurrency test_understanding test_amap_egress_20261029 test_location_map_precision
test_travel_request_20261022 test_multiturn_context_contract
```

初轮失败XML保留：短舒适句、明确请求规划句及紧凑家庭居住句暴露解析遗漏，修后通过；候选data目录缺失按正常启动要求创建；本地socket测试在获准权限下执行。当前未改交通因子，工作区其他任务新因子的既有断言失败不带入生产候选。

真实服务的授权总量严格为4次：前2旅行调用成功，确认公共POI不调用模型；脚本之后因家庭请求落澄清分支异常，逐调用耗时/ID尚未来得及写盘，已保留失败摘要并从隔离任务历史恢复旅行观测。修正后只续用剩余2次家庭请求，没有重跑4次。后2次成功，5764.35/1954.4ms，响应实际model为deepseek-flash（如实记响应，不以请求名替代）；舒适调整从7项减少为4项，移除升空调温度/缩短洗浴/降热水温度等措施。卡片、今日卡、报告和历史展示一致。**该真实家庭探针沿用旧旅行夹具的household_plans表，缺variant_id/created_at，最终计划保存失败且已如实提示，不能称真实服务计划落库成功**；正常启动schema下另以受控模型响应完成持久化合同验证。[真实结构性结果](evidence/agent-complete-20261031/live-result.json)、[中断记录](evidence/agent-complete-20261031/initial-live-failure.json)、[独立持久化测试](evidence/agent-complete-20261031/persistence.xml)。未上传生产用户资料。

实际Edge隔离UI：320/390/1280卡片、键盘、来源折叠、候选action绑定、真实几何、XSS、家庭历史通过；原390/1280历史及切换/账号隔离套件通过，SDK mock5组通过。真实SDK失败与真实底图成功分别归档：[SDK](evidence/agent-complete-20261031/dynamic-map.json)、[底图](evidence/agent-complete-20261031/raster-map.json)。

## 实际发布

- 以实际release `D:\green-agent\.public-run\releases\20261013-002655-93aa2b` 建独立候选，仅19白名单应用文件（4新增）；详见[文件SHA清单](evidence/agent-complete-20261031/candidate-sources.json)及[candidate.diff](evidence/agent-complete-20261031/candidate.diff)。maps.py仅从release补SDK代理出口，不混入工作区另一反查提示改动。旧manifest的index只有16位SHA前缀，实际完整SHA匹配冻结值；新manifest写64位。
- `python .dev-run/agent-complete-20261031/publish.py check` → passed；`backup` → 19文件/4新增、645非目标；`apply` → copied，配置SHA不变；`python scripts/public_server.py restart-app` → app_restarted、local_ready=true。通过原受管机制加载修复，没有重启监督器/隧道或改额度。
- `python .dev-run/agent-complete-20261031/verify.py` → 最终passed=true。本地/公网ready、首页及map/energy资源20261031.2、原问卷34省和其他120字/资源20261029.2、真实静态图200/no-store通过；19项与manifest一致、645非目标文件及.env.prod/release/network/命名配置/控制脚本SHA保持。[发布记录](evidence/agent-complete-20261031/publish-record.json)、[核验](evidence/agent-complete-20261031/deployment-verification.json)。
- 同run_id `2220e2d1532046dd9b6374bb3c641ec6`；监督器13132、隧道4616不变；应用12964→37228，server重启计数1→2、tunnel0。保留data-prod/8001/固定域名，不做批量用户数据迁移、合成账号/聊天生产写入。临时公共地图代理已用停止文件退出。
- 首次问卷核验遇已有嵌入模型冷初始化超过30秒，失败证据保留；日志确认初始化完成后再验通过，没有放宽结果或重启。公网首轮浏览器拖动脚本把目标留在滚动区外，修脚本滚入可见区后通过；不是静默把失败改成成功。[初次冷初始化超时](evidence/agent-complete-20261031/deployment-first-cold-timeout.json)、[初次脚本失败](evidence/agent-complete-20261031/public-ui-first-offscreen-drag.json)。
- `NODE_PATH=C:/Users/25034/node_modules node .dev-run/agent-complete-20261031/public_ui.cjs`（PowerShell按环境变量语法设置）→ 实际公网Edge1280/390通过，实际发布资源+真实图片4次200+缩放+拖动+切换+家庭卡片+无页面错误；图片目视确认道路建筑，手机卡片无横向溢出。仅在浏览器内存插入合成展示数据，chat/conversation端点被拦截，不伪称端到端生产聊天测试。[浏览器结果](evidence/agent-complete-20261031/public-ui.json)、[地图截图](evidence/agent-complete-20261031/public-travel-1280.png)、[家庭截图](evidence/agent-complete-20261031/public-energy-390.png)。

## 回退、限制与下一步

本次旧文件/manifest备份：`D:\green-agent\.dev-run\agent-complete-20261031\release-backup`。需要回退时用 `python .dev-run/agent-complete-20261031/publish.py rollback`，核对protected SHA、仅恢复白名单并移除4新增项，再用受管`restart-app`加载；保留生产消息/画像。当前尚余一次应用重启额度，不改计数；不得删除整个release或覆盖数据。**本次未执行回退**。

高德SDK域名授权10006仍需账户控制台修复；现行真实底图交互可用。真实地点评估仅覆盖合成两城公共样本，不代表所有同名POI；碳数值仍按既有历史/参考因子范围，不能叫实测全程减排。真实家庭夹具落库限制、未做自然人节能收益实验和未启用新Jev模型已明确记录。后续按专家方案推进可复测行动与模型对照，继续保留20题先审决策，不将此轮UI/合同通过替代研究结论。

证据目录仅白名单复制结构性结果、公共样本、代码/哈希与合成截图，不复制SQLite、.env、用户原始材料或私有报告能力链接。归档入口及SHA见[evidence-sha256.json](evidence/agent-complete-20261031/evidence-sha256.json)；归档脚本为原运行目录下脚本的冻结副本，直接复现须使用上述原目录或显式调整根路径，不能盲跑真实模型脚本再消耗授权。
