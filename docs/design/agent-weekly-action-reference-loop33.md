# 周行动冻结选择与自报反馈关联（loop33）

2026-11-02，承接 loop32 实际 release 限定候选。A09/A10 的本轮范围是：明确一条自报指向哪一周、哪个保存方案、哪项冻结行动。它不证明行动已执行、已经测得节省、用户看过哪个界面、Run 已交付或完整 PlanArtifact 已实现。四入口、loop32 证据及两个只读预检已读；预检子智能体被平台额度限制中断，静态报告保留，不计独立测试通过，也不换模型绕限。

## 依据与范围

当前周保存所选行动，但只有模板 action_id；相同模板在另一周或另一方案复用，反馈没有实例身份。start 用字典吞掉源重复 ID，HTTP 入口只核 JSON owner，快捷反馈从新卡取模板再提交给最新周。以上为源码发现，先用隔离反例验证，不能声称线上发生。

限定修改 weekly.py、energy 周路由、energy.html，新增纯 weekly_selection.py 和专项测试。已有 task/Run/command/Wiki、筛选排序/估算公式/预算、冷历史与其他 dirty 工作保持。引用不写入 EnergyAction 字典，避免破坏旧 dataclass 加载。不新建表或列，元数据在原新周 plan_json 同事务保存。

## 数据与事务合同

- 新周 INSERT 分支才创建 `weekly_selection` v1：week_id、plan_id、原来源行动数、按请求顺序的 actions_sha256 和 action_refs。每项 ref 固定包含 v1、week/plan、随机 `action-<32hex>` instance_id、模板 action_id、1-based selected_position/source_position、action_sha256 和 actions_sha256。来源位置是创建时入参的位置，不是可独立重开的完整源计划版本。它不含额外画像、对话、账单或自由反馈文字，不猜 conversation/Run/task。
- canonical JSON 使用 UTF-8、sort_keys、紧凑分隔、ensure_ascii=False、allow_nan=False，保原所选列表顺序及数值表示。单行动最多128KiB、三项总计384KiB，来源行动最多10000；这是结构完整性边界，不是用户模型/排序阈值。ID 有界非空且无控制字符，版本/位置严格 int，拒 bool/float、额外 key 和不规范 hash。hash 是存储一致性校验，不是授权或测量签名。
- 新周所选 ID 在源中必须唯一；拒歧义，不静默挑最后一项。保原1–3项请求/原序。所有序列化和元数据构造须在归档/替换提交成功前完成，异常 rollback。活动周重复原有序 IDs 仍返回原周、原行动/引用/反馈，不因新 plan 内容重建；不同 ID/顺序仍拒绝。旧周无字段不补造引用，换周才生成。
- feedback 保原 `date:action_id` 覆盖纠正、日期/level/barrier校验。在同一 user_id+week_id SQL 事务内，用已存冻结行动校验记录。可选 keyword `action_ref` 缺省时新周服务端解析并存 `reference_origin=server_resolved`；合法显式引用存 client_reference。显式 null/错周/错成员/错 hash/坏类型不当缺省，在 UPDATE 前拒绝。保存规范服务端副本。
- 新 selection 存在但不合法：GET 保原行动和自报基础字段，标 selection_status=invalid，省略引用；新 feedback 拒绝，不能降级为 legacy 或自动修复。旧周标 legacy。反馈 optional ref 只投影严格匹配项；坏 ref 标 invalid_reference，原自报仍可见，不回显未知附加字段。旧二进制留下的无 ref 记录标 unlinked_legacy，不编造。exclusions 保旧无 ref 记录语义，但坏 selection/ref 不作为自动排除依据，不写长期偏好。
- start/feedback 从本事务冻结的 row 构建返回值，commit 成功后返回；不在提交后 GET 最新周，避免换周竞态冒作本次回执。选择/反馈自身原子性不等于下一步 plan 激活或跨库交付。

## HTTP 与门户

周开启从既有 load_owned_plan 核 canonical SQL owner，再核 JSON plan.id 与请求 ID 一致；重复周激活也核原周方案。保原另连接激活/原过滤顺序，失败不删除已提交周；明确它与周事务不原子。source plan 从读到冻结之间也无跨连接最新版本保证。

周反馈路由按 key presence 透传 action_ref，登录身份先于 body user_id。周页从同一个响应的 action_refs 捕获对应引用，旧周可省略，invalid 周提示不可新增。快捷按钮改带实际卡/方案 plan_id，只有与当前周 plan_id 相同且模板属于该周时才提交；错方案引导至周页核对。即使同 plan_id 也不声称用户审阅过冻结 hash。两处只传该周服务端引用，不从模板推导实例。pending/done 列表、旧 tracker complete、统计和报告 localStorage 本轮保旧投影，不能声称所有入口已统一。

## 验证与回退

先冻结3个既有文件并核 loop32/release，保存反例失败。专项覆盖原序/原值、重开/新周实例、活动周重用不重绑、旧周无回填、重复源 ID、严格类型/hash/身份/显式 null、事务失败/提交后换周、纠正与排除、坏可选读取、canonical owner/JSON ID、门户同源/错卡与引用传播；隔离合成 SQLite，禁止真实外网。相关用例及 actual-release 明确63源候选全套和原8类39合同门禁；按实际结果归档，不把用例数当效果。独立复查待额度正常恢复，不能将静态报告计为通过。

保留旧两表/字段：回退仅撤本轮3改动和1新模块，旧代码忽略新 optional JSON；旧代码新增的无 ref 反馈由新读端显式 unlinked_legacy。回退不删除周/反馈或历史。无生产迁移、真实服务请求或部署；最终发布仍需限定候选/SHA/备份/回退/完整门禁和受管机制。旧4次服务额度不复用，检索/Jev先审及自然人实测依赖不变。

## 实现后的提示一致性补充

两个隔离反例已确认：坏 selection 或坏 entry ref 的自报没有用于 exclusions，但原 unsupported 建议仍承诺“会从下一次建议中暂时排除”。补充要求：原自报数和障碍数保持；只有最新有效/兼容自报确实构成该行动自动排除依据时，才保原自动排除提示。若有因引用损坏而不能应用的条目，明确“暂不用于自动排除”；纠正后较早的 unsupported 也不能当下一次仍会排除的依据。该修复只让提示与同一投影的实际排除依据一致，不扩大长期画像写入或编造测量。
