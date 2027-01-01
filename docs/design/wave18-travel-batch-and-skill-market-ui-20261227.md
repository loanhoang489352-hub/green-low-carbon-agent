# Wave 18 设计方案：多日跨城游 1-Shot 批量确认修复、跨视图画布隔离与技能市场/编排 UI 重塑（2026-12-27）

## 1. 背景与实测依据

基于 `https://greenagent.top`（`20261227-042626-f18bef`）真实 Chrome Computer-Use 多日跨城游压测与技能市场审计发现的 P0/P1/P2 问题：

1. **P0-1 多日游 `⚡ 一键采纳推荐全部 N 站` 稳定报 HTTP 400**：`src/server/routers/chat.py` 的 `plan_action_kwargs()` 未放行 `type == "travel_place_batch"`，导致前端 1-Shot 批量确认被服务端拒绝。
2. **P0-2 跨视图活画布泄漏**：从「对话」切换到「技能市场 / 我的资料 / 双碳政策」时，右侧 `#ga-artifact-pane` 未隐藏，挤压目标视图宽度。
3. **P1 技能市场工程化过重、中英混杂且缺少“立即试用”与交互编排**：
   - 分类胶囊混入 `lifestyle` / `profile` / `reasoning`；
   - 默认目录暴露内部开发工具（`skill-creator`、`Jev 需求判断`、顶栏 `自检`）；
   - 方案包卡片徽章过多导致 1440×900 首屏底部按钮掉出视口，详情弹窗缺少右上角 `✕` 与「▶ 立即在对话中试用」CTA，DAG 图不可交互；
   - 打开技能市场时触发 2 次重复 `GET /api/skills?scope=all`。

## 2. 改动范围（共 4 个受管生产文件）

1. `src/server/routers/chat.py`
   - 在 `plan_action_kwargs()` 中新增 `travel_place_batch` 严格参数白名单校验（`task_id`、`task_version`、`choices` 1–20 项，每项严格为 `{day, place_index, poi_id}`），修复一键批量采纳多站报 400 的 P0 缺陷。
2. `web/index.html`
   - `window.ArtifactCanvas` 新增 `setTabVisible(isChatTab)`：切离对话页自动隐藏 `#ga-artifact-pane` 与 `.has-artifact-pane`（保留开启记忆），切回对话页按原状态恢复。
   - 新增 `window.launchSkillPack(promptText)`：一键切回对话页、开启新会话并发送对应方案包体验示例。
   - 净化 `#skills-tab` 顶栏中文化（`绿色低碳能力中心`、`领域方案包`），将 `自检` 收纳至 `开发者模式` 开关（默认隐藏）。
3. `web/skills.js`
   - 补齐分类与角色全量中文化（`lifestyle → 绿色生活`、`profile → 用户画像`、`reasoning → 智能推理`、`critical → 核心必经`、`enrichment → 可选增强`）。
   - 默认隐藏内部开发技能（`skill-creator`、`jev-decision`），切换「开发者模式」可一键显示以供技术演示与答辩核验。
   - 精简方案包首屏徽章（3 枚清晰胶囊 + 2 行摘要截断）并在卡片与详情弹窗均提供 **`▶ 立即试用`** 主按钮；详情弹窗补齐右上角 `✕` 关闭按钮、**可点击交互的 SVG Skill 编排 DAG 节点探针**（点击节点即时查看角色、门禁与执行职责），将底层 Neo4j/MCP/JSON 编排清单收拢至折叠区。
   - 合并同参数并发请求，消除打开技能市场时的重复 `/api/skills` 请求。
4. `web/codex-ui.css`
   - 新增技能市场精简卡片、首屏操作区、`▶ 立即试用` 主按钮、弹窗右上角 `✕` 与交互式 DAG 节点高亮/说明面板样式。

## 3. 安全与不变量守卫

- `travel_place_batch` 仍严格要求原会话 `conversation_id`、有界整数与非空 `poi_id`，后端 `travel/handler.py` 原有提供商证据校验不变量完全不变。
- 不改动 Jev 配置/阈值、检索排序权重或论文文件。

## 4. 验证与回退

- **自动化验证**：
  - 新增 `tests/test_wave18_travel_batch_and_skill_market_20261227.py`（覆盖 `plan_action_kwargs` 放行合法 `travel_place_batch` 与拦截非法输入、跨视图画布隔离、技能市场中文化与交互 DAG 契约）。
  - 回归 Wave 11/16/17 单测 + 4 套 Playwright UI 套件。
- **线上核验**：受管发布并核验 20/20 本地与公网探针，随后用真实 Chrome Computer-Use 复测 `⚡ 一键采纳推荐全部 N 站`（HTTP 200）与新版技能市场 UI。
- **回退方案**：保留 Wave 17r3（`20261227-042626-f18bef`）完整镜像与 26 库热备。
