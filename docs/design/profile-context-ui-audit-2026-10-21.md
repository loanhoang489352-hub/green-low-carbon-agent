# 画像实时更新与会话上下文：前端／HTTP只读审计

日期：2026-10-21，Asia/Shanghai。状态：**已审查实际托管release，完成合成反例验证；未修改应用、生产数据、配置或部署。**

前置：[本次诊断方案](profile-context-incident-2026-10-21.md)、[项目长期记忆](../PROJECT_MEMORY.md)、[10月15日联合发布记录](../operations/wiki-and-multiturn-update-2026-10-15.md)。本子任务只读代码与运行目录元数据，没有读取任何用户原始聊天、画像、定位、密钥或生产数据库。用户截图对应的实际字段和会话是否受影响，由主调查独立核对；以下不能冒充截图的已证实根因。

## 1. 被审查版本与边界

`.public-run/release.json`和`state.json`指定：

- release：`.public-run/releases/20261013-002655-93aa2b`；生产数据为`data-prod`；聊天传输为`polling`。
- 文件夹名称含10月13日，但10月15日已向同目录发布后续文件，因此目录名不能代替代码版本。
- `web/index.html` SHA256：`97d2a33edc64a9abed2399717b115ca398d460596d27eb43828ac57deb2372a6`。
- `web/profile-wiki.js` SHA256：`068247688759bd5ded83ab0d7f57174ba3b94645d3b9d367ab7b3a2bcd3dce47`。

下文行号均相对上述release实读文件，非工作区候选文件。未以旧回归通过数代替本次反例验证，也未发送生产聊天请求。

## 2. 实际链路

### 2.1 登录身份与跨会话

`web/index.html:4167–4174`从当前站点localStorage取得session/account，`getAuthHeaders()`为聊天、画像、历史使用同一个Bearer来源。登录成功`4384–4406`用后端返回的`data.user_id`，区分账号ID与画像ID；首屏`checkAuthStatus():4178–4205`再次以有效会话返回的user_id修正本地标识，然后调用`loadProfile()`。

`server/identity.py:28–44`优先采用鉴权注入的`current_user.user_id`；`server/routers/chat.py:464–486`任务提交经同一入口解析身份，并检查指定历史会话的所有权。`server/routers/profile.py:36–43`画像GET直接用token身份，URL中的user_id不决定访问对象；Wiki `_owner()`也只认token。

因此目前没有代码依据把这次已登录场景直接归咎于“聊天用了account_id、画像用了user_id”。仍须由主调查验证实际登录映射；前端落盘标识本身不是身份证明。多标签页之间没有发现`storage`同步监听；另一页切换身份时，本页变量不会即时跟随，最终服务端鉴权仍约束账户，不能据此宣称串户已经发生。

### 2.2 新打开页面与手动历史恢复

`index.html:2431–2438`：长期用户标识可持久化，但`conversationId=null`、`_forceNewConversation=true`只驻留本页。`persistConversationId():3419–3424`删除旧localStorage会话ID，禁止自动接管旧任务。聊天请求`3198–3206`只发送本轮消息、conversation_id和必要的start_new，不在浏览器拼接“最近十轮”文本。

正常情况下，新开/刷新页面从空白会话开始，第一次请求显式`start_new=true`；选择历史`openConversation():3546–3587`才使用该历史ID。这符合既定产品要求，不应为解决忘记而静默改回自动恢复最近会话。跨会话应依赖已经提交的长期事实；会话上下文与画像持久化不能混为一谈。

### 2.3 后台聊天、轮询与提交时间

`pollChatJob():3049–3098`先POST任务，再按游标GET；运行时约1.5秒轮询，队列等待约2秒。POST不自动重提，获取已有job失败时恢复同一job，避免重复产生对话轮次。

`server/routers/chat.py:510–536`后台worker调用完整`agent.chat_enhanced()`后才返回结构化结果；`server/chat_jobs.py:246–256`在它返回后才将job标为done。GET的result是完成结果的深拷贝，不会在轮询中另开一次聊天，也没有看到为了轮询而重新分配用户ID。

API统一`server/app.py:218–228`带no-store/no-cache；前端poll、画像GET、Wiki请求也显式`cache:'no-store'`。目前没有证据指向HTTP缓存是主要原因。POST已收到202只表示任务进入运行，不能解释成事实已提交；done也不能证明任意一句自然语言都被成功提取，仍要看后端实际解析/早返分支。

### 2.4 画像读取与展示

`loadProfile():4996–5140`GET`/api/personalization/{userId}`；后端`get_personalization_context():user_profile.py:729–783`读取新鲜SQLite画像，返回`profile_summary`、`household_summary`、`domain_summary`等。`get_profile():290–307`当前确实从SQLite读取，不是无限期使用旧Python缓存。

家庭卡片`index.html:5101–5104`仅展示`ctx.household_summary.summary`一段文字。`agent/energy/personalization.py:30–59`生成这段摘要时只列人数、面积、城市、设备、月电费和关注领域数；不会逐项展示水费、气费、淋浴时长/流量、已采取和排除行动等所有已存字段。接口虽返回`known_fields`，此卡片未渲染。**卡片未显示某字段，不能据此认定字段没有存入画像。**

`profile_read_summary()`调用`resolve_profile()`时没有传家庭独立snapshot；这个画像页面主要显示主画像`behavior_profile.home_energy_usage`以及基础信息。若数据仅在独立家庭snapshot、未同步到主画像，卡片也可能缺项；本子任务未读生产数据，未断言实际存在该分裂。

### 2.5 事实提交、Wiki投影与异步总结

`remember_confirmed():personalization.py:136–188`通过`manager.mutate_profile()`写主画像字段、来源和`_intake`状态；`user_profile.py:309–354`使用短SQLite事务，commit完成后才返回。这个确认事实提交不是在Wiki总结队列里等待LLM。

Wiki检索`wiki_retrieval.py:213–227`会同步当前画像投影后取资料；`wiki_context.py:21–27`再排队总结。`wiki_synthesis.py:229–276`为单后台线程与默认64项队列，摘要可能queued/running/failed/capacity，不等于主画像未提交。手写补充/模型总结不能自动升级为数值计算事实。

Wiki前端`profile-wiki.js:46–64`展示分域总结真实状态，`74–82`的reload读取状态与页面列表；`107–116`打开时读取，`142–145`手动同步后读取。没有发现自动定时轮询或聊天完成后的Wiki状态订阅。已打开面板里的“排队”可以因界面未刷新而继续停留；手动同步只更新状态/导航，当前正文不会自动重新openPage。应把“主画像确认提交”“Wiki事实投影同步”“后台总结生成”分开提示。

## 3. 已确认的前端缺口

### F1：聊天完成不刷新画像卡片

`sendMessage()`成功末尾`index.html:3317–3358`更新气泡、统计和personalization指示；仅当`data.profile_updates`非空时显示“画像已更新”，**没有调用loadProfile()**。

实际触发刷新的是首屏鉴权、登录、切画像标签、问卷完成时标签正激活、Wiki更正确认等。若用户已在一处打开画像、再通过聊天或另一标签页改变事实，现存卡片不会自动变化。切回画像标签会重新GET，故这种情况更像展示未刷新，不能直接写成持久化失败。

同时，家庭规划/补问若干返回点`core.py`约1831、1859、2094、2160、2216仍返回`profile_updates={}`，即使前面发生确认写入也可能没有字段回执。这里只指出响应契约的静态缺口，实际哪一分支写入与本次消息是否匹配由后端审计确认。

### F2：同一token下旧画像响应能覆盖新响应——已合成复现

`loadProfile()`只比较请求开始时和响应后的sessionId，没有递增requestVersion或画像revision。两次同账号请求A、B重叠时，B先得到新值并渲染，A随后返回旧快照，仍通过session检查并覆盖界面。

原版函数在隔离Node VM中执行，合成DOM/fetch，无HTTP/数据库：

1. 同一个合成token调用两次loadProfile。
2. 先完成后发B，让卡片显示`SYNTHETIC_NEW`。
3. 再完成先发A，卡片被覆成`SYNTHETIC_OLD`。

结果：`newerRendered=true, olderOverwrote=true`。这证明代码允许该竞态，不证明用户当时实际遇到同一请求时序。

### F3：迟到历史可接管刚建立的新会话——已合成复现

`openConversation()`开始递增`historyRequestVersion`并检查session/version，但`startNewConversation():3449–3462`没有使在途历史请求失效。原版函数可按如下次序复现：

1. 点击一条历史，历史请求尚未返回；此时`_isSending=false`。
2. 点击新对话，conversationId变null，forceNew变true。
3. 先前历史返回，同session/version仍通过，conversationId又变旧历史ID，forceNew变false。

隔离VM结果：`blankAfterNew=true, historyTookOver=true`。这是一条可导致“以为新对话，随后又进入旧补问”的交互路径。不能据此认定当前截图就是此路径；需要真实会话序号与前端操作证据匹配。

相近风险是历史请求在途时开始发送：发送只检查`_isSending`，没有使历史请求失效；历史结果可能在发送期间改写聊天面板。需在同一修复中测试，而不是只修按钮文字。

### 目前已有防护与局限

换账号/退出`resetIdentityViews():4524–4544`递增identityEpoch和historyRequestVersion，中止聊天并清视图；聊天完成`3317`校验identityEpoch，历史`3558`校验token和requestVersion，Wiki对话维护epoch/pageVersion并中止旧请求。已有这些防护，不能概括为“完全没防迟到响应”。F2是同账号画像请求缺序号；F3是同账号新建/发送缺历史请求失效。

## 4. 下一步修复选项（未实施）

1. **完成回执与刷新契约**：聊天返回真实`profile_commit`状态、更新字段列表及revision；区分无新事实、解析待确认、同步已提交、提交失败、Wiki投影待同步、摘要排队。不能只由一个泛化的profile_updates对象宣称全画像完成。已在画像页时安全刷新，否则标记dirty，在下次打开刷新；网络失败不能抹掉已提交结果。
2. **请求序号**：loadProfile维护递增requestVersion，只有最新同身份请求允许渲染；可附后端revision进一步防止倒退。账号变化仍须保留已有epoch保护。
3. **导航竞态**：开始新会话、发送消息及变更历史目标时递增historyRequestVersion／取消在途历史请求；任何异步历史恢复必须重新检查导航代次及是否已有新轮发送，不得覆盖较新的意图。
4. **完整家庭字段视图**：显示已确认字段、来源、更新时间及未知/跳过状态，保留简短摘要但不让它代表全部存储。独立家庭snapshot与主画像不一致时应先修统一读写并可诊断，再进行卡片美化。
5. **Wiki状态更新**：面板打开时按有限频率或显式刷新读取状态，关闭/换号取消；显示事实投影与模型总结的不同完成时间。同步后重读当前选中页面，防止状态新、正文旧。

建议隔离验收最少覆盖：完成聊天后画像字段回执/刷新；相同token画像A/B逆序；历史在途后新建；历史在途后发送；换号迟到响应；打开Wiki后后台总结完成；一个仅在主画像中的非摘要字段可见。使用合成数据，不使用真实家庭字段作测试夹具。实施前由主任务将选择补入修复方案，本子任务没有擅自修改。

## 5. 实际验证方法与结果

只读检索使用`rg -n`及Python标准库按行读取release文件；文件哈希使用`Get-FileHash -Algorithm SHA256`。未导入可能初始化/迁移生产库的Python业务模块。

动态反例命令形式为PowerShell here-string传给`C:/Program Files/nodejs/node.exe -`。脚本用`fs.readFileSync`只读上述HTML，并将原版`loadProfile`（4996–5140）、`startNewConversation`（3449–3462）、`openConversation`（3546–3587）放进Node `vm`；DOM/fetch仅为合成stub，fetch Promise由脚本手动按相反顺序resolve。原函数没有改写；所有token、值与会话ID均是合成占位符。

实际进程exit0，输出：

```json
{"source":"release/web/index.html","execution":"unmodified selected functions in isolated Node VM; synthetic DOM/fetch; no HTTP or database","same_token_profile_race":{"newerRendered":true,"olderOverwrote":true},"new_conversation_history_race":{"blankAfterNew":true,"historyTookOver":true}}
```

这是前端函数级反例，不是真实浏览器全链路通过报告，也不是截图用户的因果结论。没有修改生产画像、会话、索引、模型参数、网络或托管服务；没有发布。主调查还需结合实际必要会话序列确认后端字段漏写/上下文问题，最终结论应与本文件区分。

## 6. 2026-10-22实施前增补：真实浏览器发现额外画像覆盖层

按[10月22日已授权实施方案](profile-context-implementation-2026-10-22.md)运行完整页面时，新回归发现`web/beta-features.js:167–215`再次包装`window.loadProfile`，先调用index内函数，继而GET `/api/profile/{id}`并`target.replaceChildren(panel)`。这会替换index家庭卡片；该包装未返回原结果，也没有身份/请求代次检查。10月21日函数级反例仍成立，但并未覆盖该第三层包装，故不能把它当作全页面链路验证。

在改变该脚本前，补充实施范围：只修改beta-features中的画像包装，保留领域总览但增加身份/代次检查，传播原loadProfile结果，在额外请求失败时保留基础家庭视图；领域总览与完整家庭字段、刷新状态应共同展示，不再无条件抹去。原beta文件先备份到10月22日基线；通过完整页面的合成API与真实隔离Edge回归验证，发布/回退清单增加此文件，不改变其他beta功能、后端或用户数据。
