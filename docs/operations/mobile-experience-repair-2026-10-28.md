# 手机 H5 与核心任务体验专项实施记录

日期：2026-10-28（Asia/Shanghai）。状态：**工作区实现和隔离合成浏览器验证完成；本子任务未发布、未重启应用。**实际生产发布由主集成记录确认。

依据：[先行设计与测试矩阵](../design/mobile-experience-repair-2026-10-28.md)、PROJECT_MEMORY、10月22日画像与上下文 UI 记录。未访问真实用户账户、原始对话、精确定位、生产数据库或密钥；浏览器均为独立 context，路由夹具阻断外网。

## 实际改动

- `web/index.html`：首页突出低碳出行和家庭节能两个入口，点击只填可编辑草稿，不自动发送；已有草稿不覆盖。标签改为对话/我的资料/绿色资讯。主头部只保留品牌、账号与更多，设置/语言/服务/主动定位集中到更多面板，选择动作、Escape、外点或旋转后收起。主标题下为用户可理解的功能介绍，技术知识索引状态移到更多。
- `web/chat-experience.css`：手机专门设计头部、44px操作区域、单列任务卡、输入16px字号、safe-area/动态可视高度、短视口与横屏、多行输入、完整宽度回答和局部表格滚动；手机隐藏遮挡回答的悬浮宠物，欢迎区保留小角色。保留桌面宽阅读布局。未新增静态资源，CSS版本为 `20261028.1`。
- 输入法 composing Enter/229不误发送。后端 `profile_commit=saved/failed` 在输入区持久显示真实结果并提供查看资料入口；失败提示不随3秒toast消失，不自动重复写入。资料读取失败继续保留既有独立提示，不能推翻已经成功的提交回执。
- 出行卡保留“公共交通（含铁路）”标签；缺失距离/时长不再被 `|| 0` 显示成0km/0min，null碳排仍显示信息不足。没有生成铁路票价、时刻表、碳排或导航坐标。
- 额外真实故障：401清身份后epoch改变，使本轮catch静默返回。新增明确过期状态，旧身份视图仍立即清除；失败本轮只保留在本页内存。重新登录同一user_id才恢复未受理草稿，不自动发送；登录其他账号丢弃。已受理job只提供显式GET恢复入口，不重复POST。旧token迟到401不能注销新身份；未重登不能将个人失败草稿意外匿名发送。显式新建/退出/身份重置清除恢复信息，页面刷新不持久保留。

## 修改前基线

`.dev-run/experience-20261028/baseline/mobile/` 保存本次变更前 `index.html`、`chat-experience.css` 及调整的已有测试。index原SHA256为 `5257fc7370ae94a0ba91304778a7880964e607db496bc95d739620fc715b25eb`，CSS为 `87365dd670af424a2ba427790509d9683f7ebe844fee7234d9bf52f5aa4ffbcd`。未用git较早基线覆盖已有大量未提交改动。

## 实际验证

Node运行时使用本机 bundled runtime，`NODE_PATH` 指向其 `dependencies/node/node_modules`，然后运行各 `.cjs`。需要浏览器进程的命令通过受审沙箱提升执行；全部独立无头Edge、合成API，不读个人浏览器配置。

| 实际命令（Node脚本） | 结果 |
| --- | --- |
| `tests/mobile_experience_20261028.cjs` | exit0，7组：双入口/草稿保护、更多导航、IME与提交回执、320/390/430/短视口/横屏/桌面、铁路缺失数据、503与读取失败/身份清理、匿名登录可达 |
| `tests/auth_recovery_ui_20261028.cjs` | exit0，5组：SSE提交401、能力检查401、换号丢弃、已受理polling job GET恢复、迟到401隔离；同号重登不自动发送，过期草稿不能匿名提交 |
| `tests/profile_context_ui_20261022.cjs` | exit0，9组，含同账号画像/领域请求逆序、历史在途后新建/发送、回执刷新、Wiki轮询/草稿保留、390画像 |
| `tests/chat_identity_race_ui.cjs` | exit0，迟到历史/对话/画像不能回填其他身份 |
| `tests/profile_ui_regression.cjs` | exit0，鉴权读取、家庭字段/来源/转义、旧格式兼容和换号 |
| `tests/chat_experience_ui.cjs` | exit0，3组：新开/续接/显式历史/失败重试边界，安全回答渲染和长报告，桌面/手机布局 |
| `tests/travel_map_ui.cjs` | exit0，5组：路线切换、静态降级、配置重试、地图错误和初始化超时仍保留路线 |
| `tests/location_initialization_ui.cjs` | exit0，7组：匿名/登录、主动授权、拒绝/不可用/超时解锁、原故障对照；新导航仅补打开更多，原GPS断言保留 |
| `tests/beta_features_ui.cjs` | exit0，画像来源、逐步设置、模型切换、资讯过滤、语音草稿、GPS、手机展示；已按新导航补打开更多 |

另执行 `DATA_DIR=.dev-run/experience-20261028/test-data/mobile RUN_BROWSER_TESTS=1 .venv/Scripts/python.exe -m pytest tests/test_chat_experience_asset.py tests/test_chat_session_ui.py -q`：**4 passed，1 failed**；失败发生于import，`.venv` 未安装 Python `playwright`。这不是应用断言失败，不视为通过或skip。没有为此修改项目依赖；Python可选用例已按新更多菜单/401契约维护，其完整行为由上述实际执行的Node Edge覆盖；若需运行Python版本，应先按项目环境方案安装相应开发依赖。

初次新UI测试先复现两个任务入口缺失并保存修改前截图；首轮实现测试又发现844x390横屏多行输入把发送挤出屏幕，补短视口CSS后通过。beta真实回归发现更多菜单选择定位后留在前景、旋转后拦导航，补动作/旋转收起后通过；定位详情需重新打开更多查看，原断言保持。401测试先真实复现恢复入口和草稿缺失，再实施修复与5组完整测试。没有屏蔽相关脚本或放松身份隔离断言。

截图在 `tests/.artifacts/mobile-experience-20261028/`，包含 `baseline-390.png`、`welcome-320/390/430.png`、`welcome-desktop.png`、`answer-320/390/430.png`、`keyboard-short.png`、`landscape.png`、`rail-card-390.png`、`guest-320.png`。已目视检查390首屏、320长回答、390铁路缺失参数卡和桌面首屏；自动检查所有所列尺寸页面无横向溢出、发送按钮可见和输入有效宽度。

## 限制与交接

手机验证为桌面Edge独立context的视口/动态高度和短视口等效测试；没有真机微信WebView、iOS Safari软键盘/缩放/缺口屏证据，不据此宣称所有真机已验收。合成API证明UI契约和并发时序，不证明自然语言抽取、真实跨城路线质量或生产模型响应。

运行文件清单仅 `web/index.html`、`web/chat-experience.css`；新增测试 `tests/mobile_experience_20261028.cjs`、`tests/auth_recovery_ui_20261028.cjs`，维护测试 `tests/location_initialization_ui.cjs`、`tests/beta_features_ui.cjs`、`tests/test_chat_session_ui.py`。主集成须按运行白名单发布，验证公网HTML与CSS版本，并统一更新PROJECT_MEMORY。无需修改域名、DNS、隧道或生产数据。

回退恢复本次基线的两项web文件和对应发布manifest；恢复只涉及本次UI，不覆盖用户新资料/会话或其他协作后端改动。401恢复只在页面内存，回退/刷新不会删除服务器已受理job或用户事实。
