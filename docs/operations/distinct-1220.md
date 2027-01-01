# 2026-12-20 景点重复原因、回放与发布

[设计](../design/distinct-1220.md) · [全量汇总](../research/distinct-1220/history.json) · [验证清单](../research/distinct-1220/checks.json)
在项目根用 python docs/research/distinct-1220/audit.py 对生产现存 SQLite 只读逐条统计。129 个会话 996 条消息，关键词命中 244 条，不代表全是旅游需求。144 个状态与 399 次流运行是交叉来源，不加到消息数。对标记 stop 的响应取第一待选站，73 轮中零项 1 轮、一项 51 轮、两项 16 轮、三项 5 轮；多项中重复 ID 为零、完全同名 3 轮、按粗略名称词干只有一种的 4 轮，后两者可能重叠。最近一次 12 月 18 日 12:00，早于 door 版本，无法据此断言该版本发生率。未导出私聊、用户定位或密钥。

地图同一地点可有多个 ID，初始候选直接继承消歧数组，另一站重新检索时缺少之前备选记录。journey.py 按同城标准名、主体、父 ID、精确同坐标合并发现候选，用当前任务内分站指纹排除其他站展示过的地点，保留原排序与请求预算，从当轮已查地图回应补充合格地点，指定地点单独核对地址。handler.py 文案取实际可选项，selection.py 防止提交已过滤的主点。travel-map.js 空候选不重新显示主点，旧快照仅收合同名同地址的重复项，index.html 更新缓存版本。用户已选记录和旧对话不改写。启发式可能误合并同名异址或遗漏无公共标记的异名地点，地图结果不足时仍可能仅有一项。

将 PYTHONPATH 分别指向基线及候选隔离副本的 src，用 python docs/research/distinct-1220/replay.py 同输入模拟。基线第一日 6 条，次日 8 条且与第一日重复 6 条。新版第一日 3 项，次日另 3 项。非真实服务测量，不能推断用户收益。
python scripts/publish_distinct_20261220.py build，隔离镜像、空环境文件、独立 DATA_DIR、LLM_MOCK=true、JEV_ROUTING_MODE=off，python -m pytest 运行 checks.json 的 groups 参数 -q --tb=short 共 387 项通过。额外合跑 tests/test_complete_repair_20261031.py，去重后总计 408 项，406 通过，2 失败。旧 release 镜像独立复跑相同两项亦失败，分别为舒适偏好的变体排除断言（夹具缺 mutate_profile）与未确认草案直接取得报告 URL 的旧断言，未改节能流程，需单独核查。9 套 node tests/对应名称.cjs 通过。保留原有 utcnow 弃用警告及 tracker.py 的 finally 返回警告。
基线 20261220-035403-95f024，备份 .dev-run/distinct-1220/before，python scripts/publish_distinct_20261220.py apply 备份并核验 24 库，已发布 20261220-041202-f48e1b，清单 SHA256 28e7a313a383337a436023ea759020b6772e01d5a8765958512549eef01532f7，665 个文件核对，660 不变。受管服务和隧道重启计数 0。在 .dev-run/distinct-1220 执行 node load-three.cjs live.json 和 node check-live.cjs，首页本机、公网手机和桌面均可输入，32 项通过。未在线发消息，下一步观察新自然选点。回退命令 python scripts/publish_distinct_20261220.py rollback。
