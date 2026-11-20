# 第68轮：家庭方案中的联合节水情景操作界面

2026-11-15接续审查发现storage过滤使用任意green_agent_/green_energy_前缀会把语言、位置、待处理命令等无关变更当换号，且blockedIdentity使原合法账号不能重新挂载。修正为明确身份键（主session/user/account、家庭token/user）或localStorage.clear事件；同值事件不清理，无关设置不改变组件，真正身份变化仍阻止旧token/user重挂。先增加真实浏览器反例，保留旧行为失败再修复。不把此前因协作额度中断未跑完的68 UI当已验收。

2026-11-14（Asia/Shanghai）。承接67已验证未发布API，主会话明确要求实际网页可操作。先实现独立`web/joint-water.js`组件，`energy.html`只加挂点、脚本和必要的身份/计划生命周期钩子，不整块覆盖已有dirty页面，不接61候选、不生产发布。

范围：当前登录用户已保存方案才setContext；基线/目标流量L/min、时长min、同一日期半开窗口、整户总次数全部默认空，用户明确勾选同一花洒/次数不变。程序生成的baseline/instance/request/source ID仅表示本次用户明确确认的同活动情景，不声称已有设备档案/计量。before来源self_reported，after=scenario，观察日期为本次填写本地日期，不代替窗口计量。缺项不请求，数值非负有限，整户N为安全整数；同一request失败重试沿原request_id，同载荷不重复保存。输入更改创建新情景/请求引用。

组件GET本人67 plan reference后POST显式输入。0/1按钮注明按委托保存；2首次预览后显示单独“确认保存这份情景”，只针对已冻结且未改的输入confirm=true；3只预览，后端仍是权限权威。控件忙碌避免双击；网络失联可重试原载荷，不自动换request_id。所有返回值只用textContent，固定状态文本对应401/404/409/503，未知结构拒展示；401清本组件，提示登录不自动改变全局用户。

显示本窗口水量before/after、带符号联合节省或增耗、独立参考之和、代数重叠项，以及全计划/费用/碳未知、非实测/不自动全年化。保留artifact_id可手动通过GET读取；只展示属于当前计划的固定artifact，current_plan_revision=false明确历史，不搬到当前计划或账本。未保存预览不会伪显示“已保存”。

身份与迟到隔离：每次context token/user/plan/delegation变化递增epoch并清结果/确认/载荷，fetch完成后比较epoch+请求序号+实时context。不把旧计划/旧账号的reference、POST或GET结果回显；输入更改也失效已发请求和level2待确认。storage事件清除组件，以免其他标签页换号后保留数据；energy.html的401/登出/新计划请求/失败/blocked/echo/未保存候选均显式清组件。计划HTTP请求本身补递增序号和token/user捕获，避免旧响应重新挂回组件；variant选择沿同一受控请求函数。

测试：独立Node纯VM DOM合同及离线真实浏览器，用明确合成API夹具覆盖空值/0/N/NaN、同设备确认、正常3.0/3.3/0.3、反弹、0/1/2/3、artifact恢复/历史、401/404/409/503、双击、断网同请求重试、输入修改/旧plan/换号迟到、XSS、键盘标签与390/1280宽度。外网全部阻断、无模型/地图SDK，结果不能当真实用户收益或生产验收。保存原失败与最终报告、目标SHA及最小HTMLdiff；A06完整variants/week/report仍待。

静态资源由system.py显式白名单提供，必须在文件映射及注册列表各加`/joint-water.js`一项，否则HTML新script会404。这两行也是本次限定目标，原健康观察/其他静态映射保持。多标签storage换号后组件禁止同一旧token/user上下文重新挂载；只有新身份明确setContext才能恢复。401清上下文/输入，保留可见固定登录提示。
