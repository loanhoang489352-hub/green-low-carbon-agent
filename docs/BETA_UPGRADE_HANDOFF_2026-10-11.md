# 绿色低碳智能体升级：暂停与恢复记录

记录日期：2026-10-11（北京时间）。

## 当前状态

用户因 token 不足明确要求暂停，把未完成事项先记入文档，待额度刷新后再继续。后续代码修改、生产同步与部署均已暂停；本轮仅保存交接记录并检查公网首页。尚未建立自动恢复任务，收到用户继续指令后从本记录恢复。

**公网仍运行升级前的旧版本；工作区的新功能尚未发布。** 因此，当前网页不能用来验收本次画像、问卷、头像、模型切换和地图等升级。

- 当前公网地址：https://excellence-phpbb-offer-doctors.trycloudflare.com/
- 暂停时只读请求首页返回 HTTP 200。
- 内测邀请码：`gray-2026-test`（此前已提供，暂停时未重新读取生产配置）。
- 运行 release：`.public-run/releases/20261009-005809-c319d6`。
- 生产数据：`data-prod`；生产环境配置：`.env.prod`。
- `.public-run/state.json` 显示服务 `running`，应用端口 8001，server/tunnel 重启计数均为 0。
- 暂停时未执行 `.dev-run/publish_beta_upgrade.py stage` 或 `publish`；没有 `.dev-run/beta-publication.json` 发布凭据。
- 本次升级未执行生产知识同步、应用重启或隧道切换。公网链接可用于检查现有状态。

## 需求完成情况（工作区实现，不代表生产已生效）

### 1. 混合检索、切块与模型

已经从代码核实并实现诊断：默认最终 `top_k=5` 时，向量底层候选 40，语义保留 20，BM25 取 20；去重融合后最多保留 20 进入 BGE 精排，经过后置过滤最终最多返回 5。调用方指定其他 `top_k` 时候选数按倍数变化，不能笼统称所有路径都固定为 5。

- Embedding：`paraphrase-multilingual-MiniLM-L12-v2`，384 维。
- Reranker：`BAAI/bge-reranker-base`。隔离环境真实加载并完成中文推理；两条示例约 128 ms。生产新版本仍未执行。
- 切块：Markdown H1–H3 分段，递归分割，1200 字符、150 字符重叠；长段落兜底已修复。
- 增量索引：按来源稳定 ID upsert，同时删除旧尾块，更新向量与 BM25。
- 启动时核对持久化 Chroma 的内容、元数据和 embedding，变更文本才重新编码；仅元数据变更复用旧向量。此逻辑已补测试。
- 主要代码：`src/rag/{rag_engine,vector_store,retriever,rag_subscriber}.py`。

### 2. 分类知识更新与真实运行情况

工作区实现北京时间每日 02:00 分类增量检查、周日 04:00 全量来源复查与本地 Markdown 索引校验。这里的“全量”是已配置来源与本地索引，不是全网抓取。常识源月频、数据源周频；政策/新闻源日频；其余来源可禁用自动同步或手动同步。

- 修复首次哈希基线导致漏摄入、保存成功前推进哈希、列表页当正文、抓取时间当发布日期等问题。
- 文档按来源保存当前版本，历史版本保留；重复抓取不制造新文档或更新时间。
- 新增 `/api/policy/freshness`：最后尝试/成功、来源错误、最新发布日期、过期情况与调度信息。
- 隔离在线验证：新华网摄入 4 篇，最新真实发布日期为 2026-10-08；重复同步新增 0，仍为 4 篇。
- 生态环境部及发改委的 3 个直连源存在 TLS `UNEXPECTED_EOF` 错误。接口会显示 `partial`；不能宣称所有政策源已正常实时更新。
- 验证证据：`tests/.artifacts/knowledge-sync-validation-final.json`、`knowledge-sync-idempotency.json`。
- 生产尚未运行新同步策略；恢复后必须先同步，再执行唯一一次应用重启。
- 代码：`src/knowledge/{updater,source_content}.py`、`src/policy/updater.py`、`src/scheduler.py`、`config/sources.yaml`、`src/server/routers/policy.py`。

### 3. 画像存储、检索、动态更新与技能

画像主存储为 SQLite 中的 JSON，图谱是画像的节点/边投影；不是 Obsidian 主存储。工作区已实现五域：基础、出行、家庭节能、饮食消费、偏好。展示字段来源、置信度、确认状态与时间。

- 显式事实、推断兴趣与推断属性分开；聊天主题分析不能覆盖用户确认的兴趣或资料。
- 兴趣学习分数按用户写入 SQLite，跨重启保留；反馈影响推荐，拒绝的主题不反复推荐。
- 信息挖掘保守处理疑问、假设、历史描述、否定、冲突；不能把每次谈及某话题都当成已确认偏好。
- 运行时技能：`skills/profile-mining/SKILL.md`、`skills/profile-intake/SKILL.md`，由 `plugins/profile_skills.py` 挂载。
- 这些技能以结构化规则和证据约束为基础；尚未证明能可靠理解所有自由文本表达。
- 主要代码：`src/user_profile/{domains,domain_mining,conversation_facts,learning_store,inferred_updates,feedback_preferences,user_profile,personalized_recommender}.py`。

### 4. 问卷与初始画像采集

已实现 v2 渐进问卷，8 项均可跳过：地区、关注领域、优先目标、家庭人数、主要通勤方式、家用设备、行为阶段、回答长度。跳过不覆盖已有资料；支持文本、数字、单选、多选；身份以登录 token 为准。采集结果有保存回执并调用画像采集技能。

- 页面：`web/beta-features.js`、`web/beta-features.css`。
- 后端：`src/server/routers/onboarding.py`、`src/user_profile/onboarding.py`、`src/agent/skills/profile_intake_skill.py`。
- 旧 v1 接口保留兼容；浏览器测试已验证 v2 表单与提交结构。

### 5. 边界修复与三层记忆

已实现画像主数据与记忆分工：工作记忆注入最新已确认画像；长期记忆记录指向当前画像的引用及变更字段，避免旧值再次覆盖主画像；短期记忆继续记录对话。相关规则、用户隔离、冲突与否定有专项测试。

- `src/user_profile/memory_bridge.py` 对接工作/长期记忆。
- `src/agent/core.py` 已前移动态更新，使出行、节能、ReAct 等提前返回的分支也能学习话题。
- 后续还需复核：显式画像已保存后，非关键的记忆同步异常应单独标记，不能误报整次保存失败；工作记忆快照异常也不应中断聊天。
- 此项是待复核风险，不是已确认的生产故障。恢复时先读现有代码再决定是否需要修改。

### 6. 政策与动态页

已实现政策/新闻筛选，显示真实发布日期、抓取时间、来源链接、历史标记与同步失败状态；日期未验证时明确显示存档日期，不用抓取时间伪装成新政策。移除服务自动添加旧样例政策的逻辑。

工作区已接入已配置来源的实时抓取；没有部署每日通用联网搜索工具，也没有证明所有政府源可用。是否补充搜索服务、调整来源代理/证书，以及更多来源的策展与摘要质量，留待恢复后规划。

### 7. 画像页

五域字段、来源与确认状态、推断兴趣单独展示；去除无依据的默认等级和百分比，展示真实对话/反馈计数。桌面和移动端截图已生成并检查，枚举中文标签已修正；上线后仍需实际账号数据验收。

### 8. 语音输入

已实现浏览器 SpeechRecognition / webkitSpeechRecognition 中文语音转草稿，显式开始/停止，处理权限与网络错误；不会自动发送。无浏览器支持时提供系统键盘语音提示。浏览器模拟识别测试通过，真实设备麦克风和网络识别仍待用户体验确认。

### 9. 模型切换

已实现登录账号下按 provider 加密存储 key、读取脱敏配置、切换已保存 provider/model、清理查询缓存。响应生成按每次请求身份解析客户端，修复跨账号或模型切换后缓存旧客户端的风险。设置界面不把明文 key 长期放入浏览器 localStorage。

测试验证配置与账号隔离；尚未逐个调用用户配置的每个模型验证供应商可用性。

### 10. 智能体图标

用户提供 JPG 已复制为 `web/agent-avatar.jpg`，用于页头、欢迎页、消息头像与 favicon，页面用 CSS 裁剪。未对原照片做 AI 编辑。待发布后刷新网页才能看到。

### 11. 定位与出行地图

已实现高精度浏览器 GPS 请求、时间/精度校验、WGS84 → GCJ02 单次转换及反向地址解析；等待规范化成功后再缓存。城市默认值、画像居住城市和 IP 城市不再当成实时起点；出行定位按请求传递，避免用户间共享状态。

- 新路由：`src/server/routers/maps.py`；前后端链路已补测试。
- `web/travel-map.js` 已修复静态底图/SVG 视口对齐、完整线路、容器尺寸、隐藏到显示时 resize、实例隔离及 SDK 失败时静态图保留。
- 真实探测：高德坐标转换成功、步行路线成功、静态地图 HTTP 200 且有效 PNG、JS SDK 可下载。
- 高德 JS 反向服务仍返回 `10009 USERKEY_PLAT_NOMATCH`，需要核对高德控制台 Web JS key 平台、安全码配对与当前公网域名白名单。不能换用 REST key 后声称已修好。
- 静态路线方案可作为兜底；完整交互地图还受上述供应商配置限制。
- 真正的用户定位精度受浏览器授权、设备与环境影响，仍需用户设备验证。
- 诊断脚本：`scripts/check_map_services.py`，输出已做密钥脱敏。

## 验证记录与未消除的测试问题

不同测试批次有重叠，不累加为总通过数。

- 知识/政策/RAG 最终专项：68/68 通过，包括启动增量校验与元数据向量复用。
- 画像专项累计批次：116 项通过；新域画像专项约 35 项，旧挖掘约 40 项；技能结构校验通过。
- 定位/地图 Python 专项约 57 项及 Node 回归通过；真实 API 探测结果如上。
- 根任务最新画像/聊天上下文/节能/集成批次：70/70 通过。
- 模型切换新增 3 项；集成新增 4 项均通过。
- 浏览器 `tests/beta_features_ui.cjs` 使用 headless Edge 和隔离模拟接口，两次通过；覆盖问卷、模型切换、画像来源、政策过滤、语音草稿、GPS 规范化。不能把模拟接口验收等同于生产真实账号与硬件验收。
- 一项本地 HTTP 测试在沙箱受端口权限限制，提升权限后复验通过。
- 发布/网关相关批次：132/133 通过。失败为 `tests/test_public_server_control.py::test_prepare_isolated_assets_without_user_data`：旧断言要求生产数据目录完全为空，新的持久化知识库种子使其只新增 `knowledge_base`。恢复后需更新有意义的断言，检查不会复制账号数据库/私密文件，验证后续 prepare 不覆盖已更新知识库；同时复核种子复制排除规则。
- 旧 `tests/test_p4g_e2e.py` 一批 55/59 通过，4 项要求每种回答都强制包含推荐。随后已为建议/问候等补推荐回退，但尚未复跑这 4 项。知识解释场景是否应强制行动卡需核对现有产品意图与契约，不能只为通过测试盲改断言。旧批次曾真实联网并耗时，恢复复验应使用隔离 mock。
- 尚未宣称完整测试套件全绿。

## 恢复工作的具体顺序

1. 保留当前所有未提交修改。工作区含此前用户与其他任务修改，不能 reset、清理未跟踪文件或整目录覆盖生产。
2. 复核并处理上述记忆同步非关键异常、发布种子隔离测试、4 项旧推荐测试；运行必要的定向验证。不要重复大批真实 LLM 请求。
3. 检查当前 `.public-run/state.json`、服务和隧道身份、生产配置以及是否已有发布凭据。本记录只代表暂停时，继续时应重新核实。
4. 评审 `.dev-run/publish_beta_upgrade.py`（已准备但未执行）。`stage` 会备份当前 release 的变更文件、manifest、生产配置及 6 个生产 SQLite 数据库，并建立稳定生产知识目录与新环境变量；这已经属于生产变更，必须在用户恢复工作后才执行。
5. 只发布脚本列出的请求相关文件（约 51 个）。不要直接复制整个 dirty 工作区，也不要复制开发数据库、向量库或密钥。
6. stage 后、应用重启前，运行生产同步脚本 `scripts/sync_curated_sources.py`，明确传入 `data-prod/policy_updates.db` 与 `data-prod/knowledge_base` 绝对路径，`--force --max-sources 4`，把脱敏报告保存在 `.dev-run`。核对实际新增日期与 partial 源错误。不要把隔离测试的 4 篇直接等同于生产已更新。
7. 源文件固定后执行发布脚本 `publish`。它将核对保存的身份和文件 hash，再替换已列举的 release 文件、更新 manifest，并仅重启本项目拥有的应用进程。保留当前隧道和 URL。
8. 不使用旧 `start_public.bat` 启动开发端口 8000；不要默认执行 stop + prepare + start，因为会切换隧道 URL。运行中的旧 supervisor 重启时读取 `.env.prod`，因此稳定知识目录的环境变量须先写入。
9. 应用重启后检查首页、健康、静态资源、政策最新/新鲜度、调度与启动索引校验；核对应用身份已更新、supervisor/tunnel 身份保持，当前 URL 仍可用。账号相关接口还需鉴权验收。
10. 实际浏览器验收新头像、问卷、画像、模型设置、政策动态、定位和完整地图。麦克风与 GPS 必须分别说明模拟验证和用户设备验证的区别。
11. 单独处理政府源 TLS 和高德控制台配置限制。若需用户在供应商控制台操作，提供具体平台/配对/白名单要求；不要虚报已完成。
12. 完成后更新本记录和最终进度，给出可用公网链接与剩余外部限制。

## 恢复所需文件

- 发布控制：`scripts/public_server.py`。
- 发布草案：`.dev-run/publish_beta_upgrade.py`（位于忽略目录，仅保留本机，未提交）。
- 集成辅助草案：`.dev-run/integrate_{beta_ui,routes,core,learning}.py`；一般无需重跑，实际修改已在源代码中。
- 浏览器截图：`.dev-run/beta-profile-desktop.png`、`beta-profile-mobile.png`、`beta-policy-desktop.png`（继续时核实实际文件名）。
- 浏览器回归：`tests/beta_features_ui.cjs`，使用 bundled Node / Playwright 和本机 Edge；此测试创建隔离浏览器，不读取个人浏览器资料。
- Python 环境：`.venv/Scripts/python.exe`。
- 生产配置中包含密钥；交接、测试报告与后续回答不得输出 `.env.prod` 或账号 token 的内容。

暂停时没有发布、没有自动恢复安排。用户检查的是现有可用版本；待用户恢复后从“恢复工作的具体顺序”继续。

## 追加：动态低碳宠物前端（2026-10-11）

等待域名实名认证期间，用户明确要求继续美化前端并把新照片制作成动态宠物展示。已使用内置图像生成工具，参考用户提供照片生成透明背景的 2.5D 低碳陪伴角色（卷发、黑框眼镜、灰色运动上衣、头顶嫩芽；去除原衣服文字和标志），保存为 `web/eco-companion-v1.png`，未覆盖原真人头像。

- 新增 `web/pet-companion.css`、`web/pet-companion.js`，以及服务端白名单静态路由。
- 桌面端右下角展示“小绿”：呼吸悬浮、绿光轨道、鼠标视差、点击互动、收起/展开。
- 发送消息时进入思考状态，回答完成后短暂跳跃庆祝；气泡建议点击后只填入输入框，不自动发送。
- 移动端缩小停靠；遵循 `prefers-reduced-motion`，用户要求减少动态时关闭动画。
- 欢迎页改用动态宠物主视觉，聊天消息仍保留真人头像作为识别与回退。
- 发布草案的文件列表已补充 PNG、CSS、JS；本次仍未发布到公网。

## 追加：宠物界面实际发布（2026-10-11 22:56，北京时间）

用户明确要求先发布宠物改动以体验效果。发布前重新读取实际运行状态，发现当前 release 已为 `20261011-215751-568c40`，公网入口为 `https://aims-told-divorce-dance.trycloudflare.com/`；本记录前面的旧 URL 与旧 release 是历史状态，不能继续作为当前入口。

- 已对比活动 release 与工作区：首页、系统资源路由差异仅涉及宠物；发布限定 5 个文件：`web/index.html`、`web/eco-companion-v1.png`、`web/pet-companion.css`、`web/pet-companion.js`、`src/server/routers/system.py`。
- 先核对原 manifest SHA 与所属进程，再备份、原子替换文件并更新 manifest。未执行此前整个 beta 发布草案，也未在本次发布中做生产知识同步或用户数据迁移。
- 备份与收据：`.public-run/ui-updates/20261011-225609-pet/`，私有本机发布助手 `.dev-run/publish_pet_companion.py`，收据 `.dev-run/pet-publication.json`。
- 仅重启公网应用：server PID 11080 → 11488；supervisor PID 37200、tunnel PID 34948、run_id 与现有 aims 临时公网地址保持。
- 通过真实公网 HTTPS 校验 3 个新资源均 HTTP 200 且 SHA 与发布清单一致；ready=true。
- 隔离无头 Edge 验证真实页面：宠物图片、点击互动、建议只填草稿、收起/展开、思考/庆祝状态、移动端默认收起、系统减少动态设置均通过，未发送聊天请求、未调用模型、未登录真实账号。
- 桌面/移动截图在 `.dev-run/pet-public-{desktop,mobile}.png`，公网验证收据在备份目录 `online-check.json`。验证需等待图片完整下载与解码，不能仅依据 naturalWidth 判断素材已加载完毕。
- 固定域名 `greenagent.top` 的实名认证/DNS 接入仍待用户完成；这次保留当前临时隧道以先体验宠物。
- 完整素材加载后发现 CSS Grid 中图片按固有尺寸溢出：补充图片绝对定位与容器尺寸约束，欢迎宠物不再压住标题；手机停靠高度由 82px 改为 112px，避开输入栏。两次补充仅热更新同一个 CSS，未再重启应用，备份分别为 `.public-run/ui-updates/20261011-230355-pet/`、`20261011-230436-pet/`。
- 发布助手后续只替换实际发生变化的文件；仅 Python 路由变化时重启应用。最终验证另检查图片高度与容器一致、欢迎图底部不越过标题、手机宠物不覆盖输入栏。

## 追加：拖动与缩放（2026-10-11 23:17，北京时间）

用户指出宠物无法拖动和缩放；原实现只有点击、悬浮与收起。现已实现鼠标拖动、滚轮缩放、手机触摸拖动、双指缩放、右下角尺寸手柄、放大/缩小按钮及大小与位置复位。位置限制在视窗内，缩放范围 50%–200% 并根据视窗限制最大值；拖动/双指手势不会误触普通点击。

桌面与手机分别以 localStorage 保存位置、大小和收起状态，刷新恢复，改变屏幕尺寸会重新限制边界。系统减少动态设置继续生效，建议仍只填草稿。仅发布 `web/pet-companion.css` 和 `web/pet-companion.js`，未重启应用或隧道。备份收据位于 `.public-run/ui-updates/20261011-231752-pet/`。

新增有实际 Pointer/Touch 输入的浏览器回归 `tests/pet_companion_ui.cjs`；隔离页面和真实公网页面均验证拖动、滚轮、尺寸手柄、复位、四边限制、刷新恢复、触摸拖动、双指放缩及设备偏好隔离，零页面脚本异常。公网 CSS/JS SHA 与发布 manifest 相符，server/tunnel 身份及 URL 保持。真实公网验证收据为备份目录 `drag-zoom-online-check.json`。
