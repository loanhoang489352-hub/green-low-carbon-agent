# Wave 10 实施与发布记录：跨会话行为策略自进化 RSI（RQ1–RQ3，2026-12-27）

- **设计依据**：`docs/design/first-principles-human-factors-v2-plan-20261227.md`（Wave 10）
- **发布版本**：`20261226-163512-ac15f3`（基线 `20261226-163018-50411b`）
- **Manifest SHA256**：`4aa8ad34fde3405c1485c4d45126b22af0027086fd1bdd9536e5439b02f10460`（686 files，3 targets，683 unchanged）
- **状态**：已设计 / 已实现 / 已验证 / **已部署上线（`https://greenagent.top`）**

## 1. 实际改动（3 个受控发布目标文件）

1. **Wave 10A（RQ3）— 上下文 Thompson Sampling 干预框架 Bandit（`src/agent/behavior_closure.py`）**：
   - 新增 `FRAMING_ARMS`（4 个已审核干预臂：`economic_frame` / `carbon_frame` / `comfort_micro_step` / `if_then_habit_anchor`）与 SQLite 持久化 `ContextualFramingBandit`。
   - `select_arm(...)` 受 `GREEN_AGENT_RSI_FRAMING_BANDIT` 控制（设 `off` 即 RQ3 静态支架消融对照组）；`record_outcome(...)` 严格忽略 `no_opportunity` 与 `no_reply`，并对 Beta 后验施加 `[0.5, 40.0]` 有界收缩防止锁死。
2. **Wave 10B（RQ2）— Travel 领域信任域 Plackett-Luce 在线偏好学习（`src/agent/decision/scorer.py`）**：
   - 新增 `_travel_mode_feature_vec` 并将 `learn_online_preference_weights` 泛化至 `domain="travel"`（`[carbon, cost, duration, weather]` 四维），同享 $L_\infty \le 0.15$ 信任域与 `[0.05, 0.70]` 单纯形边界，补齐 Energy / Travel 双领域对称性。
3. **Wave 10C（RQ1）— 失败轨迹根因聚类与反事实回放门禁（`src/agent/reflexion_store.py`）**：
   - 新增 `cluster_failure_trajectories(records)`（按 `(domain, violation_code)` 脱敏聚类）与 `promote_rule_with_counterfactual_gate(...)`（仅当黄金集 + 反事实集双回放同时通过时才签发 `cf_receipt:<sha16>` 晋升凭证）。

## 2. 隔离验证结果（`OFFLINE_SIM` / `REAL_SERVICE_TECH`）

- 10 组全波次回归套件（Wave 1–10 全部单测 + `test_energy_planner.py`）全部通过（`9.82s`，0 失败）。
- 严格区分证据层级：以上均为离线算法与系统验证，真实自然人长期行为改变与实测减排待后续用户实验观测。
