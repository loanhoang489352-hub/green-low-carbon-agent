# 取消读取本地开销实测

日期2026-11-23。先读PROJECT_MEMORY、77/78上线索引、原十角度报告及11-21并行槽位审查。先行[设计](../design/checkpoint-latency-probe-2026-11-23.md)。

## 实际结果

新增` scripts/benchmark_cancel_read.py`，直接调用实际run_cancellation函数，用临时合成WAL数据库测试。系统Python3.14；原始样本及SQLite版本、源码SHA在[cancel-read.json](evidence/agent-review-20261123/cancel-read.json)。20对预热后交替500对，nearest-rank分位数：

|方式|样本|P50毫秒|P95毫秒|最大毫秒|
|---|---|---|---|---|
|每次冷连接，现有读取实现|500|0.9388|1.476|2.048|
|复用只读连接，逐次独立短事务|500|0.0093|0.0135|0.0392|

独立写连接提交取消后，两组均读到取消。复用连接仅本轮实验对照，不进入产品代码。没有线上数据、模型、地图调用、服务重启或部署。

命令：`python scripts/benchmark_cancel_read.py --output docs/operations/evidence/agent-review-20261123/cancel-read.json`；TEMP/TMP指向本轮已有workspace隔离目录，实验临时库退出时清理。微基准是实际函数执行，不用虚拟时间模拟耗时。

## 判断与反证

连接生命周期确实有本地成本，但约1毫秒单次开销不支持把它认定为秒级卡顿主因。不能将对照比值称为聊天提速倍数。无并发、锁竞争或真实Run全链路；生产可能存在更重尾部。减少检查会影响持久取消可见性，复用连接增加线程归属/事务快照管理成本，当前不实施这两项产品改造。

后续需要观察每个任务实际checkpoint次数及阶段耗时，才能估算累计贡献；若绝大多数时间在模型/外部工具，应优先优化对应链路。77轮已于11-21上线、422合同通过的状态来自该任务记录，本轮不重复发布。78监督器观测已上线，79有设计/测试但尚无本轮核实的发布回执；不干预共享修改。

## CI接续与限制

重跑首次3失败3通过，原因是沙箱阻止Git Bash创建Windows命名对象，runner未执行；三个预期失败用例的通过也不算有效。原报告见[ci.xml](evidence/agent-review-20261123/ci.xml)。先补设计，再为每个用例增加runner实际输出标记校验，拒绝把基础设施失败当行为通过。正常审批下重跑 **6项全部通过，2.35秒**，见[ci-approved.xml](evidence/agent-review-20261123/ci-approved.xml)，命令与首次相同但basetemp后缀为-approved、XML为ci-approved.xml。

CI修复及本轮测试补强仍为本地改动，没有推送或远端Actions验收；本轮不把共享工作区多项未提交的产品改动一并推送。完整实测性能排序及未上线槽位修复仍不能称完成。benchmark脚本py_compile及PROJECT_MEMORY的diff空白检查通过。

本轮回退只删除benchmark脚本、对应设计/操作/证据与记忆索引，不覆盖其他线程的代码。产品参数/运行行为没有改变。
