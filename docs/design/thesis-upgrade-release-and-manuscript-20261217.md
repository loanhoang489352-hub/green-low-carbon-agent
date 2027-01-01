# 四支柱优化受管发布上线与论文同步修订设计

日期：2026-12-17  
授权依据：用户明确指令「优化全部发布上线，同步修正论文」（接续已批准的 D1–D5 方案与 [实施记录](../operations/thesis-antigravity-upgrade-20261217.md)）。

---

## 一、受管发布上线方案（Track A）

### 1. 基线与边界
- **当前运行基线**：`.public-run/releases/20261213-104055-8aed00`，`port=8001`，`mode=named_tunnel`，`public_url=https://greenagent.top`，`data_dir=data-prod`，监督器已用 `restarts.server=2/3`。
- **绝对保护项**：不修改 DNS、不切换随机隧道、不修改 `.env.prod`、不触动端口 `8001` 与 `data-prod` 既有用户数据、不将工作区未验证的其他未提交文件（如 `commands.py`、`short_term.py` 等）混入发布候选。

### 2. 限定候选范围（以 `20261213-104055-8aed00` 为基底）
1. 延续 `green-lean-20261216` 的瘦身过滤（排除 `src/data/` 根下离线向量库与旧报告）与已验证运行文件：
   - `src/agent/context_builder.py`、`src/agent/llm_reasoner.py`、`src/agent/energy/task_state.py`、`src/user_profile/domain_mining.py`、`src/agent/travel/observation.py`
2. 叠加 `thesis-upgrade-20261217` 已验证的 9 个新增模块 + 14 个增量升级文件：
   - 新增：`src/user_profile/{belief_ledger,belief_extractor}.py`、`src/agent/decision/{__init__,scorer,exposure_ledger}.py`、`src/agent/{behavior_closure,skill_router,subagent_runner,runtime_v2}.py`
   - 增量：`src/user_profile/{conversation_facts,personalized_recommender}.py`、`src/agent/energy/{models,constraint_application,planner,handler,weekly,tracker}.py`、`src/agent/travel/route_handler.py`、`src/agent/tools/extended.py`、`src/agent/{tool_dispatcher,reflector,core}.py`、`src/llm/client.py`
3. 其余全部文件与 `20261213-104055-8aed00` 逐项 SHA-256 一致。

### 3. 发布步骤、验证与回退
1. **19 库在线热备**：用 SQLite `Connection.backup()` 对 `data-prod/*.db` 共 19 库做在线只读备份至 `data-prod/.maintenance-backups/pre-thesis-upgrade-20261217/`，并对每份备份执行 `PRAGMA quick_check`。
2. **冻结候选与校验**：生成 `.public-run/releases/<new_id>` 及 `manifest.json`，逐项核对非目标文件 SHA 不变、目标文件 SHA 与工作区一致；用隔离临时 `DATA_DIR` 对冻结目录执行模块导入与核心回归验证。
3. **活动作业检查与受管切换**：确认 `stream_runs` 运行中/排队作业为 0；备份原 `.public-run/release.json`；执行受管 `public_server.py stop` 后 `public_server.py start`，拉起全新监督器进程（同步将应用重启计数重置为 `0/3`，恢复完整发布+回退预算）。
4. **线上核验**：核查 `public_server.py status`（`running`、`supervisor_alive=true`、`local_ready=true`、`restarts.server=0`）、本机 `127.0.0.1:8001` 与公网 `https://greenagent.top` 的首页及 `/api/ready`，并用临时隔离账号完成一次真实注册→节能多目标与口语信念验证→停用/清理全流程。
5. **一键回退**：若启动失败、健康检查异常或验收不通过，立即将 `.public-run/release.json` 恢复指向 `20261213-104055-8aed00` 并执行 `stop` → `start` 恢复旧版。

---

## 二、论文同步修订方案（Track B）

### 1. 原稿保护与交付定位
- 固定题目：《基于消费者偏好建模的绿色智能体设计与实现》。
- **严禁覆盖原稿**：保留桌面 114 页答辩稿、10 月修订稿、12 月 13 日 108 页与 118 页修订稿及开题原图（SHA 逐项核对不变）。
- 新交付输出至独立目录 `output/thesis-upgrade-20261217/`：
  - `论文修订稿.docx`、`论文修订稿.pdf`、`答辩与修改对照.md`
  - 构建、导出与核验脚本存档于 `docs/research/thesis-upgrade-20261217/`。

### 2. 紧扣十项评审意见与四支柱实证的逐章同步修订
以 118 页稿 `output/thesis-dynamic-20261213/论文修订稿.docx` 为可编辑底稿，保留全部既有格式、样式、图表公式编号体系与 81 条文献，精准同步更新：
- **中英文摘要**：更新研究方法（四元作用域信念账本、多属性效用排序、知行闭环支架与统一验证修复架构）及最新隔离实验核心数字（RQ1 7 臂对照错率 `40.0%→0.0%`、12 句诊断口语 `6/12→12/12`、RQ2 减碳量化首项与分化 `0/6→6/6`、RQ3 五阶段首位 `0/10→10/10` 与 6/6 障碍闭环），严格限定为服务端机制与合成对照证据。
- **第 1 章（1.4 研究目标与表 1-2）**：对齐 RQ1–RQ3 与新主表位置。
- **第 3 章（3.1 连续决策偏好模型）**：明确四元分账符号体系（$F$ 客观事实、$B_0$ 既有习惯、$C(\sigma)$ 作用域约束、$W\in\Delta^3$ 软偏好权重），彻底消解评审意见 02 的符号混用与“软偏好=硬删”质疑。
- **第 4 章（4.2、4.4、4.5、4.6）**：同步写入混合语义提取与原文锚点守卫、可解释多属性效用排序 $S(a\mid W)=\sum w_j\tilde{x}_j(a)$（含持续摩擦度与未量化单列原则）、舒适软降权规则、五阶段首位功能支架与 If-Then 执行意图及 6 类障碍闭环、跨场景出行个性化与验证修复机制。
- **第 5 章（新增/升级 5.10–5.12 节及三张规范三线表 + 2 张高分辨率矢量风格图）**：
  - 将 2026-12-17 隔离基准 [results.json](../research/thesis-upgrade-20261217/results.json) 完整写入正文章节与表格：RQ1 七臂消融对照表、RQ2 同可行集多属性排序及电价敏感性表、RQ3 阶段支架/障碍闭环与智能体架构效能表，并保留旧版失败对照（如 `rule_v1` 0/6 与原 6/12 口语）形成真实纵向演进证据链！
- **第 6 章（6.1–6.4 结论、讨论、创新点与局限）**：按 RQ1–RQ3 逐条收口，诚实区分隔离机制验证与自然人真实行为/实测减排边界。

### 3. 排版与质量门禁（遵循 `chinese-word-pro` 与 `audit.py`）
- 全部中文内容通过 UTF-8 文件读写，中英文双字体设定（宋体 + Times New Roman），表格规范三线表、表头跨页重复且 `keep_with_next`。
- 调用 Word COM 更新目录页码与域并导出 PDF，再用 PyMuPDF 逐项校验：无乱码/断引、目录页码 100% 对齐、图表编号唯一连续、公式编号连续、正文数据与 `results.json` 逐格一致，并渲染关键新增表页图片做视觉核验。
