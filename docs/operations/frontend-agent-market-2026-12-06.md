# 对话工作台与技能市场改版实施记录

日期：2026-12-06。依据[设计](../design/frontend-agent-market-and-core-2026-12-06.md)实施。改动前只读检查现有页面、市场组件、静态资源白名单、既有浏览器回归；未读取或记录真实用户对话、位置、密钥。

## 实际改动

- `web/visual-system.css`：暖白与深林绿设计系统；桌面品牌栏、左侧工作区导航、宽版对话区，手机回到顶部标签与底部输入。欢迎区聚焦出行/家庭节能两项任务，宠物首访收起并停靠侧栏。
- `web/index.html`：新样式载入、简化导航符号；技能市场以说明、实际数量、搜索/来源/领域筛选、卡片、折叠安全说明组织。保留原表单、地图、流式 Run、历史与详情的 DOM 接口。
- `web/skills.js`：卡片显示用途与操作，来源/权限/版本等留在详情；类别过滤和清除筛选；游客 401 改为显式登录入口。未改变服务端市场审核和安装权限。
- `src/server/routers/system.py`：将新样式加入显式静态资源白名单。`.agents/skills/green-agent-frontend/SKILL.md` 是项目开发 Skill，经官方 quick_validate 检查有效，不进入产品技能目录。
- 增加真实静态资源、市场布局、宠物默认态和公网无登录冒烟检查；改动发布器为两次限定目标发布。

## 测试与发布证据

| 检查 | 结果 |
|---|---|
| `node --check web/skills.js`、`git diff --check`、Skill `quick_validate.py` | 通过；Git 仅有既有换行策略提醒。 |
| `python -m pytest tests/test_chat_experience_asset.py -q` | 6 passed，新 CSS 由真实服务路由返回 200。首次沙箱运行因无可写临时目录而失败，按要求在已授权环境重跑通过。 |
| `node tests/chat_experience_ui.cjs` | 桌面/手机、历史边界、回答呈现通过；截图 `tests/.artifacts/chat-experience/desktop.png`、`mobile.png`。 |
| `node tests/skills_market_ui.cjs` | 目录/分类/数量、长列表滚动、详情、错误文案通过；1440、390、360px 无横向溢出，截图 `tests/.artifacts/market-redesign/`。 |
| `node tests/skill_files_ui_20261115.cjs` | 14 项详情文件浏览与安全回归通过。 |
| `node tests/pet_companion_ui.cjs` | 首访收起、展开、拖动、缩放、移动端触控与持久化通过。 |
| 第一批 `publish_frontend_rebuild.py build/preflight/apply` | 846→847 清单，842 非目标不变，18 库在线备份，旧 Run `7d607c9a4dcb42f09dbcfadce168037c` → `4c3ba88c3013404eb947211996890542`，回退 0。回执 `.dev-run/frontend-rebuild-20261206/publication.json`。 |
| 公网首次冒烟 | CSS 和 ready 均 200；真实游客访问 `/api/skills` 返回 401，旧 UI 把其显示为泛化失败，冒烟在等待目录计数处超时。该结果触发第二批修复，未计作通过。 |
| 第二批 `publish_frontend_guest_market.py build/preflight/apply` | 847→847 清单，845 非目标不变，18 库在线备份，旧 Run `4c3ba88c3013404eb947211996890542` → `781a8727a3074614b642af19fb4b8607`，回退 0。回执 `.dev-run/frontend-guest-market-20261206/publication.json`。 |
| `node tests/frontend_public_smoke_20261206.cjs` | 公网 CSS/JS 三资源 SHA 匹配当前 release；游客市场登录入口可打开弹窗，390px 无溢出、页面异常 0。公网截图 `tests/.artifacts/market-redesign/public-*`。 |

补充可视复核：第一次在桌面切换到手机视口后立即截图，未选中导航颜色还处于 160ms CSS 过渡的起点；等待 250ms 后计算色为 `rgb(66, 95, 79)`、透明度 1，公网复验仍通过。故这是截屏时序，不是发布样式缺失；未因此修改产品文件。

## 状态与边界

前端设计、市场陈列、游客入口已实现、通过合成与公网无登录浏览器验证并上线。公网测试没有使用真实账号，因此没有宣称登录后的线上安装、真实模型地图或自然人体验指标在本轮重新验证。市场货架审核仍由原后端负责。当前发布回退使用最新 `python scripts/publish_frontend_guest_market.py rollback`，仅在该 Run 仍当前且无在途任务时适用；第一批回退点和全部数据库备份保留，不能用旧回退覆盖新版本。下一阶段按差距优先级建立可重复的跨领域任务级评测与共享决策合同；前端上线不代表 Agent 架构或 RSI 已达到一流水平。
