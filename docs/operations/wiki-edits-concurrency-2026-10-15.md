# Wiki 更正、本人接口与画像并发收尾记录

日期：2026-10-15。状态：本地实现、隔离数据验证完成，交主智能体集成；本协作任务未部署、未启用生产Wiki、未修改生产数据库。

## 对应方案与实际改动

- [画像Wiki整体方案](../design/profile-llm-wiki-implementation.md)：固定页面、手写说明、pending更正、确认/CAS回写、本人API。
- [画像并发收尾方案](../design/wiki-profile-concurrency-2026-10-15.md)：先记录代码证据和方法后实施，不只在Wiki确认入口加锁。
- `wiki_edits.py`：固定字段与类型/枚举/范围限制；同内容hash幂等；手写JSON仅创建pending；用户确认时`BEGIN IMMEDIATE`读取当前事实、比较修订、同事务写JSON/图谱/证据并标记建议。旧修订409；跨用户404；null明确清除；失败不承认成功。
- `routers/wiki.py`：10条接口均要求登录身份；本人页面/状态/检索/同步/建议/补充说明；不接受用户路径或服务器目录。更正schema附中文标签、当前值；补充说明按hash CAS，避免覆盖本地Obsidian编辑。
- `routers/__init__.py`：Wiki精确路由在旧`GET ^/api/profile/`前注册，防被画像GET前缀抢走。现有公网网关未拦截这些本人路由，保留鉴权。
- `UserProfileManager.mutate_profile()`：短事务内读最新JSON，纯本地回调修改，图谱与JSON一起提交；失败回滚。管理器各主要写途径改为该原语，增量统计不再覆盖画像。所有查询读当前DB并返回独立对象；普通get不重写graph、不占写锁。
- 显式聊天挖掘、渐进问卷、推测兴趣、家庭确认/问询状态只提交本轮操作，在事务内合并最新资料。旧的列表/None语义保留，不凭重复话题确认个人事实。
- `profile_mining_skill._write_to_graph()`旧辅助路径只在最新graph合并候选；家庭快照从最新主事实resolve，不把模型/正则候选直接写成计算输入。
- `/api/user/update`明确patch保留；包含graph/统计/身份/时间等元数据的整本回显必须带`base_revision`并在事务内CAS，且不回写服务元数据。旧整本快照不得无修订覆盖事实。
- Wiki月水费上限统一规划器的1000元；超大整数、NaN等输入返回校验错误。显式清除列表在主画像保留None标记，家庭派生快照使用空列表；即使快照刷新失败，下次resolve仍不能用旧设备/旧问询状态回填。

## API契约示例（合成值）

本人更正分两步，所有调用需`Authorization: Bearer <本人的会话令牌>`。示例不包含真实令牌或账号。

```json
POST /api/profile/wiki/proposals
{"base_revision":"从本人status读取的64位修订号","changes":{"home_energy.family_size":4,"preferences.response_length":"short"}}
```

返回`{ok, proposal, created}`，其中proposal含`id,status,before,old_values,changes,base_revision,origin`；这一步不改变主画像。

```json
POST /api/profile/wiki/proposals/apply
{"id":"上一响应的32位建议ID"}
```

成功返回`{ok:true,proposal,status:"applied",profile_revision,warnings}`。旧版本为标准`APIError`409，`error.message`提示重新加载，`error.current_revision`给出当前版本。其他人的建议返回404。拒绝用`/api/profile/wiki/proposals/reject`。

`GET /api/profile/wiki/status`返回`editable_fields`，每项包含`name/field/label/type/validation_type/nullable/current_value`，并按类型提供`min/max/options`；仅当前账号的数据。类型为`number|string|boolean|array`。

## 真实验证

最终在独立DATA_DIR与独立临时目录中运行：

```powershell
$env:DATA_DIR='D:\green-agent\.dev-run\wiki-atomic-isolated-data-20261015'
$env:TEMP='D:\green-agent\.dev-run\wiki-atomic-temp-20261015'
$env:TMP=$env:TEMP
$env:LLM_MOCK='true'
.\.venv\Scripts\python.exe -m pytest tests/test_profile_atomic_writes.py tests/test_wiki_edits.py tests/test_wiki_api.py tests/test_profile_domains.py tests/test_energy_personalization.py tests/test_energy_intake_persistence.py tests/test_structured_profile_graph.py tests/test_beta_integration.py tests/test_p4c_profile_graph.py tests/test_profile_mining.py -q --basetemp=.dev-run/wiki-atomic-isolated-pytest
```

结果：**170 passed，4条已有`datetime.utcnow()`弃用警告，17.09秒**。没有在此测试组调用真实LLM或测试真实用户对话；不声称全仓库套件通过。

其中新并发组17例使用真实隔离SQLite：8种操作先读取旧画像，事件屏障等待Wiki确认人数4后才继续；统计/对话计数/学习/问卷/家庭确认/问询/其他域自报都保留人数4。另有两管理器80个并发计数不丢增量、graph失败回滚、旧SQL计数/时间不被归零、返回值被修改不污染事实、通用递归patch保留兄弟字段、只读get不触发graph.sync、旧快照API409、旧挖掘候选不成为家庭计算事实。

Wiki组覆盖全部匿名401、他人建议404、token覆盖伪造body身份、固定页面路径穿越拒绝、重复扫描幂等、确认前不改DB、两个同base建议只有一个可应用、旧revision409、graph失败回滚、手写notes并发409、null清问询和旧家庭快照、防大整数溢出及水费边界。

两个旧测试double增加`mutate_profile`契约；一个旧图谱测试原来假定整表永远只有家庭两条证据，改为“读取前后完整计数不变且家庭指定字段仍恰好两条”，适配既有分域投影并继续验证幂等性。

早期扩大回归时未显式设置DATA_DIR，部分planner/旧mining测试使用了开发`data`目录；固定测试UID重复运行导致4条“实际保存条数”断言失败，默认sandbox临时目录还出现一次清理权限错误。没有清理或回滚未知开发数据；生产`data-prod`未触及。随后改为上述全新隔离目录复验170条全部通过，后续应沿用隔离配置。

## 文件清单与交接

本协作任务新增runtime：`src/user_profile/wiki_edits.py`、`src/server/routers/wiki.py`。

修改runtime：`src/server/routers/__init__.py`、`src/user_profile/user_profile.py`、`src/user_profile/conversation_facts.py`、`src/user_profile/inferred_updates.py`、`src/user_profile/onboarding.py`、`src/agent/energy/personalization.py`、`src/agent/skills/profile_mining_skill.py`、`src/server/routers/onboarding.py`。

新增测试：`tests/test_wiki_edits.py`、`tests/test_wiki_api.py`、`tests/test_profile_atomic_writes.py`。调整已有double/幂等断言：`tests/test_energy_personalization.py`、`tests/test_beta_integration.py`、`tests/test_structured_profile_graph.py`。

新增设计/本记录与`docs/PROJECT_MEMORY.md`索引。`.dev-run/refactor_wiki_profile_writes.py`、`.dev-run/refactor_wiki_profile_operations.py`是已执行的局部迁移工具，只作本地实施留痕，不作为运行时发布文件。

主智能体仍需集成core兴趣列表合并和graph节点旧eco更新；相关位置已交接，不能仅据本记录声称这些其他归属已完成。前端、真实模型总结、Obsidian生产启用和固定公网验收由整体任务后续记录。此处没有真实模型验证和发布成功声明。

## 回退与局限

没有新增主画像表结构迁移。回退代码不得把画像数据库恢复到旧事实，也不删除用户手写Markdown。独立Wiki建议表/索引属于派生状态；人工确认过的主事实仍保留。关闭Wiki特性仍使用SQLite事实。

通用`update_profile`明示同字段patch仍可按提交顺序覆盖，无法从任意旧字典推断用户真正想改什么；内部主路径须用操作回调或CAS。单机SQLite仍为单写者，短事务一致性不是分布式吞吐保证。家庭快照/Wiki文件是在主事务后刷新，失败给出诊断并依靠后续重试；当前事实优先，不能回填旧快照。普通get对真正不存在的用户仍沿用仅不存在时创建的历史契约。
