# REA对照与遗留工具执行语义修复

2026-11-14。已实际运行REA 6.9.0/隔离Node24.22.1：公开参考pi-agent-core 0.73.1（npm gitHead781152fc24841dc54b22284514604048ebe5e2c9，MIT元数据）分析21文件、解析10个JS/声明文件、无解析失败。实际release前端两文件+审查package元数据分析3文件，仅解析travel-map.js；index.html作为元数据，不能认为其中内联脚本已审完。工具覆盖均partial/unknown，findings是语法观测数，非缺陷数。首沙盒自检拒绝访问保留，普通提权后分析成功。未执行参考agent或调用其模型。

结合源码阅读，参考agent-loop在LLM边界统一transformContext/convertToLlm，明确传递signal、区分steering与follow-up，错误/aborted会发终态事件。它本身不证明百轮长期记忆，也不保证工具真实可中断。现有项目有ContextPack、共同Run和预算，不复制一套平行执行框架。工作区历史改造未部署仍是重要差异，后续须限定依赖闭包验收。

此次独立缺陷位于遗留agent/tools/executor.py，属于人工对照检查确认，不冒称REA自动发现Python问题：返回ToolResult(success=False)仍写ToolStatus.SUCCESS；Future超时只结束等待，原线程可能继续运行，execute却自动重试，可能重叠执行同一工具并错误记attempts。修复为尊重ToolResult.success，timeout停止自动重试，尝试取消尚未开始Future，终态TIMEOUT且暴露outcome_unknown。普通异常重试保持。无法中止已运行Python线程，不宣称已取消其副作用。

先用隔离假工具/事件和真实线程池复现，再覆盖成功/显式失败/运行中超时/排队取消/普通异常重试。无生产库或外部服务；此遗留模块不是新共同执行Run的替代。先完成本地修复和实际release同源候选比较，不混入刚发布health/map批次。未部署状态明确记录，后续限定发布须校验调用者兼容及回退。

限定发布补充：实际release旧executor SHA为3600939e0e1359c0c30af62886625dd666e4bf11743efec7bf1a677b724ead5a，逐行diff仅本修复三方法。同步execute_sync也尊重success=false。五新增+旧工具合同回归后，单源+manifest备份/候选/全非目标冻结，确认当前run、身份及应用重载计数1，使用第二次受管应用重载，失败还原两文件并最多第三次回退加载，不重启监督器/隧道或重置计数。官网health/ready/map-config复核，不增加真实模型或SDK请求。加载失败或文件守卫失败则停止，保留未完成项。
