# 技能市场文件浏览及本轮事实核对

日期：2026-11-15。[先行设计](../design/skill-market-file-browser-2026-11-15.md)。用户要求核对地图、理论、REA，并把技能市场做到能打开查看实际包文件。本轮不新启用行为理论参数，不重复SDK/模型额度。

## 技能市场实施

公开调研核对Agent Skills目录规范、skills.sh官方完整files/contents/hash接口及ClawHub版本/path/UTF8预览。当前项目原来只有目录卡片和元数据详情，缺文件目录/内容读取。现增加登录只读files/file两个端点、来源/版本选择、相对路径目录及纯文本内容预览，优先SKILL.md；文件大小/SHA、版本冲突、二进制/超限/远程未下载/加载失败均明确展示。保留去重、详情、安装/启停/卸载、键盘焦点与原页面。

浏览仅限目录已列技能的受限本地包、市场安装根当前记录、内置技能实际定义文件。来源是服务端origin_id，不接收任意目录。路径穿越、盘符/反斜线、隐藏凭据、数据库、符号链接/NTFS junction禁止；128KiB文本、256文件/512节点/8层有界，目录截断明确标记。文件读取绑定目录SHA，更新/删除不悄读另版。页面textContent预览，不渲染或执行技能内容；切文件/来源/技能、关闭或身份改变的迟到响应不覆盖当前查看。

远程未下载技能本批只提示无本地快照并链接可验证GitHub源，不自动下载、安装或执行第三方代码。来源/版本指当前合并目录中的实际来源，不冒称已有完整历史版本仓库或社区发布审核体系。skills.sh文档当前接口还需身份认证，本轮只调研，不擅开新服务接入。

## 验证与发布

最新release冻结四目标（新增files.py、skills路由、skills.js、index）和772非目标；候选**56项后端通过**，包含目录/UTF8/嵌套/已安装/内置/版本/路径/链接/大小/二进制/截断及HTTP认证。14项新双宽度Edge合同通过，12项旧目录/详情/竞态回归及完整页面已有测试通过。旧release实际新浏览UI为0项、等待文件原文超时，保存真实缺功能反例，不把测试未执行计作成功。旧源码读取模块本来不存在，本轮没有伪造其安全测试通过。

初次冻结复制尚未完成即请求candidate目录，工具返回CreateProcess267；等待完成后重验56项通过，1条既有asyncio配置警告。现有实际本地技能包检查SKILL.md可读；大包达到256上限明确截断，超过文本上限不能称已展示所有文件。所有测试数据库隔离、没有生产账号聊天或写入，真实模型/地图0。

四源候选/manifest、备份/SHA/回退已核；正常审批受管应用一次重载，固定release/data-prod/8001/同名隧道/网络及其他源码保持。最终发布结果见本节接续，不以存在代码等同官网已发布。

## 地图与理论、REA核对

地图当前是可拖动/缩放并在操作后重新取得道路底图的原生栅格预览，有上一轮真实公共示例证据；高德SDK矢量/交互实例初始化未恢复，不能笼统回答“SDK动态地图已修好”。本轮未重新调用SDK。

核对root与实际release六源SHA一致：user_profile.py、dynamic_updater.py、personalized_recommender.py、agent/core.py、llm/client.py、agent/tools/executor.py。TTM五阶段、关键词规则和STAGE_STRATEGIES已进入画像/个性化；不能将关键词数×固定系数当校准概率，也未按具体目标行为验证阶段跃迁。TPB是设计/论文参考，未实现完整可验证的态度/规范/控制构念模型；ELM有沟通风格/分层信息设计对应，但不是已验证中央/外周路径识别。BayesianModelRouter/BetaDistribution是可选LLM提供商性能路由，不是低碳行为后验或因果干预更新。用户行为的贝叶斯纵向估计尚待实施与先审。前面“没有形成闭环”不等于TTM完全没有实际使用，已向用户补充说明。

REA官方用途是本地应用/模块/导入/边界等证据恢复，支持静态JS及按环境使用原生分析引擎；不能自动逆出模型权重、系统全部行为或保证业务优秀。本项目11月14实际固定REA6.9.0分析pi-agent-core0.73.1发布包，21相关/10解析/6537AST/0parse失败；参考agent-loop上下文转换与signal/事件/错误语义，经人工合同定位本项目工具失败误报成功及超时自动重试重叠，60相关回归后单executor已上线。11月15又实际解析当前前端内联+三JS共4文件/33793AST/0parse失败，覆盖仍有限。这是实际使用及局部优化，不是“整个pi-mono或绿色出行业务已经完整逆向并重构”。[原分析记录](rea-architecture-review-2026-11-14.md)、[内联补查](travel-evidence-jev-map-2026-11-15.md)。

来源：[Agent Skills规范](https://agentskills.io/specification)、[skills.sh API](https://www.skills.sh/docs/api)、[ClawHub API](https://github.com/openclaw/clawhub/blob/main/docs/http-api.md)、[REA官方仓库](https://github.com/morluto/rea)。本轮未改变TTM/TPB/ELM/贝叶斯生产策略，不证明自然人行为收益；完整11项继续。

## 实际发布结果与留档

**已设计、已实现、已验证、已部署**的是本批技能包只读文件浏览。实际release `20261115-005155-d2e329`，run `00516b9eea4b4771887df3b9f622bdef`，应用23384；受管应用重载一次后server/tunnel计数1/0，隧道未手动重连。四目标SHA与候选相同，其他772个源码/资源保持；原目标及manifest私有备份和限定回退保留。不发布整个dirty工作区，不改域名、data-prod、8001、网络或账号凭据。

本地六项HTTP检查均符合预期；官网首页/新skills.js返回200且SHA一致，两个文件接口匿名访问401，health200。首次公网ready出现RemoteDisconnected，未计为通过；一次沙箱补查URLError亦保留，再按正常网络审批只读补查返回200且ready=true。未用反复重启掩盖网络失败，也不宣称已使用生产账号完成端到端文件读取：正向登录HTTP合同在隔离测试通过，实际部署包另外以隔离数据目录读取四个本地技能包SKILL.md成功。

最终56后端、14新浏览器、12旧浏览器检查及已有完整页面回归通过。截图初次在过渡动画中截取且隔离夹具未载外链CSS，补充实际样式并禁用截图动画后重跑14项通过，390/1100宽度原文与关闭控件可见；没有因此修改已发布产品。链接排除有模拟用例，不冒称实际创建NTFS junction完成专项实验。

结果、原始失败、测试XML/日志、双宽度截图、六源实际release一致性与产物SHA见[证据目录结果](evidence/skill-files-20261115/result.json)、[SHA清单](evidence/skill-files-20261115/sha256.json)。四源SHA：

- `src/skill_market/files.py`：`76637f5088d32a247ecccf7a88a628172c8180cf8be5234d05f44aca69dea96d`
- `src/server/routers/skills.py`：`a60bb2d9ab08c51a17c528408db6de69be3dbb74636f60ffd1dbe4532f7b1ec8`
- `web/skills.js`：`9790d5e254c153df59431b3e3cfc8852fd66c64eb4a84cf1a4eddff254c24480`
- `web/index.html`：`8724e780dd646f4251c09e8beb385b79bd1d741da5b1f07dc20cf621592d1f8f`

后续：地图SDK初始化未恢复；TTM目标行为阶段量表与纵向验证、TPB/ELM构念测量、用户行为贝叶斯后验及干预效果实验仍需设计/先审与真实材料。REA只是局部分析及修复证据。市场远程完整包缓存、历史版本库与社区审核尚未实现。完整11项不关闭。
