# 专家模式：Agent 核心架构与双领域 HTML 报告深度优化 · 实施与上线记录（2026-12-24）

设计依据：[expert-agent-html-report-redesign-20261224.md](../design/expert-agent-html-report-redesign-20261224.md)

## 1. 状态总览
- **设计**：已完成（三路专家并行只读审计 + 设计文档归档）。
- **实现**：已完成（基于线上基线 `20261223-161440-e07da6`，精准修改 11 个受管文件，675 个其他文件零变动）。
- **隔离验证**：已通过（候选 `20261224-140332-70ccb7`，`manifest_sha256=e7678418fc441c3153a51a96e43a487b66d6c118218d9fdae6bfb7af36a8cdff`）：
  - Python 套件：`primary` **1,649 通过**、`related` **118 通过**、`company`（`AGENT_COMPANY=on`）**320 通过**（0 失败、0 跳过）。
  - Playwright / Node UI 套件：**29 组**隔离套件（含 `expert_energy_report_1220.cjs`）+ `enterprise_ui_reports_20261217.cjs` 全部通过（覆盖 `1440 / 1280 / 390 / 360px` 四视口，离线零外链、零 `pageerror`、零水平溢出）。
- **部署**：已切流上线至 `20261224-140332-70ccb7`；切流前完成 24 个 SQLite 库在线热备（`data-prod/.maintenance-backups/pre-memory-20261224-140332-70ccb7`，`PRAGMA quick_check=ok`），并以常驻守护进程拉起受管服务与 Cloudflare 命名隧道。
- **线上核验**：已通过（`python scripts/publish_expert1224.py verify`，2026-12-24 22:19 CST）：本地 `http://127.0.0.1:8001` 与公网 `https://greenagent.top` 全部 **18/18 项**检查 `all_ok=true`（首页、`/api/ready`、`stream-client.js?v=20261222.2`、`travel-map.js?v=20261223.1`、`company-panel.js/css` 严格 SHA256 一致，`/api/conversations`、`/api/notes`、`/api/runs/lookup` 均返回 `401` 鉴权守卫），`status=running`，`local_ready=true`，`restarts={server:0, tunnel:0}`，回执见 `.dev-run/expert1224/verification.json`。

## 2. 实际改动摘要
### Agent 核心层
1. `src/agent/energy/handler.py`：草案 `llm_explanation` 与 `llm_reasoner_meta` 随 `plan_id` 持久化并在 `confirmed` 匹配原草案时自动恢复（解决确认回复与 HTML 报告解释丢失问题）；调用 `reasoner.explain()` 前注入 TTM 行为阶段与障碍信号上下文；HTML 报告落盘前强制接入 `audit_html_artifact()` 安全与体积门禁。
2. `src/agent/llm_reasoner.py`：`explain()` 支持 `behavior_context`，在 `PROMPT_EXPLAIN` 中引入 `[行为阶段与障碍参考]`。
3. `src/agent/energy/response.py`：`chat_summary()` 放宽个性化解释展示上限（`100/160` → `280/360` 字）并支持草案阶段 TTM 导语微调。
4. `src/agent/context_pack.py`：后续非空段改为紧凑 `_SHORT_NOTICE`（保留全部防注入与口径守卫短语，节省 ~70% 重复声明开销），并将空段闲置字符预算动态回补给非空 `knowledge` / `memories` / `profile`。
5. `src/agent/tool_dispatcher.py`：`max_steps` 耗尽强制收尾时补齐 `reflect_and_revise` 反思校验。
6. `src/agent/behavior_closure.py`：扩容 `_IF_THEN_LIBRARY`（新增 `ac_temp_26` 别名及照明、待机、冰箱、冷水洗、热水器定时、烹饪、短途步行、高铁替代短途航班等 9 项行动）。
7. `src/agent/core.py`：`chat_react` 改为基于实际工具与内容动态绑定主行动 ID（消除硬编码 `ac_temp_26`），并补充 2–3 条上下文下一步行动建议。

### 双领域 HTML 报告升级
8. `src/agent/html_reporter.py` + `src/agent/templates/energy_plan_report.html`：移除 `407 KiB tailwind.js` 内联依赖，改为 ~12 KiB 统一深林绿/鼠尾草纸编辑风原生 CSS（单份报告体积由 **~450 KiB 降至 ~35–50 KiB，缩减 ~90%**）；新增内联 SVG 本周进度环、电/水/气分布 SVG 柱图、4 维效用图例、24 小时峰谷电价可视化时间带、顶部粘性章节导航与 `@media print` 打印样式；100% 保留全部既有 DOM 钩子、键盘无障碍与 `.ics` 导出。
9. `src/agent/travel_reporter.py` + `src/agent/templates/travel_plan_report.html`：保持单 `<script>` 契约与严格离线 CSP；新增顶部视觉化 `G1–G6` 校验印章条、多日行程内联 SVG 站点顺序图、实时效用进度条与相对原方案用时差值徽标、`[data-focus]` 预设按钮激活态及「打印 / PDF」登机牌样式。

## 3. 限制与未完成
- 未修改 Jev 路由模型/置信度阈值、检索排序权重及论文文稿。
- 真实自然人多轮交互体验与行为转化收益待后续线上会话实测观察。

## 4. 一键回退
`python scripts/publish_expert1224.py rollback`（切回基线 `20261223-161440-e07da6`）。
