# 第49轮：明确澄清轮次以waiting_user封存

2026-11-06，Asia/Shanghai。按[设计](../design/agent-waiting-user-run-loop49.md)续接第48轮。**九源已实现并完成本地相关验证；工作区补充157通过，实际release基线候选514通过、3原有跳过；未部署。11项与automation仍ACTIVE。**

## 实际行为与范围

共享core明确进入`demand.act=clarify`时，保存的补充问题现在使本轮Run/command成为`waiting_user`，trace显示“等待补充信息”。不再把这个明确澄清分支的执行完成等同于规划完成。取消是完成取消确认，普通问答仍沿原规则；问号、旧expected_slot或模型文本不能隐式标等待。

此状态是**当前调用已封存的终态**：问题成功保存，worker/账户槽在实际退出后可回收。它不是继续占用执行资源的任务，也不自动续跑旧Run。后续明确用户输入以新command和新Run继续原会话/任务机制，旧编号重放只返回原问题；新任务不被旧回执倒退覆盖。本轮没有增加等待问题与后来解决轮次的关联记录。

只改九个产品源：core、run_context、run_journal、commands、run_cancellation、travel/public_plan、travel/observation_comparison及两份前端index/chat-commands。journal的终态、步骤状态及成功finish事务接受waiting_user，但仍在同一事务校验running/owner/取消；旧owner晚回调、再次finish、已结束Run新增取消均不能借等待绕过原守卫。

command完成、已存产物校验、冷只读查询及缺回执修复都识别waiting_user；原归属、marker、hash和Run状态检查保持，坏归档/身份不符仍拒绝。比较接口只扩状态白名单，没有最终快照就如实没有快照。前端恢复只打开已有历史、结算旧编号，不重发业务请求或把waiting当pending；停止旧Run回执能识别not_running/waiting_user。sessionStorage字段、定位、候选确认、地图几何与codec/哈希不改。

完成意向与提交证明分开：mark只标明确请求输入；scoped出口要求conversation_commit.saved严格True才允许封存waiting，缺失/非True降partial，原命令保存失败仍失败。画像/模型/保存失败不被等待覆盖。没有DDL或生产迁移，但新枚举是语义协议变化；旧读取者不能仅因表结构一样就当兼容。

这只是明确共享clarify分支的首切片。家庭补数、领域候选确认、其他提示、完整等待类型及解决关联尚未完成；不回填旧done/partial，也不声称所有用户补充场景已经覆盖。

## 修前失败与验证

命令：`.venv/Scripts/python.exe -X utf8 .dev-run/architecture-loop49/run_tests.py <模式>`。每模式独立合成DATA_DIR/空ENV_FILE，离线/规则配置及受控模型、地图响应；审计禁止非回环连接。候选相关回归按正常自动审批开放本机合成HTTP/Windows回环，不读取生产会话或执行真实模型/地图请求。

| 阶段 | 实际结果 |
|---|---|
| root-baseline | 2个真实修前失败：实际GreenAgent明确clarify仍记done；journal拒绝waiting终态 |
| initial-root-focused | 359通过、3原有跳过；当时新合同2项，尚未补缺保存回执守卫 |
| initial-root-extra | 155通过、1旧状态期望失败；原用例名含navigation，实际understanding.act是clarify |
| root-commit-baseline | 1真实反例失败：缺成功保存回执仍可被scoped出口封存waiting |
| root-extra | 最终27新+130旧投影合同，157通过、0失败/跳过，175.87秒 |
| candidate-focused | 514 passed, 3 skipped, 3 warnings in 407.70s (0:06:47) |

27项新合同包括实际增强入口、同编号原问题重放/改内容拒绝/新编号新Run、独立Python进程无agent初始化的只读恢复、SQL authorizer禁止写入、归属隔离、缺回执修复、坏hash拒绝、保存/画像失败优先级、取消与封存事务、旧回调晚写拒绝、无快照比较，以及JSON/SSE/jobs三入口。jobs的transport done仍可携带业务waiting，实际退出后容量可再用；没有将传输完成改为悬挂请求。

其中8项以原生Node VM执行实际恢复函数、trace函数和ChatCommands：waiting/done/partial打开历史而不取请求体或重发，pending/缺结果/身份变化拒绝错误恢复，等待trace与旧Run取消回执正确识别。这是受控UI逻辑验证，不冒称真实浏览器、定位或地图安全控制台验收。

仅修正一份旧测试的两处语义断言：原“第1天怎么安排”输入实际进入clarify，新增明确act断言并将Run期望从done改waiting_user；“没有新最终快照、没有额外模型/地图请求”断言原样保留。旧测试和失败XML/log均保存，不把该用例冒称完成导航。其他13份相关旧测试保持原字节。最初2失败、缺回执1失败和旧期望1失败均不删除。首次扩大回归的XML/log保留，其boundary JSON被最终同模式运行覆盖，未重建或冒称原审计文件仍在。

## 本地候选、生产边界与证据

以第47轮实际release `20261013-002655-93aa2b` / 当前manifest构建隔离累计测试候选，排除data/reports/logs/DB/.env，覆盖73个已跟踪架构源；本轮九源变化，其他64源保持。第48轮provider/tool出口修复作为既有源承接。持久执行器候选main不包含仅适用于旧执行器的第47轮两处启动拒绝块，去掉这两块后与root main的逆AST严格相同；生产main/拒绝helper保持。候选release_eligible=false，不是九源可直接复制上生产。

最终候选517项=514通过、3原有真实Jev服务opt-in跳过；没有取得新载荷/预算就不启用真实验收。原3项utcnow警告保留。工作区157与候选中的同合同是两个源范围复核，不相加当独立样本；先前359通过是补缺保存回执守卫前的阶段结果，最终候选覆盖全部相关集合。候选本机回环15次、非回环尝试0，最终工作区补充回环0/非回环0；真实模型/地图请求0，不作为语义质量或推荐收益证据。

已核对73源候选/root绑定、本轮九改及其余64源、13份旧测试及唯一旧测试两行语义修正；第48轮provider/tool源保持。第47轮666非目标opaque指纹、两目标与manifest、第46轮取消两源、5保护文件SHA全部保持。只读当前状态文件的所选run/三身份/计数2/0与承接第48轮的基线一致；没有新活性或监听族证明。无生产服务请求、数据迁移、发布、进程控制或新维护；原域名/data-prod/8001/命名网络保持。

49个证据文件逐项SHA核验，见[清单](evidence/architecture-loop49/evidence-manifest.json)、[结果](evidence/architecture-loop49/cycle49-result.json)、[产品差异](evidence/architecture-loop49/candidate-changes.diff)与[唯一旧测试修正](evidence/architecture-loop49/old-test-adjustment.diff)。白名单封存真实失败/阶段与最终XML/log、边界、源/前源和测试/构建/核验脚本，没有DB、.env、raw生产manifest、生产日志、真实对话/定位或私有产物。

## 回退与下一步

本地回退只能核对本轮当前SHA后恢复九源before及该一份旧测试，保护其他dirty。不能把含waiting_user记录的库自动交给旧读取者；本轮测试库隔离，生产没有此新增状态记录。

当前server计数2/3，仅余一次应用加载，不能同时预留发布与回退；没有扩大旧D2授权、重置计数或重开维护。下一步继续其他明确等待类型、任务/版本关联及队列/恢复/保留/跨库验收，并完成受管停写、目标协议与依赖闭包、独立任务质量后形成具体可审阅发布候选。检索/Jev先审、新真实载荷/预算、地图安全上下文和自然人实测依赖保留。未将局部合同数量解释为11项完成、推荐收益或真实模型服务验收。
