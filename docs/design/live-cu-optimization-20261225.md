# 真实线上 Computer-Use 实测缺陷修复与体验打磨设计（2026-12-25）

## 1. 背景与目标

基于 2026-12-25 00:51–01:08 CST 使用真实 Chrome（Computer-Use）对线上生产站点 `https://greenagent.top`（版本 `20261224-140332-70ccb7`）执行的三条全流程端到端实测（登录注册、低碳出行 + 否定方式续接 + 出行 HTML 报告、个性化家庭节能 + 节能 HTML 报告、多轮记忆与历史会话恢复），针对实测暴露的 **1 项 P0 阻断性崩溃、3 项 P1 核心体验/数据一致性缺陷与 3 项 P2 交互细节问题**，在基线 `20261224-140332-70ccb7` 上实施精准修复、全量隔离回归与受管上线，并复用同一个 Chrome 会话完成闭环线上复测（含此前被 P0 阻断的家庭节能与节能 HTML 报告实测）。

---

## 2. 线上实测问题清单与根因定位

| 优先级 | 线上实测现象 | 代码级根因 | 修复方案 |
| --- | --- | --- | --- |
| **P0** | 家庭节能规划 2/2 次在 `phase="finalize"` 19ms 崩溃返回 `INTERNAL`（trace `32adc1d69377` / `908ef30001dc`），阻断节能草案与节能 HTML 报告生成。 | `src/agent/energy/handler.py` 526 行访问了 `EnergyWork` 上不存在的属性 `work.state`（离线 mock 测试中 `work.llm_explanation` 为空导致短路未触发，线上真实 DeepSeek LLM 返回非空解释时必现 `AttributeError`）。 | 在 `execute()` 与 `finalize()` 统一改用 `self.services.state_store.load()` / `load_for_update()` + `save()` 读写 `energy_draft_explanation`（带异常保护），彻底消除 `work.state` 访问；并补充真实非空 `llm_explanation` 草案→确认态端到端单测。 |
| **P1** | 注册页输入错误/空邀请码收到 HTTP 400，但前端报 `ReferenceError: res is not defined` 并误显“网络错误，请检查服务器连接”；切到“注册”标签时标题仍为“登录”。 | `web/index.html:5969` 误将局部变量 `response` 写作 `res`；`switchAuthTab()` 未同步更新 `.auth-modal-header h2`。 | 将 `res.status` 修正为 `response.status`；在 `switchAuthTab()` 中同步更新弹窗 `<h2>` 标题为“登录”/“注册”。 |
| **P1** | 首屏加载阻塞超 30 秒，吉祥物半截渲染。 | `web/eco-companion-v1.png` 体积高达 `2,380,962 B`（2.38 MB 未压缩大图）。 | 在保留精确文件名与透明通道前提下，将 `web/eco-companion-v1.png` 缩放并无损/调色板优化压缩至 `< 60 KB`（缩减 >97%）。 |
| **P1** | 市内路线卡片显示 `估算碳排: 信息不足`，与正文 `0.36 kg` / `1.92 kg` 矛盾；且用户说“今天不想骑行”后，正文、出行提示与快捷按钮仍出现“骑行”。 | 1) `web/index.html:6083` 在 `route.carbon_kg_range` 存在时直接短路返回 `'信息不足'`；<br>2) `src/agent/travel/route_handler.py:384` 快捷建议硬编码 `'今天不想骑行'`，`_render_routes` / `_route_advice` 未跳过已被用户排除的方式。 | 1) `travelCarbonLabel()` 对有限非负 `carbon_kg`（非 `partial`）优先展示 `toFixed(2) kg` 数值；<br>2) `route_handler.py` 根据 `work.belief_projection.excluded_targets` 动态替换快捷建议，并在正文与提示中过滤已排除方式、以单行标明“已按你的要求排除：骑行”。 |
| **P2** | 出行 HTML 报告 Hero 显示英文 `已排除 cycling`；点击“赶时间”后权重显示 `88% + 13% = 101%`；`不计分` 滑块仍可拖动且呈深绿激活态。 | `travel_reporter.py` 直接拼接英文 `excluded` 键名；`travel_plan_report.html` 独立四舍五入各轴权重且未禁用不可比较维度滑块。 | `travel_reporter.py` 增加中文方式映射表（`cycling→骑行` 等）；`travel_plan_report.html` 采用最大余数法保证可用权重之和恒等于 `100%`，并锁定/置灰 `!available(d)` 滑块。 |
| **P2** | 纯历史/记忆查询（“我刚才说的我家几口人…”）附加无关的 `行动执行意图卡`。 | `src/agent/core.py:chat_react` 对所有非出行轮无条件挂载 `behavior_scaffold`。 | 在 `chat_react` 中检测到纯历史/记忆追问（`turn_memory.history_subject(message)`）时跳过 `behavior_scaffold` 挂载。 |

---

## 3. 受管变更文件清单（基于线上基线 `20261224-140332-70ccb7`）

1. `src/agent/energy/handler.py`
2. `src/agent/travel/route_handler.py`
3. `src/agent/travel_reporter.py`
4. `src/agent/templates/travel_plan_report.html`
5. `src/agent/core.py`
6. `web/index.html`
7. `web/eco-companion-v1.png`

---

## 4. 验证与回退方案
- 新增专项回归用例覆盖 `EnergyHandler` 非空 `llm_explanation` 草案→确认态持久化与恢复（防回归 P0）、`route_handler` 排除方式过滤与快捷建议替换、`travel_reporter` 中文排除标签与最大余数权重 100% 和、`web/eco-companion-v1.png < 100 KB`。
- 在隔离候选环境完成 `primary` + `related` + `company` + 29 组 Playwright UI 套件验收；受管发布并执行本地/公网 18 项核验；最后复用 Chrome 浏览器对 `https://greenagent.top` 执行真实线上闭环复测（重点验证 Journey B 家庭节能与全新无 Tailwind 节能 HTML 报告）。
- 一键回退：`python scripts/publish_cu1225.py rollback`（切回 `20261224-140332-70ccb7`）。
