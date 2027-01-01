# Jev 深度现状审计、根因诊断与升华优化方案（2026-12-18）

- **状态**：只读核查与分步优化候选设计，**尚未修改任何 Jev 模型、参数、阈值、配置或发起付费调用**。
- **上位约束**：遵循 [docs/design/retrieval-evaluation-jev-learning-plan-2026-10-15.md](retrieval-evaluation-jev-learning-plan-2026-10-15.md) 与 [docs/design/jev-protocol-and-optimization-2026-10-15.md](jev-protocol-and-optimization-2026-10-15.md)——先给真实基线与根因，涉及模型/参数/阈值/排序的选项按编号列出收益、影响与预算，由用户明确敲定后再隔离对照实施。

---

## 1. 真实生产基线与五大根因（只读审计证据）

### 1.1 生产环境配置（非秘密白名单核查 `.env.prod`）
- `JEV_PROVIDER="openrouter"`、`JEV_MODEL="typesafe/jev-1.13"`、`JEV_ROUTING_MODE="active"`、`JEV_TIMEOUT_SECONDS="6"`、`JEV_MIN_CONFIDENCE="0.8"`、`OPENROUTER_API_KEY=<SET>`。
- `JEV_ENERGY_RANKING_MODE` 未设置（默认 `off`）。

### 1.2 真实生产日志统计（`data-prod/logs/app.log`，全部 220 次真实 `jev_route` 调用）
| 指标 | 真实观测值 | 业务含义 |
|---|---:|---|
| 总有效调用次数 | 220 | 排除 162 条插件注册日志 |
| `accepted`（采纳） | 142 (64.5%) | — |
| `low_confidence`（低置信拒判） | 38 (17.3%) | 白白等待后降级备用 LLM |
| `http_403`（上游拒绝访问） | 36 (16.4%) | **2026-12-14 至 12-18 连续 10/10 次（100%）全部 403** |
| `timeout` / `connection_error` | 3 / 1 | — |
| 延迟 P50 / P95 / Max | **2.04s / 7.28s / 17.74s** | 即使配置 `timeout=6s`，因 httpx 为分阶段超时，单次最长拖慢 17.7s |

### 1.3 导致“当前 Jev 效果不理想”的五大技术根因
1. **上游 100% `HTTP 403` + 无熔断器 = 每轮白等 2–5 秒（最致命根因）**
   - 自 2026-12-14 起，生产环境每次走 OpenRouter `https://openrouter.ai/api/alpha/decisions` 请求 `typesafe/jev-1.13` 全部返回 `403`（可能因 OpenRouter alpha 决策端点权限/账单额度/地区策略/旧版本 `jev-1.13` 受限或缺少标准请求头，且无熔断器导致每一轮都重复白等 1.4s–4.8s 再回退备用 LLM）。
2. **模型版本与调用协议陈旧，只用到了 TypeSafe 能力的不到 25%**
   - 代码硬编码白名单仅放行 `typesafe/jev-1.13` 与 `typesafe/jev-latest`（`src/agent/routing/jev.py:92`），而官方已迭代至 `jev-1.14` / `jev-1.16` 并在 `Choice` 之外提供 `Noul`（命题真值概率）、`Score`（有序等级打分）、`Box`（结构化字段抽取）。
   - 当前生产仅用 1 处 `Choice`（8 分类路由），`Noul` 和官方 `Score` 均未接入。
3. **冗余调用 + 无路由缓存 + 分阶段超时失控**
   - `router.py:134` 在已经命中确定性规则（如 `green_knowledge_qa`）时仍发外部 Jev 请求，却又在结果冲突时丢弃 Jev 提案——**收益上限为 0，延迟成本 2–14s**。
   - `jev.py` 没有进程内/Redis 短时缓存、没有连续 `401/402/403` 熔断冷却（例如失败 2 次自动冷却 5–10 分钟）、也没有总截止时间（`total_deadline`），导致极端单次耗时飙升到 17.7 秒。
4. **8 分类路由标签存在边界重叠与长上下文稀释**
   - `daily_action` vs `energy_plan`、`explain` vs `green_knowledge_qa`、`clarify` 存在语义交叉；`state.recent` 按字符截断（4×1000 字）而非语义摘要，且缺少本轮活跃任务的结构化意图提示，导致高达 17.3% 的 `low_confidence`（需 `confidence≥0.8` 等价 8 类下 `p_max≥0.825`）。
5. **与你论文核心创新（四元信念账本 + `utility_v2` + 知行闭环）完全脱节**
   - 目前 Jev 只做“前置分流”，没有服务于你论文最有价值的 3 个语义判断瓶颈：
     - **瓶颈 A（四元信念抽取护栏 — 官方 `Noul` 原语）**：口语中的假设（“假如我家以后买洗碗机”）、否定、临时 vs 永久障碍、第三方转述，正是最适合 `type="noul"` 并行命题概率判定的场景（只做候选校验门控，绝不越权直写画像）。
     - **瓶颈 B（个性化行动语义适配 — 官方 `Score` 原语）**：替代 `jev_ranker.py` 当前脆弱的 4 选 1 `Choice` 整批一票否决（1 项 `unknown` 丢弃整批！），改用官方有序量表 `type="score"` 做可解释的偏好适配分，并与 `utility_v2` 做隔离消融对比。
     - **瓶颈 C（知行障碍/TTM 阶段信号辅助 — 并行 `Choice + Noul` 单次批量请求）**：TypeSafe System One 的核心杀手锏是**单次请求并行回答多个 typed questions**（零额外往返延迟！），可一次同时完成“意图路由 + 是否假设/临时约束 + 是否隐含执行障碍”三项结构化判断。

---

## 2. 供你拍板的升华优化选项（按编号选择：同意 / 拒绝 / 修改）

> 遵循项目约定：以下选项在你明确回复前不会改动 Jev 线上配置、阈值或发起付费模型调用。

### 决策项 J1：先止血并查明 403 根因（零副作用 / 极低成本）
- **方案 J1-A（推荐）**：执行 1 次隔离只读诊断（脱敏打印 OpenRouter `403` 响应错误码/类型，绝不打印密钥）+ 为 `jev.py` 加入**工程加固三件套**：
  1. **智能熔断器**（连续 2 次 `401/402/403` 或超时自动冷却 300s，避免每轮白等 3–5 秒）；
  2. **确定性规则短路**（已命中明确规则时直接跳过无效 Jev 请求，立省 2–4 秒）；
  3. **严格总超时上限（如 2.5s–3.0s）+ 规范请求头（`HTTP-Referer` / `X-Title`）+ 安全短时缓存（按脱敏状态+会话摘要哈希，TTL 120s）**。
- **方案 J1-B**：先直接将生产 `JEV_ROUTING_MODE` 切为 `off` 止血，暂不调用 Jev，等待账号权限或更换直连 `TYPESAFE_API_KEY` 后再恢复。
- **影响与预算**：J1-A 仅消耗 1 次诊断请求（几乎 0 费用），显著降低当前每轮 2–5s 无效等待；J1-B 为 0 费用。

### 决策项 J2：模型渠道与版本选型（决定上游能力上限）
- **方案 J2-A（推荐）**：排查 OpenRouter `403` 原因后，若 OpenRouter 仍可用则扩展白名单支持 `typesafe/jev-latest`（及实测确认的 1.14/1.16），并在隔离评测集上对比 `jev-1.13` vs 新版；若 OpenRouter 权限失效，引导切至 **TypeSafe 官方直连**（`TYPESAFE_API_KEY` → `api.typesafe.ai/v1/systemone`）或本地轻量意图/语义兜底。
- **方案 J2-B**：若暂不打算维护 OpenRouter / TypeSafe 付费额度，则升级为 **“双引擎可切换决策层”**：当 Jev 不可用或熔断时，由本项目已有的**结构化本地确定性规则 + 轻量 LLM JSON 结构化裁决器（兼容 Choice/Noul/Score 统一协议）**无缝接管，保证论文的 `Choice / Noul / Score` 架构在有无 Jev 额度下都能稳定演示与评测！
- **影响与预算**：J2-A 依赖你的 OpenRouter/TypeSafe 额度；J2-B 零新增第三方账号依赖，但需在论文中如实区分“TypeSafe Jev 原生推理”与“本地兼容兜底”。

### 决策项 J3：升级 Jev 协议架构以深度赋能论文三大创新（先 `shadow` 隔离评测，不静默切 `active`）
- **方案 J3-A（单次多问并行升级 — 强烈推荐）**：把 `jev.py` 升级为统一 **System One Multi-Question Decision Engine**（单次 HTTP 并行发出 `Choice + Noul` 问题，不增加往返延迟）：
  1. **`route`（Choice）**：精简重叠标签定义 + 结构化任务状态 + 校准阈值（开发集标定 confidence 与 margin）；
  2. **`is_hypothetical_or_negated`（Noul）**：精准拦截“假如以后买洗碗机 / 不是不喜欢而是今天下雨”等假设与临时障碍，直接服务**论文创新点一（四元作用域信念账本防污染）**；
  3. **`implicit_barrier`（Noul/Choice）**：识别对话中隐含的 6 类执行障碍（舒适/家人/遗忘/临时受限等），直接喂给**论文创新点三（知行鸿沟闭环救援）**。
- **方案 J3-B（同步升级行动排序原语 — 官方 `Score`）**：将 `jev_ranker.py` 从易全批失败的 4 选 1 `Choice` 升级为官方有序量表 `type="score"`（且允许单条缺失降级而非“1 项 unknown 整批报废”），以 `shadow` 模式与 `utility_v2` 做隔离对照评测后再由你决定是否启用。
- **方案 J3-C**：保持仅做 `Choice` 路由，不扩展 `Noul` 与 `Score`。

### 决策项 J4：隔离对照评测规模
- **方案 J4-A（推荐）**：在既有 `tests/eval/jev_holdout.json` 基础上扩展至 **60 条脱敏中文多轮+边界评测集**（覆盖 8 类路由 + 假设/否定/临时障碍 Noul + 隐含障碍识别），跑 3 臂对照（纯规则 vs 规则+旧 Jev vs 规则+升级版 Jev/并行多问），输出宏平均 F1、接受子集错率、降级率与 P50/P95 延迟后再决定上线。
- **方案 J4-B**：先用现有 3–10 条极小样本验证通路与熔断，不跑 60 条评测。

---

## 3. 回退与安全边界
- 所有 Jev 开关均有即时环境变量逃生阀（`JEV_ROUTING_MODE=off`、`JEV_ENERGY_RANKING_MODE=off`、`JEV_NOUL_MODE=off`）。
- Jev 永远只做结构化只读裁决，不具备直接写画像、算碳排、调工具或绕过硬守卫的权限。
