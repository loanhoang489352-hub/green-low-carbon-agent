# 智能体体检操作记录

[体检计划](../design/agent-system-checkup-2026-11-23.md)与[发现、架构及实验设计](../design/agent-system-checkup-findings-2026-11-23.md)。日期为2026-11-23，采用现行受管release `20261120-222250-7dff60`。逐文件重算830项清单，发布文件全部符合。工作区四份源码有差异，分别为 `energy/intake.py`、`slots.py`、`travel/intake.py`、`travel/state.py`。对照候选在独立副本执行。

从该版本清单复制到 `.dev-run/system-checkup-20261123/snapshot`，测试与既有夹具从工作区复制，TEMP、TMP及DATA_DIR均隔离。公开接口使用合成桩，实际模型、天气和地图调用0。生产数据请求、后台同步、重启和部署0。

|批次|命令与结果|
|---|---|
|发布基线|系统Python执行 `-m pytest`，运行 context_pack_logic、context_compactor、weather_tool_date_contract、travel_intake、theory_profile_b2、scenic_itinerary_repair、factor_registry_integrity、behavior_b1、agent_stage_gate、command_terminal_atomic、history_retention、stream_sticky_eof 共12模块、289项。257过、3失败、29夹具错误。|
|失败判定|两个真实行为失败为天气提问污染出发日期和地点提问写入出发地。另一个失败为工作区新增测试调用旧发布缺少的 `is_question` 接口。三条来自已知本地问卷修复，现行发布仍有缺口。|
|环境重跑|项目 `.venv/Scripts/python.exe -m pytest tests/test_agent_stage_gate_loop11.py`，补齐测试CLI支持文件及隔离环境，29通过。初次系统Python的 runtime binding 在setup拒绝，未断言具体分发包是根因。|
|问卷候选|独立副本替换四份已有工作区文件，项目venv运行 `-m pytest tests/test_travel_intake.py -k 'test_a_weather_question_is_not_a_departure_date or test_a_question_is_not_a_place or test_a_question_clause_never_fills_a_slot'`，3过、41未选中。该对照仅为冒烟，四文件整体验收另记。|
|新增离线探针|`python -X utf8 .dev-run/system-checkup-20261123/probe.py .dev-run/system-checkup-20261123/snapshot .dev-run/system-checkup-20261123/probe.json`。在替换四份候选前运行。首轮替身缺add_route，补齐后5插件成功加载，11工具、0错误。当前天气工具类存在但未注册，天气规则为knowledge_query。另检查历史压缩、起点缺项和未来画像。|

详细XML保存在上述工作目录。归档小型[来源绑定](evidence/system-checkup-20261123/binding.json)与[定性探针](evidence/system-checkup-20261123/probe.json)。本轮对照未测浏览器端实际网络与耗时、外部供应商可用性、线上自然人成功率。设计与优先级已更新，产品改造未在此轮实施。本轮文件的回退只移除新增体检材料与记忆索引。
