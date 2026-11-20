# 出行体验修复专项实施记录（2026-10-28）

依据：[先行方案](../design/travel-experience-repair-2026-10-28.md)。状态：已实现并完成隔离回归；本专项没有自行部署或写入生产用户数据。core集成与联合发布以主任务记录为准。

## 证据与问题边界

主任务只读旧后台记录后提供泛化原子问题：身在居住城市请求异地两日游，补充高铁到达后安排，旧系统仍追问位置。这是10月22日修复前的旧记录，不能认定为本次刚发生的新故障。当前版本重放显示直接“异地两日游”已有行程分流，但未明确写出到达城市的运输分句仍可能提错城市。当前独立源码缺口包括跨城距离纠偏覆盖明确端点、公交起终城市丢失、无效地理坐标未拒绝、共享工具的限流状态串扰，以及单条公交坏数据丢弃整个方式集合。

高德官方参数依据：[公交路径规划](https://developer.amap.com/api/webservice/guide/api/direction)，检索日期2026-10-28；city为起点城市/citycode，跨城时cityd为终点城市/citycode。接入跨城接口不表示获得全国所有铁路/公共交通服务，更不代表实时高铁票务。

## 实际变更与基线

- `src/agent/travel/request.py`：行程城市可承接高铁到达站的文字线索；过滤“到达后推荐”等泛化词误提城市；保留精确起终点请求，即使包含“旅行路线”；清除运输/绿色出行尾缀；路线可携带显式“在某城市”作用域。解析结果仍是文字线索，未知城市不编造。
- `src/agent/tools/extended.py`：地理编码可返回端点city/citycode，不再按与GPS或两端距离纠偏；明确端点城市优先，市内无城市POI以对应端点城市消歧，远程目的地不能把本地出发点一并迁走。公交请求按端点city/cityd传参，天气/碳估算读取真实起点城市。限流诊断用请求局部字典，GPS/城市不保存到共享实例。
- 同一工具拒绝错误地点类型/空白地点/未知mode、无效地理坐标和无效时长。逐公交候选隔离结构异常，仍保留实际可用驾车等方式。保留铁路段提供方名称与站点，类型`公共交通（含铁路）`并标记`includes_railway`；缺铁路因子时碳排未知，缺票价不当0。未更改碳因子注册或画像数据。
- 新增 `tests/test_travel_experience_20261028.py`，29项合成原子测试。将旧`tests/test_bug1_p6s26_fixes.py`中一条已过时的源码表达式检查替换为真实工具在合成提供方下的公交/骑行800米→0.8km、90秒→1.5分钟断言；没有恢复缺失距离默认为0的实现。

变更前基线及SHA256：`.dev-run/experience-20261028/baseline/travel/baseline-manifest.json`，旧精度测试的额外基线为同目录`test-baseline-manifest.json`。`state_machine.py`已备份但本专项未修改。没有reset/clean，也未覆盖其他未提交工作。

## 测试命令与真实结果

环境：Windows、Python3.14.3、pytest9.1.1，独立`DATA_DIR`/`basetemp`。所有地图、天气和模型响应为受控合成替身；未调用真实地图/天气/模型。初次17项新测试为**14失败、3通过**，修复后77项相关专项全过；增加9个输入/铁路/异常案例时先得到**9失败、17通过**再修复。进一步发现并先复现“远程终点错误迁移本地起点”、缺少地铁名和无效步行分段等边界，修复后最终29项新专项全过。失败输出保留于本次`.dev-run/experience-20261028/travel-before*.txt`。

```powershell
$env:DATA_DIR='D:/green-agent/.dev-run/experience-20261028/travel-data'
$env:LLM_MOCK='true'
$env:JEV_ROUTING_MODE='off'
$env:UNDERSTANDING_MODE='rules'
& .\.venv\Scripts\python.exe -m pytest tests/test_travel_experience_20261028.py tests/test_travel_request_20261022.py tests/test_location_map_precision.py tests/test_travel_truthfulness.py tests/test_bug1_amap_data_contract.py tests/test_bug1_p6s26_fixes.py tests/test_p6s24_leaflet_polyline.py tests/test_carbon_scenario_estimation.py tests/test_multiturn_task_repair.py tests/test_understanding.py -k 'not real_amap_transit_route' -q --disable-warnings --maxfail=5 --basetemp .dev-run/experience-20261028/travel-pytest-final
```

最终：**294 passed、3 skipped、1 deselected**；耗时pytest报告3.37秒，5个既有警告。3个跳过为原有Jev opt-in；明确排除的1项会自动读取`.env`调用真实地图，避免与本次“无外呼”隔离合同冲突。此前联合回归曾因旧源码字符串断言出现1失败，已替换为上述实际结果断言；不是产品回归失败被隐藏。最终控制台输出为`.dev-run/experience-20261028/travel-final.txt`。Python编译及目标文件`git diff --check`通过（仅Git提示既有行尾转换策略）。

## 限制、集成与下一步

- 未对真实地图服务可用率、全国地点消歧准确率或真实多轮体验作总体结论；依赖提供方城市与POI数据，未增加全国手写城市词典。异地且无城市的同名地点仍可能需要更明确地址。
- core需要使用本轮显式`request.city or user_city or ''`传给工具，避免把本轮路线城市丢回画像城市；该建议已交主集成任务。应补“在异地，从车站到景区”以及高铁到达后多日游的增强聊天入口回归。前端新增含铁路类型可映射公共交通图标。
- 保留现有同步地图服务调用和有界执行机制；本专项并非高并发压测，也不承诺无限并发或硬实时。路线超时/外部配额和持久任务队列属于联合架构说明。
- 发布由主任务核对manifest/文件SHA后执行；本专项状态不能表述为已发布。回退恢复本次逐文件基线（含旧测试），保留生产数据与其他人的变更；不回滚到早于10月22日的整体代码。

## 增强聊天主入口追加验收

主集成已将本轮`request.city`优先透传至出行工具，并为未捕获工具异常返回脱敏稳定说明。本专项新增`tests/test_experience_chat_entry_20261028.py`，**5项首次全过**，使用真实`chat_enhanced → DemandInterpreter/Router → handler → TravelPlanningTool`；保留真实ConversationStore、SQLite ShortTermMemory、DialogueStateStore、UserProfileManager及SQLite图谱、DynamicProfileUpdater、工作与长期存储。通过临时路径配置隔离存储；仅外部地图/天气HTTP由合成提供方替代、embedding计算由离线替身替代，行程建议执行关闭模型的真实离线分支。

覆盖同会话异地两日游→高铁到达后两日游两个旧原子、北京GPS下明确长沙两点、当轮显式长沙城市作用域、两账号同时执行出行并分别保存不同家庭人数、跨账号复用会话拒绝、新会话保留主画像而不带旧旅行任务。验证两次重新打开SQLite后的对话双角色与归属，主画像人数与profile_commit字段/revision一致；不只检查实时缓存，也未用handler或路由替身冒称入口联通。

```powershell
$env:DATA_DIR='D:/green-agent/.dev-run/experience-20261028/chat-entry-data'
$env:LLM_MOCK='true'
$env:JEV_ROUTING_MODE='off'
$env:UNDERSTANDING_MODE='rules'
& .\.venv\Scripts\python.exe -m pytest tests/test_experience_chat_entry_20261028.py tests/test_experience_core_20261028.py tests/test_travel_experience_20261028.py tests/test_profile_context_core_20261022.py -q --disable-warnings --maxfail=5 --basetemp .dev-run/experience-20261028/chat-entry-pytest-final
```

实际结果：**68 passed，3 warnings，11.90秒**（主集成handler文件运行时已扩展为13项）；输出`.dev-run/experience-20261028/travel-chat-entry-final.txt`。新增入口5项包含两条并发请求，但不属于容量/吞吐实验，不能称为真实模型并发容量。

追加只读探针还向主集成报告两项独立待判断：handler始终mode=all可能不尊重“只坐公交”；transit限流但其他方式均空时可能错误映射MODE_ROUTE_UNAVAILABLE。后一项用无网络合成响应实际观察，尚未由本专项修改（若主集成修复，以其记录为准）。这两项不能用上述通过数隐去，也不说明29项已覆盖所有自然语言/提供方异常。

## 明确方式限制与限流分类追加修复

用户主要体验范围经主集成确认后，先补方案并保存当前文件到`baseline/travel-mode`，再增加4类模式+公交限流5条红用例，实际**5失败**；输出`travel-mode-before.txt`。新增`TravelRequest.mode='all'`，仅明确肯定“只/仅”的单一交通类别转换为transit/walking/cycling/driving，否定限制、条件句及多方式比较保持all；明确拒绝另一类别不抹掉“只坐公交”的正面限制。transit仍合并公交/地铁，未增加两者分别排除功能。地点清理同时去掉模式尾缀及其否定/条件控制词，避免把“国贸不只/不要只/只要”误传为地址；该3个尾缀案例也先红后修复。

`TravelPlanningTool`在所选方式过滤后routes为空时优先保留本次局部限流码`ROUTE_PROVIDER_RATE_LIMITED`，不能掩盖为一般方式无结果；若明确允许all且驾车有真实结果，仍可正常返回驾车。上述模式、否定、多方式、尾缀、限流/真实其它方式边界新增28项，专项合计**57项**。

真实chat新增2项针对“只坐公交”，分别模拟公交空/公交限流且驾车真实可用；在root接mode之前均实际红，确证入口会推荐自驾，输出`travel-chat-entry-mode-before.txt`。root负责core传`request.mode`及handler契约，本专项未改core。最终集成成绩以本节后续验收为准。

当前追加后的出行10文件回归最终为**322 passed、3 skipped、1 deselected、5 warnings，3.36秒**（原294通过后新增28项全部通过），完整命令与前述10文件相同，basetemp改为`travel-all-final`；输出`.dev-run/experience-20261028/travel-all-final.txt`。新增真实chat文件由5项扩为7项，其中2项以core接入mode为前提；不能把其接入前红例算作已通过。后续联合入口结果另记。
