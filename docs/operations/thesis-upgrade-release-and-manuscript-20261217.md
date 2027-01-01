# 四支柱优化受管发布上线与论文同步修订实施记录（2026-12-17）

- **对应设计文档**：`docs/design/thesis-upgrade-release-and-manuscript-20261217.md`
- **当前状态**：
  - **Track A（四支柱生产发布）**：**已实现、已隔离验证（416/416 通过）、已受管上线（`20261217-085819-41b931`）并公网核验通过；随后由包含 Codex 流式 UI 与多 Skill 出行 Harness 的累计版本 `20261217-232926-7d72b5`（`run_id = 6647ff9de7674147a8231928fe49ffdc`）接替持续运行于 `https://greenagent.top`**。
  - **Track B（论文同步修订成稿）**：**已完成构建、Word COM 目录更新与 PDF 导出、自动化审计全过（exit code 0）及新增页人工视觉核验**。

---

## 一、Track A：四支柱受管发布与公网核验

### 1. 生产备份与限定候选冻结
- **19 个生产数据库在线热备**：备份至 `d:\green-agent\data-prod\.maintenance-backups\pre-thesis-upgrade-20261217-085818`，19/19 `PRAGMA quick_check == ok`；切换前 `stream_runs` 活跃/排队数为 `0`。
- **限定候选 `20261217-085819-41b931`**（基线 `20261213-104055-8aed00`）：
  - 文件数由 `904` 瘦身至 `615`，包体字节由 `49,023,747 B` 降至 `10,505,747 B`（缩减 `78.57%`）；
  - 精确覆盖 **28 个目标文件**（5 个 `green-lean-20261216` 减重文件 + 9 个新增模块 + 14 个增量升级文件），其余 **587 个非目标文件 SHA256 与基线 100% 一致**；
  - `manifest_sha256 = cd7a621f24cbd47e9935e9545ef4d7643aa19278897a879e85e4c71ef0d2f9ef`。
- **旧指针回退备份**：`.dev-run/thesis-upgrade-20261217/release.json.prev-20261213-104055-8aed00`。

### 2. 受管上线与公网验证回执（`.dev-run/thesis-upgrade-20261217/live_verification_receipt.json`）
- 监督器状态：`release_id = 20261217-085819-41b931`，`run_id = 9ab2cf1565814fc5bbc8037ee451ba55`，`status = running`，`supervisor_alive = true`，`local_ready = true`，`public_url = https://greenagent.top`，`restarts = {server: 0, tunnel: 0}`（旧监督器 `restarts.server = 2/3` 已重置清零）。
- 端点核验：本机 `127.0.0.1:8001` 与公网 `https://greenagent.top` 的 `/api/ready`、`GET /` 均返回 `200`；`/api/agent/capabilities` 预热完成（`agent=ready`、`retrieval=ready`、`chat/energy=ready`）。
- 隔离注册探测与清理：公网注册处于灰度邀请码保护（返回 `400 邀请码错误(灰度阶段需邀请码注册)`），`accounts.db` 核查残留 `verify_rel_%` 账号 `0` 个。
- 保留不变项：`greenagent.top` 命名隧道、DNS、端口 `8001`、`data-prod` 用户数据与工作区其他未提交文件均原样保留。
- **后续累计演进**：同日后续上线 `20261217-225720-1e34cf`（叠加 Codex 级流式 UI）与当前线上版本 `20261217-232926-7d72b5`（叠加 7-Skill 出行编排与 6 门禁 Harness 外壳），四支柱代码完整保留于当前线上版本中。

---

## 二、Track B：论文同步修订（`output/thesis-upgrade-20261217/`）

### 1. 交付产物与完整原稿保护
| 交付物 / 基线文件 | 路径 | 核验状态 / SHA256 |
|---|---|---|
| **修订版 Word 成稿** | `output/thesis-upgrade-20261217/论文修订稿.docx` | `c62deea52e002b81183f8b9ea367e6bf3f09c9eff88ffddc5e44f62eaf1a4e42` |
| **修订版 PDF 成稿** | `output/thesis-upgrade-20261217/论文修订稿.pdf` | 123 物理页，`4,988,017 B`，`594ca540a6ebbcf420b6d65386074df08135ac42ae3ae76d3390f75fe1774a7a` |
| **答辩与逐章修改对照** | `output/thesis-upgrade-20261217/答辩与修改对照.md` | 逐章对照与十项审稿意见回应 |
| **2026-12-13 底稿（严禁覆盖）** | `output/thesis-dynamic-20261213/论文修订稿.docx` | `baseline_20261213_unchanged = true`（原样未动） |
| **开题研究路线原图（严禁覆盖）** | 嵌入 `word/media/` 原图 | `roadmap_sha256 = 71b55843e26eb4e2da5ec38863c8e7f4887359a35c68a8aa631cfd5cc3237536`（原样未动） |

### 2. 可复现构建、绘图与审计脚本（`docs/research/thesis-upgrade-20261217/`）
- `make_charts.py`：从 `results.json` 生成 300 DPI 双联高清图 `figures/fig5_10_rq1_ablation.png`（RQ1 七臂消融与 12 句诊断口语对照）和 `figures/fig5_11_rq2_rq3_summary.png`（RQ2 多属性效用与 RQ3 知行闭环/智能体编排效能），修复 `SimHei` 缺 `CO₂` 字形问题（改用 `CO$_2$` mathtext）并消除图例重叠，输出 2000px RGB 无 Alpha 通道图片。
- `build.py`：以 `output/thesis-dynamic-20261213/论文修订稿.docx` 为不可变模板，同步更新中/英文摘要、第 1 章表 1-2、第 3 章 3.1 节、第 4 章 4.2/4.4/4.5 节、新增第 5 章 `5.11` 节（`5.11.1–5.11.3`，含规范三线表 `表5-20`、`表5-21`、`表5-22` 与双联图 `图5-10`、`图5-11`，原 `5.11` 顺延为 `5.12` 并保留段落书签以避免 Word 目录更新挂起），同步收口第 6 章 6.1/6.3/6.4 节。
- `export.ps1` / `.dev-run/thesis-upgrade-20261217/export_ascii.ps1`：通过 Word 16 COM 更新目录与域，按分节边界无损分片导出后以 PyMuPDF 合并生成 123 页完整 PDF（规避 Word 16 跨多节整本导出偶发挂起）。
- `audit.py` 自动化核验（结果固化于 `docs/research/thesis-upgrade-20261217/validation.json`，退出码 `0`）：
  - `physical_pages = 123`，`body_offset = 8`，`body_chinese_chars = 66,012`；
  - `toc_total = 150`，`toc_missing = []`（**150/150 目录条目与物理 PDF 页码精确对齐**）；
  - `captions_total = 55`，`captions_not_unique = []`（`表5-1`–`表5-22`、`图5-1`–`图5-11` 唯一且连续）；
  - `reference_count = 81`，`first_reference_order_ok = true`（`[1]`–`[81]` 顺序无误）；
  - `word_tables = 40`，`inline_shapes = 17`，`equations = 26`；
  - 零乱码、零断引、全部新增主表数字与 `results.json` 逐格一致、中英文关键词与学位论文数据集一致。
- **人工视觉排版核验**：已逐页检视 `docs/research/thesis-upgrade-20261217/qa_pages/page_{095,096,097,098}.png`（对应新增 `5.11` 节全部三张主表与两张配图及顺延后的 `5.12` 节），三线表跨页表头重复正常、图表无裁剪无重叠、中英混排与字体字号符合论文规范。

---

## 三、研究边界与局限（诚实声明）

1. **离线机制验证 ≠ 真人采纳或实测减排**：本次上线验证与论文第 5.11 节全部消融结果均基于隔离 SQLite、零生产数据与可复现离线基准，证明的是四元作用域信念维护、同可行集多属性效用排序、五阶段知行闭环及编排架构的程序机制有效性，**不能直接等同于真实自然人长期采纳率或电表级实测净减排量**（系统已内置 `ExposureChoiceLedger` 与中性完整候选冻结能力供后续伦理审批后的真人试验使用）。
2. **线上端到端多轮实测边界**：本次上线验证因公网灰度邀请码限制未在生产账号上新建真实用户并消耗真实模型/高德配额执行多轮行程交付，后续如需线上全链路冒烟，需在用户明确提供的专用隔离测试账号与配额下执行。
3. **未决个人信息项**：论文封面及致谢中原有个人待填字段沿用底稿保留，待作者定稿前自行补填。
