# 问卷地区选择与其他偏好：实施验收

日期：2026-10-29。状态：**已实现、已验收、已发布，公网资源与问题接口核验成功**。[实施前方案](../design/onboarding-selection-2026-10-29.md)。用户直接要求两处问卷修改；不包含待审批的行程续接实现。

地区改原生省/城市/可选区县级联，父级修改清除所有子级及旧答案；市级必选（明确港澳台叶标签除外），直辖市合并重复市辖区分组，省直辖县级市展平为实际地名，不将分组名保存成城市。区县可以暂不细分，旧客户端文字地区兼容。

离线数据来自[modood/Administrative-divisions-of-China](https://github.com/modood/Administrative-divisions-of-China/tree/c49d495b40ac73eb1a66f6eeae5f8fd10696f035)，固定commit `c49d495b40ac73eb1a66f6eeae5f8fd10696f035`，pca-code源blob `59c90cffe5dfc277af9a4ab4765a7cbfc8afab3f`，仓库实际LICENSE为WTFPL-2.0并随文件保留。数据快照2023-06-30，仓库README说明不再更新，不能冒称2026实时编码。31省级源数据中82条超过6位的乡镇层级被去掉，不收集街道地址；港澳台只提供地区标签，不伪造行政代码。选择时不请求地图或第三方。

优先目标增加“其他”，选择后聚焦输入框；1–120个Unicode字符、单行。空值/超长/控制字符/换行/Unicode换行分隔符前后端校验；支持120个emoji，不按UTF-16误缩为60。以`{choice:other,text:原文}`提交，服务端完整校验后存入priority及user_form证据。原四选项不变，切回标准选项或skip不提交残留草稿，prev保留；Enter与按钮同一路径且不抢IME确认。文本视图继续转义，不升级成系统指令或执行权限。

候选源自当前已发布release，仅叠加6文件：`src/user_profile/onboarding.py`、`config/regions-cn.json`、`config/regions-cn.LICENSE`、`web/beta-features.js`、`web/beta-features.css`、`web/index.html`。新资源版本`20261029.2`。清单与SHA保存在`.dev-run/onboarding-choices-20261029/candidate-sources.json`。未混入行程修复、第三方位置服务或其他工作区改动。

验证：实际候选`pytest tests/test_profile_domains.py tests/test_profile_atomic_writes.py tests/test_onboarding_account_state.py tests/test_profile_context_facts_20261022.py`，最终**111通过**。第一次沙箱临时目录权限造成102个fixture setup errors，随后明确工作区内basetemp并使用获准本机测试执行。另有旧故障注入测试仍mock update_eco_profile，而旧兴趣写入早已改mutate_profile；原始release隔离基线同样复现该一项失败。仅修正注入实际写入口，仍验证失败、不推进、不完成；没有改变应用该逻辑或放松断言。原始XML、基线失败及最终XML都保留。

实际候选两个Edge脚本：`node tests/onboarding_choices_20261029.cjs`及`node tests/beta_features_ui.cjs`通过；全部合成账户/拦截网络，使用实际Python问题schema。覆盖直辖市、市级不选区、海南直属城市、港澳台、父级清空、前后切题、空/超长/emoji、Enter、其他/标准切换和skip提交、320/390/1280布局。旧beta脚本须先切到偏好tab再检查待确认内容，保持断言，没有为通过而在隐藏领域找文字。无真实手机验收。

已目视检查手机地区选择及桌面其他输入截图，路径`.dev-run/onboarding-choices-20261029/candidate/tests/.artifacts/onboarding-choices-20261029/`。`git diff --check`通过，仅既有换行提示。

按6文件备份/校验/manifest更新并只重启受管应用，应用5180→40172，监督35368、当次隧道29400及固定域名保留；无配置或生产用户数据变更。发布备份`.dev-run/onboarding-choices-20261029/release-backup/`，`publish-record.json`最终状态published_restarted_verified。只发布这6文件，core与原release SHA保持相同；未执行行程上下文修复。

第一次线上校验某本地HTTP请求在15秒窗口超时，没有据此报验收成功；随后直接localhost健康20ms、公开问题55ms返回200，最终本地与公网ready、问题schema（region_select/34个地区标签/allow_other/120字）以及主页两个`20261029.2`资源均200且SHA匹配。现有证据不足以唯一归因初次超时；后续独立检查真实完成。最终JSON及测试摘要归档于`evidence/onboarding-choices-20261029/`，不含原始对话或私密配置。固定入口`https://greenagent.top/?v=20261029.2`，已打开页面需刷新后重新进入个性化设置。

回退只恢复本次明确备份及manifest、不回滚用户新保存偏好。监督器当前应用重启计数3，达到既有自动重启额度；未来发布需先设计受管重启安排，不得静默改上限或杀不相关进程。问卷功能已完成，本项无待执行步骤；真实手机和2023后行政区变更覆盖仍属已声明限制。
