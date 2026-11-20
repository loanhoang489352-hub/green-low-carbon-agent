# 对话历史保留优化：实现与效果验收

日期：2026-11-07。对应[详细设计](../design/dialogue-history-preservation-2026-11-07.md)。用户明确要求设计、实施及正常/边界/异常测试。**已设计、已实现、已通过本地合成验收；未部署。**

## 实际变更

- STM把完整原文归档与50条热缓存分离。原JSON表/180天TTL/显式删除保持，无DDL；追加在BEGIN IMMEDIATE内读取最新归档、检查owner、提交原文与累计metadata，跨实例不再用旧cache覆盖他人已提交内容。事务成功后才刷新有界cache/工作窗口。
- owner绑定和旧persist辅助方法保留完整归档；首句标题取归档首句；旧assistant被热窗口淘汰后仍可附加唯一命令结果，并对附加容量做整笔拒绝。坏归档、owner冲突、不可编码内容、事务失败/容量溢出不覆盖旧原文，不报告保存成功。
- 新增owner限定、只读连接的归档读取接口和逻辑分页；missing/foreign同一固定错误，读错明确失败，返回新解析对象。复用现有显示侧16MiB边界；容量超限拒绝新保存而不删前文，不声称无限保留。
- core共享历史准备入口从完整当前会话归档取源，再沿原prepare_history压缩；基础chat也接同一入口。最近三轮、1600估算token预算、摘录选择规则/权重/正则未改，旧摘录继续标注为资料，不升级为确认画像或新请求。既有画像/task/Wiki/地图/领域合同保持。
- 旧已丢片段不伪补，累计message_count不充当现存原文条数。旧内存实现/无owner测试替身仍按旧窗口读取；新会话不自动载入旧任务。

仅两个产品源实际改动：src/memory/short_term.py 与 src/agent/core.py。新增 tests/test_dialogue_history_preservation.py；旧 test_p5g_short_term_db.py 仅增加归档完整断言及必要imports，原热窗口50条断言保留。567份其他既有源码/测试指纹保持。完整逆AST核对证明两源其他逻辑保留；回退副本在 .dev-run/dialogue-history-preservation-2026-11-07/before，未恢复其他dirty工作。

## 修前/修后效果

使用相同合成首句“不要骑行，预算限制50元，这是合成首轮信息。”及后续普通成对消息，分别执行冻结修前代码和当前代码。100/1000轮后另建STM实例读取归档，并实际调用共享历史准备方法；不用真实模型。

| 场景 | 修前原文条数 | 修后原文条数 | 修前首轮约束进入输入 | 修后首轮约束进入输入 | 修后冷加载热缓存 |
| --- | --- | --- | --- | --- | --- |
| 100轮/200消息 | 50 | 200 | 否 | 是 | 50 |
| 1000轮/2000消息 | 50 | 2000 | 否 | 是 | 50 |

修后工作窗口均10条，历史输入估算分别405/415 token，低于原1600预算。该结果证明归档保存、冷读和示例约束进入输入，**不证明任意语义事实召回率或真实模型回答正确率**。现有摘录预算仍可能省略其他信息，完整原文可另查。

1000轮修后归档224829字节；累计序列耗时2.6287秒，修前0.1806秒。此单次观察包含中途冷读/检查开销，不能当纯append延迟或普遍容量指标。兼容JSON重写有随历史增长的成本；本轮选择先修可靠性，未宣称性能加速或启用新性能阈值。逐消息表和完整数据库分页迁移留待独立设计。

## 测试及命令

工作目录 D:/green-agent，驱动 .dev-run/dialogue-history-preservation-2026-11-07/run_tests.py。环境DATA_DIR专属、空ENV_FILE、LLM_MOCK=true、离线模型下载；网络审计禁止外网/DNS，只有既有HTTP用例的随机回环端口可用。最终SQLite审计仅允许本轮专属目录/临时目录和内存库。

| 命令 | 实际结果 |
| --- | --- |
| `python -X utf8 .dev-run/dialogue-history-preservation-2026-11-07/run_tests.py before` | 2个真实修前反例均失败：落盘仅50条、首轮约束缺失；非导入失败 |
| `python -X utf8 .dev-run/dialogue-history-preservation-2026-11-07/run_tests.py new` | 最终55通过，无失败/跳过 |
| `python -X utf8 .dev-run/dialogue-history-preservation-2026-11-07/run_tests.py regression` | 最终258通过=55新增+203既有，无失败/跳过，32.93秒，4条既有警告，无原生异常输出 |
| `python -X utf8 .dev-run/dialogue-history-preservation-2026-11-07/build_candidate.py` | 基于实际release，仅移植本轮方法改动；共享方法修前AST相同，其他源复制原release；不是整包root候选 |
| `python -X utf8 .dev-run/dialogue-history-preservation-2026-11-07/run_tests.py candidate` | 52通过，3主动取消选择：两个root独有command-result协议用例及一个root独有冷展示API用例；实际release无这些接口，不假装已部署 |
| `python -X utf8 .dev-run/dialogue-history-preservation-2026-11-07/measure_effect.py` | 100/1000轮修前/修后对照通过，零模型/网络/生产库访问 |
| `python -X utf8 .dev-run/dialogue-history-preservation-2026-11-07/finalize.py` | XML、源范围逆AST、效果源SHA、候选字节SHA、生产保护指纹及42份证据校验通过 |

正常场景涵盖单轮/100/1000轮、中文/英文/emoji/多行、跨实例和独立进程、真实响应Context传递、公共显示投影、旧命令产物。边界涵盖1/2/49/50/51/52/200/2000条、空追加/大批量、分页及非法参数、容量恰好/超限、旧计数缺口、长文本尾部、更新更正和新会话。异常涵盖JSON/形状损坏、不可编码metadata、I/O失败、写入触发器回滚、读失败不可伪空、跨账号/过期owner、删除/TTL、两实例交错/并发写和附加溢出。

最终回归边界记录：外网尝试0、越出合成/临时目录的SQLite连接尝试0；测试Python子进程只用于冷读。HTTP仍走真实本地路由/身份/polling，外部模型和地图为受控替身。没有自然人数据、真实付费服务验收或浏览器布局实测。

## 失败留痕与验证修正

1. 首专项37过8失败：新用例对输入字典直接相等，遗漏既有写入自动补timestamp/metadata；补齐显式合成字段，未削弱归档/缓存断言。
2. 首回归246过2失败：冷进程被测试审计误拦，回环socket受沙箱10013阻止。按正常自动审批取得隔离回环测试执行权限，未改网络/生产服务。第二次252过2失败为Windows Popen审计事件executable=None/命令行字符串适配错误，修正测试工具。
3. 后续专项53过1失败为测试中import memory.consolidation覆盖同名memory夹具变量；改导入别名，不改产品。最终专项55全过。
4. 257及随后258个断言通过的回归日志包含startup-rag-rebuild线程在pyarrow导入期间的原生异常输出，不能作为最终干净验收。进一步确认既有调度注册用例实际启动后台任务；本轮不诊断生产依赖或冒称修好原生库。
5. 首次隔离调度使旧注册用例失败，证明夹具过宽；修为该用例保留真注册、仅替换无关启动重建/导出回调并在用例后停止测试调度器，其余用例不启动调度。未更改旧用例断言或生产调度代码。最终258全过且无原生异常标记，驱动新增该日志失效检查。原报告均保留。
6. 首release候选测试被root测试包导入路径影响，且实际release缺少新冷展示API；源绑定守卫拒绝该报告。改为候选目录内的相同测试副本，明确取消选择3个root-only用例，最终两个目标模块均绑定candidate路径后52通过。
7. 封存首检查发现候选构建器将规范化文本SHA误作Windows文件字节SHA；验证二者仅换行编码差异，补分别记录canonical_text_sha256/sha256，不改候选字节。重新封存通过。

这些失败/异常均是保留材料，最终通过数不包含原生异常报告或错误源绑定报告。普通警告为既有Python3.14/Pydantic兼容提示和datetime.utcnow弃用提示，不冒称依赖质量已整体验收。

## 发布、回退和剩余边界

- 本轮**未部署**。实际release及5项受保护配置/控制器合计674文件指纹保持；未读取生产对话数据库、迁移、重启/停止/维护、修复受管STATE或调用真实模型地图。既有受管STATE损坏/当前运行归属与加载预算未知仍待具体恢复，不能用历史PID/计数或旧D2同意绕过。
- 本地release基线候选只验证共享存储/上下文行为，release_eligible=false；root独有冷展示/命令协议不随发。旧writer仍会截断，因此未来上线/回退必须核对所有写者并备份归档，不能仅因JSON格式相同就恢复旧写法。
- 本地回退只恢复本轮before副本中的两源/一个旧测试，移除新增专项测试；不执行全工作区回滚。已丢原文能否恢复需另核对备份，不生成假历史。
- 未新增自动事实抽取/检索模型或排序；现有画像/task/Wiki字段版本、跨会话事实与完整旅行硬约束应用仍按架构台账推进，未将A01–A11标完成，automation ACTIVE。

证据：[总结果](evidence/dialogue-history-preservation-2026-11-07/result.json)、[效果对照](evidence/dialogue-history-preservation-2026-11-07/effect-result.json)、[最终回归XML](evidence/dialogue-history-preservation-2026-11-07/regression-tests.xml)、[SHA索引](evidence/dialogue-history-preservation-2026-11-07/sha256.json)。
