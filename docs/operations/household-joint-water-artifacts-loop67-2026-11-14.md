# 第67轮：联合用水不可变子产物与已鉴权API

2026-11-14（Asia/Shanghai）。承接63纯内核，[产品定位与先行修订设计](../design/household-joint-water-product-integration-2026-11-14.md)由主会话核定后实施。当前**已设计/实现/隔离验证，未部署、未接网页或各计划消费者**。不进入正在运行的61候选，不改共享memory/总台账，由主会话统一登记。

## 实际产品改动

- 新增`src/agent/energy/joint_water_artifacts.py`：households.db内独立`energy_joint_water_artifacts`子产物，server UUID/version1、owner/request唯一、源plan_id+原plan_json UTF-8 SHA、请求指纹、最终公开calculation与结果SHA；不UPDATE/REPLACE既有子产物，不改旧plan/profile/动作、汇总、状态或收益账本。当前只读原plan JSON校验归属及blocked，不重新计算旧计划。
- 单SQLite `BEGIN IMMEDIATE`内核canonical owner、源plan修订和当前delegation，随后校验、创建/插入；同owner/request同载荷重放原产物，异载荷409。level3或level2未确认只预览、**不创建新schema**；0/1与2显式confirm=true才可保存合法估计。无画像沿旧合同level1，已存非法委托值503失败关闭。未知/拒绝的计算不保存产物。
- 新增`src/server/routers/joint_water.py`，`server/routers/energy.py::register_energy_routes`只增加两行注册。三入口均auth_required=True，handler再次从current_user取身份，不信body.user_id：GET `/api/energy/joint-water/reference?plan_id=...`；POST `/api/energy/joint-water`；GET同路径`?artifact_id=...`。
- 新子产物版本与旧方案修订分开。纯内核调用plan_id真实源plan，API投影calculation.bindings仅含artifact_id、artifact_version、source_plan_id、source_plan_snapshot_sha256；外层source_plan_reference明确旧计划SHA，不伪造plan_version。合法输入白名单q0/t0/N/q1/t1/单位与日期、来源引用随结果冻结，可复算，原body私密extra不保存。GET/重放校验结果SHA、子产物身份与源引用；源plan改变只将历史产物标current_plan_revision=false，不写回或移作新版本收益。
- 缺库用mode=rw/ro拒绝而不造空业务库；SQL提取前16MiB/文本门禁沿已有容量，JSON拒NaN/Infinity，缺/foreign404、旧修订或异载荷409、坏库/坏结果503；错误固定，不向客户端泄露栈或原始资料。JSON响应no-store沿既有生产send_json。

## 验证设置和结果

```powershell
.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop63/run_artifacts.py artifacts-archive-final
.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop63/archive67.py
```

使用生产依赖解释器但只连接本任务合成SQLite；禁自动pytest插件、外网DNS/连接与子进程，只允许127.0.0.1 HTTP。最终**120通过、0失败/跳过、1旧asyncio_mode未知配置警告，pytest报告1.77秒**，含88纯内核与32子产物集成，不再加之前重复验收数。源码/测试六项执行前后SHA相同；[结果及边界](evidence/architecture-loop67/cycle67-result.json)、[SHA清单](evidence/architecture-loop67/sha256.json)。

子产物用例含真实SQLite提交/冷连接读回、幂等同请求/异载荷、双线程争用仅一行、另一连接在源计划校验到插入期间UPDATE被SQLite锁拒、INSERT失败使新DDL及数据完整回滚、0/1/2/3委托和2确认、预览不创建表、源plan字节变化拒旧请求/历史只读标识、缺库不创建、无/外账号计划、blocked/坏JSON/缺表、坏委托、撤回/缺字段/NaN/跨设备/次数改变、损坏回执SHA固定拒并不重写；明确测试内核实际收到真实源plan id且没有原plan_version。

真实loopback HTTP共9次，使用生产with_auth包装器配合**合成token验证器**（没有创建真实账号，也不是完整账号登录验收），包含401/404、reference、伪造body user_id不越权、POST创建/重复读回、读取/外账号404、异载荷409、缺参数400。生产send_json未在此轻量HTTP服务器执行；其no-store沿原实现，测试夹具同样设置，不将夹具当生产HTTP全链路。最终SQLite连接数及loopback计数以JSON为准，外网/数据库越界/子进程尝试均0；生产资料、真实模型/地图请求、服务控制和部署均0。

过程先26通过，再补事务/故障至31通过，主会话指出版本命名歧义后修订公开投影至32通过；最后将88旧内核纳入source-bound联合120验收，补可复算输入后同120重新通过。此前成功日志均保留，不包装成独立样本或累计收益。63的大整数次数45过1真实红另有原始证据，本API是新功能，未声称存在修前可执行接口或编造红测试。

## 状态、回退和未完成

本轮无生产表迁移、HTTP上线或重载，实际release中仍无此API。回退接线可停新写，不删除未来已存产物。所有写入应由具体实际release候选/备份/源SHA/合成集成与受管发布流程核定；新模块直接复制到生产不算完成。

网页交互尚未实现；variants/周子集/聊天presentation/完整报告尚未消费新子产物。新产物仅覆盖一个显式联合水情景，plan_total始终None，费用/热水/碳/净成本未算，行动选择不受影响；不能据此宣称已集成完整家庭端用途模型或A06完成。后续必须明确输入收集、来源撤回/更正、当前产物引用及各消费者筛选一致性，不能将历史产物自动投影到修订计划。真实住户随访与计量材料未提供，3.0m³仍仅合成公式例。
