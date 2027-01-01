# 技能市场安装修复、skill-creator 全量体检、技能包 JSON 编排引擎与前端重塑设计方案

- **日期**：2027-01-01
- **范围**：本地实现、测试与 4 视口 Playwright 截图验收（本阶段不自动发布或 git push，待汇报确认后执行）。

## 一、P0 根因修复：线上安装 `low-carbon-travel` v1.5.2 报「安装失败：资源不存在」

- **根因定位**：
  1. `src/server/app.py:144` `_public_gateway_blocks()` 在公网模式（`PUBLIC_GATEWAY=true`）下无差别拦截所有非 GET 的 `/api/skills*` 请求，返回 `404 NOT_FOUND ("资源不存在")`，导致已通过人工审核的 `low-carbon-travel` v1.5.2 无法在线上点击安装/启停/回退。
  2. `src/skill_market/catalog.py:406` 输出绝对路径 `local:<abs_path>`，在受管发布目录切换后可能导致旧路径失效；改为相对路径 `local:skills/<name>` 统一经 `PROJECT_ROOT` 解析，兼容本地开发与任意受管 release。
- **安全修复方案**：
  - `src/server/app.py` 放行已鉴权的技能生命周期写路由（`/api/skills/install`, `/api/skills/toggle`, `/api/skills/uninstall`, `/api/skills/rollback`, `/api/skills/update`），仍拦截 `/api/skills/catalog/refresh` 等远程目录写操作。
  - `src/server/routers/skills.py` 在 `PUBLIC_GATEWAY=true` 下对 `skills_install` 施加严格白名单守卫：仅允许安装 `SkillCatalog().local_entries()` 中当前 `gate=="approved"`（即通过 `assess_local_package` 与 `config/skill_market_local_reviewed.json` 校验）的官方本地技能包；拒绝 `gh:`、`url:`、`catalog:` 与未审路径（返回明确 `403 FORBIDDEN`，绝不返回误导性 404）。

## 二、全量 Skill 与技能包 `skill-creator` 体检与整改

- 编写自动化体检脚本核查全部 `skills/*` 与 `packs/*`：Frontmatter 完整性、名称/描述触发精准度与边界排除、正文行数、Tier 1/2/3 目录合规性、权限声明与安全扫描一致性。
- 升级 `src/skill_market/files.py`：内置核心技能（`scope == "builtin"`）优先关联展示规范 `skills/<slug>/SKILL.md` 及 `references/`/`assets/` 目录树，底层实现 `builtin.py` 折叠归档于 `impl/builtin.py`（不再裸露单个 `builtin.py`）。
- 体检报告落盘至 `docs/operations/skill-health-audit-20270101.md`。

## 三、技能包（Pack）JSON 流程编排契约与四层上下文引擎

- 在 `packs/low-carbon-travel-pack/` 与 `packs/household-energy-pack/`（并补齐 `packs/home-energy-retrofit-pack/` 或增强双包）落地四层目录：
  1. `workflow.json`：`simple_request_policy`、`global_instructions`、`steps[]`（含 `step`, `step_name`, `goal`, `skills`, `human_checkpoint: {required, message}`, `stage_spec_dir`）、`skill_routing_rule`；
  2. `global_requirements/`：`platform.md`（官方维护·平台要求）与 `business.md`（业务要求），标注**全量注入上下文**；
  3. `stage_specs/<stage>/`：按阶段分目录存放规范文档，标注**仅目录注入上下文**，执行到对应阶段才按需读取具体文件；
  4. `skills`：挂载的原子 Skill 列表。
- 新增 `src/skill_market/pack_workflow.py`（`PackWorkflowEngine`）与 `/api/packs/file` 只读文件预览端点，支持四 Tab 数据装配、按步推进、`human_checkpoint` 暂停/确认恢复、`skill_routing_rule` 仅加载选中 Skill（禁止全量加载）及阶段规范按需注入。

## 四、技能市场、技能详情页与技能包四 Tab 前端重塑

- 遵循 `green-agent-frontend` 规范升级 `web/index.html`、`web/skills.js`、`web/codex-ui.css`：
  - 顶部导航：`技能市场` | `已安装技能` | `我的技能` | `技能包（编排包）` + 搜索框 + 卡片/列表视图切换；
  - 技能详情页：顶部信息头 + 4 格状态摘要卡 + `概览 | 文件 | 安全与权限` Tab + 版本/来源切换器；`文件` Tab 左侧为 IDE 级可折叠目录树（`SKILL.md` 置顶高亮、彩色文件图标、展开/收起文件夹），右侧为文件头栏（路径/字节/SHA-256/一键复制）+ Markdown 渲染预览（独立 frontmatter 元数据块 + 渲染/原文切换）；
  - 技能包详情页四 Tab：`执行流程`（带行号语法高亮 JSON + 步骤卡点条）、`全局要求`（`全量注入上下文` 标签 + 平台/业务要求折叠卡）、`阶段规范`（`仅目录注入上下文` 标签 + 左侧可搜索可展开阶段目录树 + 右侧渲染预览）、`技能`（3 列原子 Skill 卡片网格）。
