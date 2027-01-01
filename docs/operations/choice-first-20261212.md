# 2026-12-12 跨城候选先行上线验收

见 [设计](../design/choice-first-20261212.md)。以本机生产 stream_runs 关联有效账号排除 e2e，仅读取统计。最初四轮中第四轮有六条 ReAct 事件，停在 ask_user，但返回 1189 字、两天安排与三家酒店，六处仅五处匹配。上线前同会话后续两次选点仍各返回 1200 字以上。根因是旧版等待决策与正文、地图和住宿查找分离，当前位置未进入延后查询的试点。没有据此认定旧版已经生成最终 HTML。

## 实施

有版本、有出发信息的跨城或多日任务按最早待选站推进。当前非用户指定候选在原预算内最多追加一次同城或邻近检索，补充地址和可用的上一站直线距离。保留用户指定条件和已选站，可补充当前站。推迟相邻路线、跨城到达和住宿，推荐住宿在选点后单独确认。等待时压缩正文、隐藏地图与报告，最终按实选地点整理。图谱摘要改读实际事件，召回不等于改变了排序。同步静态路由和资产版本。更新单日无需住宿的旧断言。

## 验证与部署

- .venv Python 运行 ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_domain_loop_v2.py tests/test_domain_handler_loop7.py tests/test_energy_handler_loop12.py tests/test_route_handler_loop13.py tests/test_itinerary_revision_loop20.py tests/test_travel_origin_react_20261212.py --tb=short --disable-warnings tests/test_readonly_evidence_subagents_20261209.py tests/test_adaptive_trip.py tests/test_agent_experience_20261130.py tests/test_agent_experience_20261031.py tests/test_experience_core_20261028.py tests/test_agent_improvement_inbox_20261206.py --basetemp=.public-run/test-<unique> tests/test_neo4j_projection_20261211.py tests/test_travel_hotel_nearby_20261208.py tests/test_travel_intake.py tests/test_itinerary_journey_20261029.py tests/test_travel_report_followup_20261208.py tests/test_choice_first.py 。316 通过，22 警告。末次修正一日游住宿提示后再跑 test_choice_first、test_travel_origin_react_20261212 和 test_itinerary_revision_loop20，74 通过，和前者有重叠。
- node tests/choice_first_ui.cjs 在 390 和 1280 宽度检查无溢出、候选键盘选择、无提前地图。旧会话结果仅内存离线回放，禁用网络，三版依次指向第一天第一至三站，候选数 2、2、0，第三站保留补充入口。没有以个人账号提交操作。
- SQLite 在线备份 19 库到 .public-run/backups/pre-choice-first-20261212，quick_check 全部 ok。scripts/public_server.py deploy --ready-timeout 150，受管版本 20261212-232137-e68d49 运行。回退可复用上一受管包 20261212-225348-24f66e，无数据库结构迁移。公网 https://greenagent.top/ 引用新版 JS 和 CSS，样式 HTTP 200。
- node tests/itinerary_public_smoke_20261208.cjs 公网资源哈希、ready、移动端路段聚焦、未匹配入口通过，无页面错误。TRAVEL_E2E_URL=http://127.0.0.1:8001 TRAVEL_PUBLIC_UI=1 node tests/real_account_travel_e2e_20261212.cjs 独立注册真实账号、公网 Edge 移动视口共 8 轮，日期及住宿偏好后按顺序选 4 站、再选酒店。第 3 至 7 轮 ask_user，无提前路线或报告，第 8 轮 deliver，跨城到达已核验、2 段市内路线、HTML 报告、图谱命中 2、无重复询问出发点，测试账号清理成功。

局限：公网全流程使用明确公共出发站。当前位置走回归与旧数据回放，没有用真实私人定位做公网验证。仅当前位置时跨城到达需公开出发城市或站名。酒店地点不保证房态或价格。旧消息未重写，后续关注未匹配地点的补充完成率。
