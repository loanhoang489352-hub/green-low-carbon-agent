# 工具真实在途资源、快照与合并回归：loop37

2026-11-04，Asia/Shanghai。局部已设计、已实现、隔离候选验证完成；未独立审阅、未部署。11项未完成，automation保持ACTIVE。[设计](../design/agent-tool-resource-accounting-loop37.md)、[结果](evidence/architecture-loop37/cycle37-result.json)。

## 实际范围

BoundedToolRuntime绑定Run时，占真实槽后登记工具资源，提交失败或真实future完成时只减一次并归槽。调用方超时/取消/父deadline不提前归槽/减数或future.cancel；迟到完成函数不写journal、任务、观测、产物或STM。无Run保持原调用路径，不创建预算。RunBudget新增锁保护tool_in_flight及固定bound_tool_runtime_futures范围，逻辑tool_calls/模型/provider计数不重复收费，原上限/参数和等待切片不变。

RuntimeLimit的may_still_run现在包括实际仍占用的工具future，保原JobCancelled类型和停止优先级。RunBudget.summary与journal一致标snapshot_creation；journal是终结时固定快照，迟到完成只把原内存预算降到0，不覆写已存1。未知scope、bool/负数等不新增可信工具计数；不是查询时的实时状态或所有直接socket/SDK计数。原取消端口underlying_calls_stopped=null保持，不冒称强杀或回滚已提交产物，无schema迁移。

第三个产品routing/router.py修复此前用户出行改动合并后发现的Jev兼容回归：完整明确起终点且无注入需求模型时沿既有_jev(expected)端口，保原开关/模型/阈值与冲突回退，刷新真实诊断；单目的地继续确定性且零Jev。没有启用或改变生产Jev配置。本地修复未发布到线上，不把用户此前7源/单HTML发布等同本轮66源已部署。

## 失败与验证

- 修前2反例真失败：等待超时但worker未结束时无实际资源数；父deadline在工具仍阻塞时错误may_still_run=false。初2实现通过，扩展22通过，再加正常城市入口后23通过。
- 首累计2174项在约31%时发现原正常公交命令回放等式失败，主动停止、不计整套通过；核对无遗留测试子进程。冻结产品/测试/manifest，原断言单独1真失败。原因是时点标记仅journal有、首次响应没有；统一summary/journal的snapshot_creation，不删新字段或放宽原等式。随后23专项加原反例24通过。
- 首完整累计2174项为2168通过/2失败/4旧跳过，99警告，359.52秒。其一原loop13缺起点夹具与用户已经批准的默认当前位置合同冲突；其二新直接路线分流跳过了原完整路线Jev expected合同。保XML和旧测试。仅迁移前者的单目的地分支：仍partial、逻辑工具1次、真实前置定位守卫PRECISE_LOCATION_REQUIRED、0路线provider；家/缺终点/双缺仍保原0工具factory断言，不减覆盖。35用户新出行合同继续覆盖有效/无/过期定位和本轮GPS。
- 第三源冻结原始SHA不等，核对仅CRLF/LF，root旧router与release规范文本/AST相同，保两SHA。关联84项首次83过1缺routing.applied；补真实诊断复制后**84/84通过**，其中**24本轮专项**，不重复相加。旧trace断言不改，单目的地零Jev另验跳过原因，Jev请求均既有合成MockTransport。
- 最终命令：`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop37/run_candidate.py`。最新实际release基线**66源（36新增含2evaluation）/78模块2175项=2171通过4旧跳过，99次既有utcnow警告，控制台352.11秒/XML352.041秒**。从最终XML提取**438项相关**，不另跑/重复相加；loop新增累计1310。18项原页面函数/全inline语法检查通过；不当浏览器布局验收。
- 8类39基础合同通过，计数11模型/10工具admission及65受控transport，**release_eligible=false**。root自检不是独立质量审阅，不以用例数当真实推荐收益、模型质量或自然人实测。

专项使用实际线程池/Future、隔离SQLite/lease、Event屏障和finally释放/join；覆盖成功/异常/native TimeoutError/BaseException、登记/提交失败、容量拒绝、重复callback、同Run双worker、unbound、负数防护及严格终结筛选。正常城市增强入口在受控地点HTTP阻塞时持久化取消，journal/command cancelled、无观测/final/STM，终结快照资源1；真实释放后内存0、终态journal完全不变、无迟到产物。没有真实模型或地图调用。

最终累计触发一次30秒faulthandler，栈在基础任务source_binding读取文件处，随后继续通过；完整日志保留，不把阈值栈当失败或生产磁盘根因。旧async首次挂起、浏览器鉴权异常及公网间歇故障仍按原记录保留，未借本轮宣称解决。

证据：[修前2失败](evidence/architecture-loop37/baseline-tests.xml)、[回放1失败](evidence/architecture-loop37/snapshot-consistency-counterexample.xml)、[首完整2失败](evidence/architecture-loop37/pre-integration-candidate-tests.xml)、[最终关联84](evidence/architecture-loop37/final-integration-focused-tests.xml)、[最终累计](evidence/architecture-loop37/candidate-tests.xml)、[相关438](evidence/architecture-loop37/related-from-candidate.xml)、[SHA/AST兼容](evidence/architecture-loop37/compatibility-check.json)、[基础门禁](evidence/architecture-loop37/task-gate-report.json)。

## 基线、部署与回退

从11月3日七源出行修复和11月4日单HTML发布后的实际release重建，不沿用旧release SHA。两工具输入匹配loop36，额外router冻结自当前release等价文本；其他63当前累计来源保持。相对loop36的5项插队变化（core/demand/travel state/route_handler/index）逐项列明；限定AST及三产品diff核对，root其他dirty政策、因子、KB不混入。新35出行合同与原18连接检查同时保留。

本轮**无生产迁移/发布/重启/账号或数据写入**。生产manifest/源及受保护配置SHA、原app28480/监督器13132/隧道37180/run_id/计数3和25保持，固定greenagent.top/data-prod/8001/命名网络不变。重启3/3耗尽，未来加载须新的具体批准，不能改计数或stop/start绕过；不为尚未满足质量门禁的整包候选请求笼统批准。

回退本轮两工具源至冻结loop36、router至本轮冻结文件；测试夹具可随旧默认合同回退，不删数据库/取消意图/历史或用户状态，不回滚已提交产物。Jev兼容修复仍仅本地，生产配置保持。后续可准备独立限定补丁并完成具体发布验收后按受管加载约束处理。

完整恢复/保留/跨库交付、画像/旅行/组合模型的其他范围、独立质量、检索/Jev20题先审、真实服务新载荷/预算及自然人测量仍未完成。地图仍待安全控制台上下文，未重试或换通道绕过此前URL安全中断。旧4次真实模型额度未复用；11项与心跳继续ACTIVE。
