# 画像与会话前端修复专项记录

日期：2026-10-22。状态：**工作区已实现、指定合成回归通过；本协作子任务未发布。**主集成/发布状态以主任务后续记录为准。

依据：[已授权实施方案](../design/profile-context-implementation-2026-10-22.md)、[前端只读审计及10月22日增补](../design/profile-context-ui-audit-2026-10-21.md)。本次只修改前端与合成测试，不改core、后端接口、用户数据、DNS或托管进程。

## 实际变更

- `web/index.html`：聊天完成读取`data.personalization.profile_commit`的saved/failed状态，不再以旧`profile_updates`非空作为确认写入依据；随后重新读取画像。确认提交、显示读取和Wiki派生状态分开处理，保存成功不伪装成后台模型总结成功。
- 画像GET增加requestVersion、identityEpoch和session联合校验。新的完成轮次令旧画像请求失效，只有最新读取可更新值与revision属性；revision作为不透明修订标识，不进行错误的哈希大小比较。刷新失败保留已显示资料并说明读取失败。
- 新建会话、开始发送均使在途历史请求失效，保留原换号/退出中止与epoch防护。刷新仍从新会话开始，未恢复自动接管最近历史。
- 家庭画像读取后端`household_summary.fields`数组，显示已知值、单位、估计属性、来源、周期、观察/确认时间，保留0和false；没有新字段数组时兼容domain_summary。后端字段接口由其他协作任务实现，本任务消费并对齐，不自行修改后端。
- `web/profile-wiki.js`：确认事实投影与模型总结状态分别展示；打开面板后仅在有排队/运行/待同步状态时每4秒查询，最多15次，关闭/换号取消。当前阅读页面内容版本变化后重读，编辑笔记/更正/搜索时不覆盖草稿。状态请求有独立代次保护。
- `web/beta-features.js`：完整Edge验证发现其包装loadProfile后另取domain_summary并替换整个容器，原先只审index函数未覆盖这一层。先补设计并备份原文件，再将其改为有身份/代次校验的增补视图，传播基础读取结果、保留完整家庭卡片，领域总览也明确标出用户估计、周期与时间。没有更改其模型设置/问卷/政策/语音逻辑。

基线位于`.dev-run/profile-context-20261022/baseline/web/`。beta文件原本不在基线清单，实施前单独复制，原SHA256为`e9ceb12e472623d917a29613019900bde85b8ebbf2b7cbbadfc8b9f11a7e98ba`，已通知主集成将其加入manifest/发布清单。相对本次基线逻辑差异：index新增63/删除8行，Wiki新增68/删除20行，beta新增17/删除5行；不使用Git中较早未提交差异冒充本任务变更量。

## 实际验证

新增`tests/profile_context_ui_20261022.cjs`使用真实无头Edge加载完整当前页面及所有本地脚本；所有API均由测试合成夹具返回，不使用生产会话或数据库。为可重复验证轮询上限，测试只把4000ms Wiki计时器加速为100ms，保留真实请求、Promise时序、DOM与页面事件；这不是生产延迟测量。

实际命令（Node运行时与模块位置依本机）：

```powershell
$env:NODE_PATH='C:/Users/25034/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules'
& 'C:/Program Files/nodejs/node.exe' tests/profile_context_ui_20261022.cjs
& 'C:/Program Files/nodejs/node.exe' tests/profile_wiki_ui.cjs
& 'C:/Program Files/nodejs/node.exe' tests/chat_identity_race_ui.cjs
& 'C:/Program Files/nodejs/node.exe' tests/profile_ui_regression.cjs
```

结果：上述四个进程均**exit0**。新增完整UI回归9组通过：

1. 零值/否定值、约数/来源/周期/时间、转义与revision显示。
2. 同账号两个基础画像请求逆序返回，新值不会被旧值覆盖。
3. beta领域请求逆序返回也不能回滚，且不会抹掉完整家庭卡片。
4. 在途历史后点击新建，迟到历史不能接管新会话。
5. 在途历史后开始发送，迟到历史不能抹去本轮；空profile_updates但profile_commit=saved仍触发刷新。
6. profile_commit=failed不显示已保存。
7. Wiki后台状态完成后更新状态与已变当前页面，确认事实提示独立。
8. 有限自动轮询保留正在编辑的笔记，达到预算暂停，关闭后不再请求；无pageerror。
9. 390px手机视口无横向溢出；截图`tests/.artifacts/profile-context-20261022/profile-mobile.png`已目视检查字段和来源展示。

既有Wiki回归5组通过：查看检索/转义、笔记冲突保草稿、字段更正与确认、手机布局、退出/换号迟到隔离。既有身份回归通过历史列表、对话、画像迟到均不能回填其他身份。原Node画像回归的隔离harness增加新依赖函数/代次变量和dataset，原鉴权/转义/兼容/换号断言全部保留并通过。

另执行`.venv/Scripts/python.exe -m pytest tests/test_chat_session_ui.py -q`，结果为**1 skipped**，原因是该文件需要`RUN_BROWSER_TESTS=1`显式启用；不把skip当通过，也未据此宣称全仓回归完成。上述真实Node/Edge回归已独立执行。

初次Edge启动在沙箱内被Windows权限阻断，改为授权的独立无头Edge环境后执行。初次完整页面回归又发现beta覆盖层导致家庭字段被移除；保留完整脚本加载、补修该真实问题后重跑通过，没有屏蔽beta脚本来放宽测试。一次粗正则抽取脚本的语法检查误捕获HTML注释中示例script标记；定位后按实际主脚本检查，最终以完整真实浏览器执行和无pageerror为准。

## 子任务完成时文件指纹

- `web/index.html`：`a08ce7b03391ab2cb76474fe143808812b66ca9080bdeefa83053c259f82e51a`
- `web/profile-wiki.js`：`e42e73cdd988841db353197dd2c643b4f3a2aa188aae96a4b35ef3015f823fe1`
- `web/beta-features.js`：`0841594daf82e3c9e50e83203b91441902fa514120276c27f449c31963f58d09`
- `tests/profile_context_ui_20261022.cjs`：`7aa58ac237e207e53ed6649cbd1e4f16443dcec6405294afc815172be1320eef`
- `tests/profile_ui_regression.cjs`：`23dfaf02de3824d345b5f760ca51e5141c5914a0206f8dac9f418e91a76e93b2`

主集成如调整资源版本号，应记录其最终哈希，不用以上子任务指纹冒充实际发布文件。

## 边界、集成与回退

本验证使用合成API，证明浏览器契约与竞态修复，不证明真实自然语言抽取/事实写入/原目标恢复已全部成功；需主集成与后端隔离验证配合。未运行生产聊天或修改真实用户信息，未检查持续线上网络可靠性。

Wiki自动刷新最多约一分钟；超过预算后提示手动继续，不永久轮询。后台摘要不可用或校验拒绝仍可能保留旧总结状态，确认事实不会因此被标成丢失。这里只展示已提供的元数据，不将历史未确认值补标为真实确认。

待主集成用明确清单发布三项前端文件并检查资源路由/no-store及匿名公网。需要回退时恢复本次备份中的三项前端文件与对应manifest，按主发布流程重启应用；不回退发布后用户新写入事实或任务记录。本子任务没有部署、重启或修改总记忆索引。
