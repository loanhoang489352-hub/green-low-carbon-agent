# 画像与多轮上下文修复：联合实施与发布记录

日期：2026-10-22。状态：**已实现、隔离验收并发布到固定域名**。授权来自用户“修复解决”及后续“继续”，实施前保存了[本次方案](../design/profile-context-implementation-2026-10-22.md)，诊断依据为[10月21日设计](../design/profile-context-repair-proposal-2026-10-21.md)。本记录不把工程测试称为真实对话总体正确率。

## 问题与最终行为

确认事实原本就同步提交，模型Wiki总结是异步派生，不能把所有体验问题归因异步。按截图必要近期数据所做的前次只读调查，已提供的家庭人数并未丢失；本次修复代码中真实存在的遗漏、重复问与显示问题。

- **事实与回执**：明确自述支持多个字段；大概、左右等近似数量保留estimated、来源、周期，Graph与Wiki不再强制升为精确事实。主画像提交后提供本轮字段及revision回执，失败单独报告。问卷也一次接住多个带标签的字段，裸数字只用于当前题。保留否定、假设、第三方、历史及非月度账单保护。
- **补问与方案**：从最新画像重算仍缺项，已知、未知或跳过项不反复排队。可用方案先返回，精算选填由“补充精算信息”开启；缺账单仍可先给不附个人节省数字的设备建议。极端值及精确量化守卫未关闭。必要人数/设备另行补充，不把八项选填都设成前置条件。
- **任务承接**：按账户+会话保存task_id、版本、原目标和顺序更新；补问结束、跳过及继续重放原目标。重放内容不再被当作本轮新事实覆盖最新画像。新会话隔离旧任务焦点；长期确认画像仍跨会话有效。
- **只看不存**：补齐聊天顶层及动态画像入口的委托级别保护。预览回答只作为本会话临时任务资料参与生成，不写入主画像、家庭快照或方案库；不会在问完后丢掉临时参数。会话消息本身仍遵循现有历史保存策略，这不是无痕聊天模式。
- **行程与导航**：一般多日行程不再被强制定位或短点到点解析阻断；中文逗号、多分句、家与当前位置分别处理。精确导航仍需真实起终点或用户授权坐标；家的地址不自动等同GPS。缺模型时给明示假设的骨架，不编造实时车次、票价和碳量。
- **页面**：聊天完成刷新画像，同账号请求代次与身份epoch防迟到回滚；新建/发送使旧历史请求失效。家庭信息展示完整字段、约数、来源、时间，以及未知/跳过状态，保留0和false。实际浏览器还发现beta包装层覆盖家庭卡片，已改为增补展示。Wiki确认投影与模型总结状态分别显示，打开时有限刷新，保留编辑草稿。

具体文件和子任务证据见[事实专项](profile-context-facts-2026-10-22.md)、[任务/出行专项](task-context-travel-2026-10-22.md)、[前端专项](profile-context-ui-update-2026-10-22.md)。最终23项运行文件及SHA256见[发布收据](evidence/profile-context-20261022/publication.json)。工作区原有大量未提交修改，本次使用明确文件基线备份，未执行reset/clean，也没有把更早的改动冒充本次新增。

## 隔离验证

环境为Windows、Python3.14.3、pytest9.1.1。DATA_DIR指向`.dev-run/profile-context-20261022/final-test-data2`，TMP/TEMP指向项目下独立目录；LLM_MOCK=true。各合成用户与SQLite夹具独立，不改生产用户资料。

最终相关联合组 **528项：525 passed、3 skipped、0 failure、0 error**，用时41.46秒；3项为既有未启用的Jev集成测试。20项warning来自现有utcnow弃用，不代表新功能失败。覆盖画像/图谱/Wiki/并发、上下文、补问、任务恢复、路由/出行边界和响应客户端隔离。本次新增Python用例82项（核心21、事实28、任务/解析33），已包含在联合组内，不与各子任务重叠计数。

复现命令为设置上述环境后，选取`tests/test_(profile|wiki|llm_wiki|structured_profile|multiturn|task_context|travel_request|context_compactor|chat_context|understanding|p4h_working|energy_(intake|personalization|fast_response|llm_budget)|travel_truthfulness|travel_weather|response_client)*.py`，执行`python -m pytest ... -q --basetemp=.dev-run/profile-context-20261022/pytest-final2 --junitxml=.dev-run/profile-context-20261022/final-tests.xml`。完整逐项名称和结果在[JUnit证据](evidence/profile-context-20261022/final-tests.xml)，不是全仓测试声明。

初次联合组514过、3跳过、3失败及1拆卸错误：一个测试使用沙箱系统临时目录被拒，改为显式项目TMP/TEMP；另外两个断言依赖旧system消息固定索引，保留真实user/assistant历史断言并增加任务system资料断言后通过。独立审查另发现预览顶层写入和预览参数收尾丢失，已修复并增加真实chat入口的四轮持久化回归，没有只用函数替身证明隐私保护。

最终完整本地页面在真实隔离无头Edge执行 **9组交互检查通过**，包括同账号两层画像逆序、历史迟到后新建/发送、空profile_updates但真实commit的刷新、保存失败提示、Wiki后台变化/限次轮询/草稿保护、390px布局、未知/跳过及安全转义。命令：设置本机NODE_PATH后执行`node tests/profile_context_ui_20261022.cjs`。API全部为合成夹具；既有Wiki5组、身份隔离及Node画像回归也由前端专项执行通过。

另用已有生产默认模型配置进行**一次真实模型合成冒烟**，只读取模型配置，不读取真实对话；数据目录独立。task envelope含8次补充，DeepSeek返回完整原目标和最新`218元/月`。原自动检查严格要求裸值218，因单位字符串判false；[原始结果](evidence/profile-context-20261022/model-smoke.json)和[人工检查界限](evidence/profile-context-20261022/model-smoke-inspection.json)均保留，没有把false改写成总体通过。该调用只补充上下文可读性证据，不证明模型所有建议均基于已知设备；产品的行动及数值仍受代码约束。

## 发布与公网核验

固定入口：[https://greenagent.top/?v=20261022.1](https://greenagent.top/?v=20261022.1)。2026-10-22约08:45北京时间将23项明确候选发布到现有受管release，路径名称仍是20261013，不能用文件夹日期断定版本未更新。只重启受管应用，server从29268变为26680；supervisor与隧道进程身份保持一致，环境文件SHA256保持一致。未改DNS、隧道、模型/密钥配置，未批量修改生产画像或历史对话。

备份：`.public-run/ui-updates/20261022-084502-profile-context-ef6613`。最终状态、时间和完整文件哈希在[发布收据](evidence/profile-context-20261022/publication.json)。23项部署文件均与manifest一致。

匿名GET检查本地ready、公网ready、首页和两项更新脚本均200；脚本原始SHA一致，首页由文本handler规范化CRLF为LF，规范化后内容一致。结果见[系统curl核验](evidence/profile-context-20261022/public-verification-curl.json)。初次Python urllib路径均403，但系统curl成功；保留[该路径结果](evidence/profile-context-20261022/public-verification.json)，不将单一路径403误诊为应用没启动。HEAD是既有未实现方法，返回501，核验因此使用GET。本轮没有变更系统代理，也未据一次成功承诺长期网络稳定。

## 回退与局限

本次发布脚本：`.dev-run/publish_profile_context_20261022.py`，可执行`python .dev-run/publish_profile_context_20261022.py rollback`。它核对当前受管身份和目标文件哈希，恢复本次文件/manifest并仅重启应用，拒绝覆盖后续变更；不会回滚新写入的用户事实、会话及任务资料。脚本副本已[归档](evidence/profile-context-20261022/publish_profile_context_20261022.py)。尚未执行回退，不声称实测回退后的线上结果。

自然语言规则仍有覆盖边界；一次测试不代表所有隐含、冲突或超长更新均被正确理解。旧会话若原目标此前已丢失，新增对象不能凭空恢复不存在的资料；新的明确任务开始使用本次机制。Wiki总结可能继续排队/失败，但确认事实不依赖摘要完成。未更换模型/embedding、改RAG参数、训练Jev或扩大20题先导评测；这些仍按用户分步审阅安排。
