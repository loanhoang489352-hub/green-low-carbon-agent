# 出行、天气与上下文实施记录

先行[设计与论文验收案例](../design/travel-weather-context-research-2026-11-23.md)。实际修改两源，天气工具按日期查日预报，空日期查询当前。校验日期、预报对应日期及数值，明确来源和当地日界。删除工具未提供的空气质量承诺。

- `python -m pytest tests/test_weather_tool_date_contract.py -q -p no:cacheprovider` 在工作区及真实发布快照派生候选各5过。原发布两目标与830文件manifest一致，旧源同样测试2失败3过。锁定828个非目标文件和两个前后SHA。证据见 `.dev-run/weather-context-20261123/` 中的 baseline.xml、candidate.xml、candidate-sha256.json。
- `python -m pytest tests/test_context_compactor.py tests/test_context_pack_logic_20261023.py -q -p no:cacheprovider --basetemp=.dev-run/weather-context-20261123/context-tmp` 共27过。只证明现有压缩/上下文合同用例，用户具体混乱现象仍缺可复现轮次。源码确认主链压缩归档、并读近期路由和独立任务状态。
- 只读就绪探针在正常审批下本机与公网各200，流任务聚合快照非终态0。没有发真实天气或地图请求。
- 生产发布申请被自动审批否决，理由为此次生产文件修改、私有库备份与服务重载缺少具体授权。命令未执行，生产变更/重载/回退均0。两个目标和manifest的部署回退设计已写明。

## 用户明确授权后的发布

用户回复“授权”后按原设计重跑。首次发布脚本的 urllib 探针返回 HTTP 403，调用停在备份与安装之前。改用此前已成功的 curl 健康探针，重新验证后执行。命令为 `python .dev-run/weather-context-20261123/publish.py`，脚本与前置候选证据同目录保存。

现行发布 `20261120-222250-7dff60` 已安装两个天气源。17个SQLite库完成私有备份及quick_check。应用受管重载1次，回退0次，本机与公网发布前后合计8项健康和就绪检查通过。发布后830文件摘要全部匹配，其中828份非目标文件保持原摘要。[无私有数据的发布回执](evidence/weather-context-20261123/published.json)。天气调用行为以隔离模拟验收为依据，本轮真实天气请求0。

独立天气聊天路由、用户混乱路径重放、多日起点及基于适用证据的报告尚未实现。普通通勤的证据筛选原型与自然人验证分开评估。若回退天气发布，使用原两源与manifest备份并经受管控制器一次重载。工作区回退仅涉及本次两源、新增测试和文档。
