# 第63轮：显式基线的淋浴联合用水内核

2026-11-14（Asia/Shanghai）。对应[设计与审查](../design/household-joint-water-contract-review-2026-11-14.md)，A06的P1旁路切片已设计、实现、本地验证，**未接现有规划器、未部署**。11项整体及A06产品整合均未完成。本子任务不改共享PROJECT_MEMORY和总台账，由主会话统一记录。

## 实际改动

- 新增`src/agent/energy/joint_water.py::evaluate_shower_joint_effect`，显式校验共同基线ID/修订、设备实例、日期半开窗口、整户次数、固定单位、两种效果实例引用、规划产物绑定与各数值来源。缺项、来源撤回或次数改变输出unknown；非法数值、形状、单位、矛盾绑定或重复效果输出rejected。
- 已知输入仅计算本次淋浴端用途水量，保留联合差值、独立参考之和与代数重叠项；前后次数均由调用方显式提供，不再乘人数或默认52周。允许反弹导致有符号负节省，以estimated_increase标示，不夹成0。电/碳/费用/净成本仍None，verified_savings始终None。
- 不读取数据库、不发请求、不写输入、不引用旧summary，不选择模型、排名、效率、流量或时长默认值。原combination/planner/models及第61轮候选未由此子任务编辑。

## 真实失败与修正

审查发现初版`_count`将整数转float后再比较，2**53与2**53+1可能相同，错误通过“同一次数”的前提。先补设计、加入独立预期，再执行原实现：**45通过、1失败**，失败为确切功能反例，非导入或隔离错误。修复保持原整数作相等判断，仅另行检验数值可表示范围；不是放宽输入或测试断言。

## 验证

命令（在项目根目录）：

```powershell
.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop63/run_contracts.py red-count
.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop63/run_contracts.py final
.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop63/archive.py
```

两次测试使用各自冻结的模块/测试副本；修前红测试是当时执行，当前重跑原phase会拒绝覆盖。最终**88通过、0失败、0跳过，pytest报告0.10秒**。覆盖正常联合/单项/效果置换、不修改输入、无变化与零次数、零目标、反弹、27组合守恒网格、全部必填字段缺失、布尔/负数/字符串/NaN/Infinity/超大整数、算术溢出、次数改变与大整数相邻次数、单位/设备/时期/修订矛盾、日期/结构异常、重复效果、缺/撤回来源、版本更正、返回副本及额外私密字段不外泄。

驱动在生产依赖解释器中关闭自动加载pytest插件，只导入冻结的纯模块；审计socket.connect/getaddrinfo、sqlite3.connect、subprocess.Popen并在发生时拒绝。最终审计四类尝试均0；真实模型/地图0，生产数据/账户/服务控制0。源文件与测试、设计、驱动SHA及原始XML/日志/边界记录见[结果](evidence/architecture-loop63/cycle63-result.json)，证据清单见[SHA](evidence/architecture-loop63/sha256.json)。

合成q0=9→q1=6 L/min、t0=8→t1=7 min、N=100时，before7.2、after4.2、联合节水3.0m³、独立参考3.3m³、重叠0.3m³。该结果仅验证公式与输入合同，不能作为真实家庭节水、减碳或行为改善实测。

## 发布、回退和后续

未修改生产源/manifest/配置/数据库或重载服务，不需要生产回退。本切片可以不连接消费者而停用；未来不能将新有符号/部分覆盖结果直接送进只接受非负总额的旧summary。

P2仍需家庭输入及来源适配、基线更正失效、plan/artifact版本绑定、全计划/variant/历史/周子集消费者一致性、正常/边界/异常整合测试和限定发布。当前bindings为调用方提交的身份投影，纯内核无法独立证明数据库中的实际归属/产物版本，调用方必须执行验证。P3仍缺获许可真实住户资料、可比窗口与随访计量；费用、热水、电与碳联合模型尚未实现。一般浮点计算会有舍入，不声称任意精度或任意规模数值可靠；溢出固定拒绝。
