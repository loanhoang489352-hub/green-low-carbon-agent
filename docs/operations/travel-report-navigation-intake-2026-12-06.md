# 报告目录与出行问询修复记录

2026-12-06。设计见 ../design/travel-report-navigation-intake-2026-12-06.md。沿用前端skill。用户截图中的目录在srcdoc iframe中解析相对hash时可能加载父App；旧发布源在新增实际点击测试中首次目录操作后报告标题等待30秒超时，复现报告消失。行程目录还指向没有生成的journeys/evidence区块。core首次问询遇到days直接return None，是已给天数仍缺日期/出发地却直接成稿的确定原因。

实现：报告预览改为独立Blob文档，保持空sandbox、CSP与无脚本，卸载时释放URL；目录按实际类型和章节生成，行程交通/证据仍在逐日分段详情；版本?v=20261206.3。移除days跳过采集，只在明确跳过或已有方案等既有边界不问，避免重复询问已给天数。

验证：69项问询/报告资源测试通过，56项上下文与旅行回归通过，22项报告合同通过。原问询断言要求旧的天数直出行为，更新为先问日期且明确跳过能生成方案；不是隐藏失败。新增真实浏览器逐个点击目录，覆盖同页报告保留和行程只暴露真实目标；1440/1280/390/360共56项通过，冻结候选也56项通过；合成截图 .dev-run/travel-report-20261115/，目视核查移动展开报告。git diff --check目标无错误。无真实账号对话或模型服务调用；非自然人效果评估。

发布候选848文件，三目标core/report/index，845非目标不变；18库备份检查完成、预检通过。脚本 scripts/publish_travel_report_navigation.py；证据 .dev-run/travel-report-navigation-20261206/。首次发布新服务本地ready，但隧道connecting、公网ready一度530；发布器仍在等待，最终状态见后续记录，不能把本地就绪当上线成功。

## 最终发布状态

隧道重连后发布器连续公网就绪检查通过，status=published；新run 1531697a5c334873a4fd0c5fd23fc11b，rollback_starts=0。公网报告脚本字节SHA匹配，带版本首页逐字文本匹配，ready HTTP200。原530为本轮实际暂态，未隐藏。18库备份与三目标旧源/manifest均保留；仅本发布仍当前且无在途任务时可 `python scripts/publish_travel_report_navigation.py rollback`。已下载的旧静态HTML不自动变更；新生成预览与下载生效。本次修复城市行程首次已知天数的问询短路，景区专用流程和已有方案更新保持既有边界，不宣称所有场景都新增确认页。
