# 第62轮：命令首答与持久重放公开载荷一致性

日期：2026-11-14。状态：已设计、已实现、已本地验证；未部署。父任务负责第61轮候选移植与整体发布，本子任务没有修改其候选、共享项目记忆或逐项台账。

## 问题、证据与实际修改

依据[设计](../design/agent-command-public-payload-loop62-2026-11-14.md)，真实 `chat_enhanced` 路径先将回答和命令回执原子保存到STM，随后才加入 `profile_commit`、公开 `profile_updates.updated_fields` 和 `understanding`。首答含有这些字段，冻结回执不含，冷重放因而不一致。理解状态读取若在保存之后抛错，还会出现调用失败但STM已留“成功回答”的窗口。

仅将 `GreenAgent.chat_enhanced` 内上述业务字段的构造移到STM回执生成之前。保留已有understanding、不改变画像计算；对话实际保存回执、Run和command交付信息继续按既有时点设置。写入失败仍不发布成功回执。`commands.py` 本轮未改；核验时与备份SHA完全一致。除了 `chat_enhanced` 的方法体，其余core AST一致，限定diff见证据目录。

## 验证与失败留存

早期4项测试首先遇到owner租约默认临时目录权限而统一 `CommandUnavailable`，这是harness失败，未作为产品反例。将TEMP/TMP显式隔离到本轮目录后，修前4项产生真实功能失败：三种画像提交状态下首答/STM公开载荷不等，以及理解读取失败后留下两条消息。两份原始日志和XML均保留。

修后新增6项全部通过：saved、unchanged、含部分已提交字段的failed画像回执；现有understanding不覆盖；首答/持久回执/冷STM实例重放深比较；重放对象修改不污染冻结副本；理解读取异常和消息写失败均无成功回执。所有case的合成provider请求列表为空。

相关回归覆盖第55/56轮冷/活跃归档、故障门禁、第57轮STM同库原子回执和第8/9轮命令/恢复。系统解释器原运行160通过，1警告；按父任务要求使用生产 `.venv` 解释器再次对同一160项验证：**160通过，0失败、0跳过，1警告，pytest 31.49秒**。这是同组复验，不计320个独立用例。边界审计7781次合成SQLite连接、外部网络尝试0、数据库越界0。未读取生产库、启动监督器、变更生产依赖或调用真实模型/地图。

```powershell
$env:LOOP62_RESULT_PREFIX='venv-related'
.\.venv\Scripts\python.exe -X utf8 .dev-run/architecture-loop62/run_tests.py related
.\.venv\Scripts\python.exe -X utf8 .dev-run/architecture-loop62/verify.py
```

runner在运行前后核对core/commands/专项测试SHA。`verify.py`最后一次产物形成于第64轮并行终态修改前，commands的“保持”断言仅指本轮核验时点，不覆盖其他子任务之后的授权修改。

## 版本、回退与限制

- core前SHA：`4ac9d7e86506e94eb097fe8f3a334eb45dcd1395e8421049ea1a46dd9cc91a00`
- core后SHA：`30ab5a908f297713f1694062a014bc00254802af63764797e91e92bf4f603eab`
- commands核验时SHA：`74f598c70aac9f6c97ac8c0493b869ae2588ea9e654e76aca8a05ed2ed89f559`
- 新测试SHA：`7b1ea1f6cab95dd2018036665d00e60dfed4470176317daa9310d96599575d27`

备份在本轮隔离目录，公开证据为[结果与证据SHA](evidence/architecture-loop62/cycle62-result.json)、同目录限定diff/红绿XML/脱敏日志和边界审计。回退必须仅逆转所列方法差异，不能整文件覆盖其他dirty修改；回退会重新引入此处不一致，不作为推荐上线方案。

本次证明的是业务载荷在命令协议中的一致性；不证明任意模型回答质量、自然人收益，亦未解决Run/STM跨库原子性或Run journal与command终态之间的事务窗口。未新增schema、未改变模型/参数/排序。`release_eligible=false`，第61轮完整依赖候选及第64轮终态协调须各自验收后由主任务决定限定发布；11项整体仍未完成。
