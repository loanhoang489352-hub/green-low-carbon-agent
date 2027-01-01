# 跨城出行三轮优化实施与发布

日期：2026-12-06。设计见 ../design/intercity-travel-three-loops-2026-12-06.md。按用户要求只读检索最新三条完成 Run 的结构及最新结构化出行结果，确认其中行程逐日城市和地点非空、顶层 destination/destination_city 缺失。未将原始对话、账号或地点资料写入本记录。调查过程中一次结果输出过大，后续改为限定字段和合成资料验证。

第1轮：非景区 itinerary 的 handler 输出目的地和目的地城市；report.js 兼容历史顶层缺失时从每日城市去重生成标题，多城保留顺序，确无目的地仍提示缺失。22项既有报告合同通过。修复针对行程报告元数据，不能断言所有跨城请求此前都有此问题。

第2轮：路线表单新增南京/杭州/苏州/成都四个明确标为示例的城市按钮，点击只填入目的地；补跨城干线/市内接驳的低碳选择说明。不是个性化目的地排名，也不是已查询景点候选。浏览器检查1440/1280/390/360宽度、填入/提交和无横溢出；首次只加载一条CSS的夹具误报溢出，改用完整页面样式后通过。视觉检查发现按钮小，扩大至44px触控区后复测通过。截图仅合成资料位于 .dev-run/intercity-three-loops-20261206/。

第3轮：报告新增本次行程绿色行动区，从每一天已查询且唯一匹配的逐段推荐提取起终点、方式及已知用时；无推荐不填方式，跨城干线和返程另列需确认日期、预算和时限。未知不当零，不计算完整旅行减排。新增合成单城/多城/未知/失配测试通过；冻结候选22项报告合同及24项浏览器交互检查通过。该建议依赖本次路线，不是全领域画像个性化排序。

Python回归：test_travel_intake.py、test_travel_report_assets_20261115.py、test_profile_context_core_20261022.py、test_travel_context_targeted_20261103.py 首次124过/1失败，失败因硬编码旧脚本缓存版本；更新版本断言后报告资产25/25通过，其余100项此前已通过。3个既有utcnow弃用警告。未声称独立留出或自然人效果。

受管发布：scripts/publish_intercity_three_loops.py 从当前release构建848文件候选，仅web/index.html、skills/low-carbon-travel/assets/report.js、src/agent/travel/handler.py三目标，845非目标SHA不变。18库备份并逐库quick_check；预检通过。旧run 174f4dabae104c6396ab9832a4ba6f8b → 新run 212036ba88794569bc94ba7d96581206，published，rollback_starts=0。回执与备份在 .dev-run/intercity-three-loops-release-20261206/。当前发布和清单仍有效且无在途任务时可用 python scripts/publish_intercity_three_loops.py rollback，不能覆盖后续发布。

公网：Python urllib访问首页403，curl访问成功；报告脚本字节SHA与本地相同。无查询参数首页第一次字节SHA不一致，带版本查询的首页解码文本逐字与本地一致，包含新报告版本、目的地按钮和低碳说明；不能将首次不一致说成已确认原因。公网ready 200。已有下载的1.html是静态文件，需重新从历史消息生成下载；无法自动改用户磁盘旧文件。

局限：此次完成三轮有界修复并上线。目的地按钮为示例，未实现按出发地/用户偏好实时筛选目的地；绿色行动来自本次已查市内路段，跨城票务和门到门全程尚非完整专业旅行规划。后续需在明确日期/预算/步行约束后建设真实干线查询、目的地候选比较和个性化决策验证。
